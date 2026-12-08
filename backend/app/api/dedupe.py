"""去重 API - 筛重结果、逐字段比对、人工处理"""
import json
import threading
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import (
    LIBRARY_STAGING, LIBRARY_DISCARDED, LIBRARY_PENDING,
)
from app.core.database import SessionLocal, get_db
from app.core.exceptions import NotFoundError
from app.schemas.common import ok
from app.utils.text import mask_phone, mask_email
import app.repositories.resume_repo as resume_repo
from app.services import dedupe_service
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/dedupe", tags=["去重"])


class ConfirmRequest(BaseModel):
    group_id: str  # exact-0 / suspect-0（旧接口兼容）
    keep_resume_id: int
    action: str = "discard_others"


class ConfirmGroupRequest(BaseModel):
    keep_resume_id: int
    jd_id: Optional[int] = None    # 保留份原本没关联岗位时必填
    action: str = "discard_others"
    note: Optional[str] = None     # 前端未填说明时传 null，显式声明 Optional 才不会 422


def _serialize_group(group: dict, gtype: str, index: int) -> dict:
    return {
        "group_id": f"{gtype}-{index}",
        "group_type": gtype,
        "similarity": group.get("similarity"),
        "match_field": group.get("match_field"),
        "analysis": group.get("analysis"),
        "resumes": [
            {
                "id": r.id, "name": r.name,
                "phone": mask_phone(r.phone), "email": mask_email(r.email),
                "file_name": r.file_name,
                "duplicate_status": r.duplicate_status,
            }
            for r in group["resumes"]
        ],
    }


def _run_scan(task_id: str):
    db = SessionLocal()
    try:
        from app.models.dedupe import DuplicateGroup, DuplicateGroupItem

        task_service.update(task_id, 20, "正在加载简历库...")
        resumes = resume_repo.list_all(db)
        task_service.update(task_id, 50, f"正在扫描 {len(resumes)} 份简历的重复情况...")
        report = dedupe_service.scan_duplicates(resumes)
        task_service.update(task_id, 90, "正在整理结果...")

        exact = [_serialize_group(g, "exact", i) for i, g in enumerate(report["exact_groups"])]
        suspect = [_serialize_group(g, "suspect", i) for i, g in enumerate(report["suspect_groups"])]
        task_service.complete(task_id, {
            "exact_groups": exact,
            "suspect_groups": suspect,
            "total_resumes": report["total_resumes"],
        })

        # 持久化分组（只持久化本次新发现的，不覆盖历史人工结论）
        existing_pairs = {
            (i.resume_id, i.match_field)
            for i in db.query(DuplicateGroupItem).all()
        }
        for gtype, groups in (("exact", report["exact_groups"]),
                              ("suspect", report["suspect_groups"])):
            for g in groups:
                ids = tuple(sorted(r.id for r in g["resumes"]))
                if any(pair[0] == ids[0] for pair in existing_pairs):
                    continue
                group = DuplicateGroup(
                    group_type=gtype, status="pending", source="manual",
                    analysis=json.dumps(g.get("analysis") or {}, ensure_ascii=False),
                )
                db.add(group)
                db.flush()
                for r in g["resumes"]:
                    db.add(DuplicateGroupItem(
                        group_id=group.id, resume_id=r.id,
                        similarity=g.get("similarity"),
                        match_field=g.get("match_field"),
                        field_details=None,
                        decision="pending",
                    ))
        db.commit()
    except Exception as e:
        task_service.fail(task_id, str(e))
    finally:
        db.close()


@router.post("/scan")
def scan_duplicates():
    """手动全库扫描重复简历（V2.4 起导入时已自动筛重，此处用于补扫历史数据）"""
    task_id = task_service.create("dedupe", {})
    threading.Thread(target=_run_scan, args=(task_id,), daemon=True).start()
    return ok({"task_id": task_id}, "扫描任务已创建")


@router.get("/results")
def get_results():
    """获取最近一次扫描结果（从任务内存）"""
    with task_service._lock:
        results = None
        for task in reversed(list(task_service._tasks.values())):
            if task["type"] == "dedupe" and task["status"] == "completed":
                results = task["result"]
                break
    if results is None:
        return ok({"exact_groups": [], "suspect_groups": []})
    return ok(results)


def _jd_title(db, jd_id):
    if not jd_id:
        return None
    from app.models.jd import JD
    jd = db.query(JD).filter(JD.id == jd_id).first()
    return jd.title if jd else None


def _serialize_pending(db, group):
    from app.models.dedupe import DuplicateGroupItem
    items = (
        db.query(DuplicateGroupItem)
        .filter(DuplicateGroupItem.group_id == group.id)
        .order_by(DuplicateGroupItem.id)
        .all()
    )
    resumes = []
    for item in items:
        r = resume_repo.get(db, item.resume_id)
        if not r:
            continue
        resumes.append({
            "id": r.id,
            "name": r.name or r.file_name,
            "file_name": r.file_name,
            "phone": mask_phone(r.phone),
            "email": mask_email(r.email),
            "education": r.education,
            "experience_years": r.experience_years,
            "source_channel": r.source_channel,
            "jd_id": r.jd_id,
            "jd_title": _jd_title(db, r.jd_id),
            "library": getattr(r, "library", None),
            "duplicate_status": r.duplicate_status,
            "decision": item.decision,
            "match_field": item.match_field,
            "similarity": item.similarity,
        })
    try:
        analysis = json.loads(group.analysis) if group.analysis else None
    except (json.JSONDecodeError, TypeError):
        analysis = None
    return {
        "id": group.id,
        "group_type": group.group_type,
        "source": getattr(group, "source", None) or "manual",
        "status": group.status,
        "created_at": str(group.created_at) if group.created_at else None,
        "analysis": analysis,
        "resumes": resumes,
    }


@router.get("/pending")
def pending_groups(db: Session = Depends(get_db)):
    """待人工处理的疑似重复组（导入时自动筛重 + 手动扫描）"""
    from app.models.dedupe import DuplicateGroup
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.status == "pending")
        .order_by(DuplicateGroup.id.desc())
        .all()
    )
    return ok({
        "groups": [_serialize_pending(db, g) for g in groups],
        "total": len(groups),
    })


@router.get("/groups/{group_id}")
def get_group(group_id: int, db: Session = Depends(get_db)):
    from app.models.dedupe import DuplicateGroup
    group = db.query(DuplicateGroup).filter(DuplicateGroup.id == group_id).first()
    if not group:
        raise NotFoundError("分组不存在")
    return ok(_serialize_pending(db, group))


def _confirm(db, group_id, keep_resume_id, jd_id=None, note=None):
    """人工处理核心逻辑：保留份进岗位暂存库，其余标记重复丢弃，不物理删除"""
    from app.models.dedupe import DuplicateGroup, DuplicateGroupItem
    from app.models.activity import Activity

    group = db.query(DuplicateGroup).filter(DuplicateGroup.id == group_id).first()
    if not group:
        raise NotFoundError("分组不存在")
    if group.status == "confirmed":
        raise HTTPException(status_code=400, detail="该组已处理，请勿重复确认")

    items = (
        db.query(DuplicateGroupItem)
        .filter(DuplicateGroupItem.group_id == group.id)
        .all()
    )
    member_ids = {item.resume_id for item in items}
    if keep_resume_id not in member_ids:
        raise HTTPException(status_code=400, detail="保留的简历不在该重复组内")

    keep = resume_repo.get(db, keep_resume_id)
    if not keep:
        raise NotFoundError("保留的简历不存在")

    # 岗位来源：优先沿用导入时所选岗位；未选则必须用人工补选的岗位
    target_jd = keep.jd_id or jd_id
    if not target_jd:
        raise HTTPException(status_code=400, detail="该简历尚未关联岗位，请先选择目标岗位")

    if not keep.jd_id:
        keep.jd_id = target_jd
    keep.library = LIBRARY_STAGING
    keep.duplicate_status = "normal"
    keep.dedupe_status = "confirmed"
    keep.dedupe_group_id = group.id
    keep.dedupe_note = note
    keep.stage = "待评估"

    discarded = []
    for item in items:
        if item.resume_id == keep_resume_id:
            item.decision = "kept"
            continue
        item.decision = "duplicate"
        other = resume_repo.get(db, item.resume_id)
        if other:
            other.duplicate_status = "discarded"
            other.library = LIBRARY_DISCARDED
            other.dedupe_status = "confirmed"
            other.dedupe_group_id = group.id
            other.dedupe_note = note
            discarded.append(other.id)

    group.status = "confirmed"
    group.keep_resume_id = keep_resume_id
    group.jd_id = target_jd
    group.handled_by = "招聘负责人"
    group.handle_note = note
    group.confirmed_at = datetime.now()

    db.add(Activity(
        actor_type="human", action="人工筛重",
        detail=(f"重复组 #{group.id} 已处理：保留 {keep.name or keep.file_name} "
                f"进入「{_jd_title(db, target_jd) or '岗位'}」暂存库；"
                f"另有 {len(discarded)} 份标记为重复丢弃（未物理删除）"),
        resume_id=keep.id, actor_name="招聘负责人",
    ))
    db.commit()
    return {
        "group_id": group.id,
        "keep_resume_id": keep_resume_id,
        "discarded_ids": discarded,
        "jd_id": target_jd,
        "jd_title": _jd_title(db, target_jd),
        "library": LIBRARY_STAGING,
    }


@router.post("/groups/{group_id}/confirm")
def confirm_by_id(group_id: int, data: ConfirmGroupRequest, db: Session = Depends(get_db)):
    """人工确认一组疑似重复：保留份进入岗位暂存库"""
    return ok(_confirm(db, group_id, data.keep_resume_id, data.jd_id, data.note), "处理成功")


@router.post("/confirm")
def confirm_group(data: ConfirmRequest, db: Session = Depends(get_db)):
    """旧接口兼容：group_id 形如 exact-0 / suspect-0"""
    from app.models.dedupe import DuplicateGroup

    gtype, index = data.group_id.split("-")
    groups = (
        db.query(DuplicateGroup)
        .filter(DuplicateGroup.group_type == gtype, DuplicateGroup.status == "pending")
        .order_by(DuplicateGroup.id)
        .all()
    )
    if not groups or int(index) >= len(groups):
        raise NotFoundError("分组不存在")
    return ok(_confirm(db, groups[int(index)].id, data.keep_resume_id), "确认成功")


@router.post("/cross-check")
def cross_check_pending(db: Session = Depends(get_db)):
    """V2.5：待筛重简历与全部已入库简历交叉比对，检出身份重复生成待人工组。

    导入时已逐份比对，但历史数据或识别修正后可能漏检；本接口补做
    「待筛重 ↔ 已入库（暂存库/候选人库/人才库/甄选库）」的交叉比对。
    """
    from app.models.dedupe import DuplicateGroup, DuplicateGroupItem
    from app.core.config import LIBRARY_PENDING

    all_resumes = resume_repo.list_all(db)
    pending = [r for r in all_resumes if (getattr(r, "library", None) or LIBRARY_PENDING) == LIBRARY_PENDING]
    ingested = [r for r in all_resumes if r not in pending]
    if not pending:
        return ok({"groups_created": 0, "message": "没有待筛重简历"}, "无需比对")

    created = 0
    existing_pairs = set()
    for g in db.query(DuplicateGroup).all():
        for it in db.query(DuplicateGroupItem).filter(DuplicateGroupItem.group_id == g.id).all():
            existing_pairs.add((it.resume_id, g.id))
    checked = set()
    for p in pending:
        hits = dedupe_service.match_against_library(p, ingested)
        if not hits:
            continue
        # 避免同一份待筛重简历重复建组
        if p.id in checked:
            continue
        analysis = dedupe_service.analysis_from_hits(p, hits)
        group = DuplicateGroup(
            group_type="suspect", status="pending", source="cross_check",
            analysis=json.dumps(analysis, ensure_ascii=False),
        )
        db.add(group)
        db.flush()
        for member in [p] + [h["resume"] for h in hits]:
            h = next((x for x in hits if x["resume"].id == member.id), None)
            db.add(DuplicateGroupItem(
                group_id=group.id, resume_id=member.id,
                similarity=h["text_similarity"] if h else None,
                match_field="、".join(h["matched_fields"]) if h else None,
                field_details=json.dumps(h["fields"], ensure_ascii=False) if h else None,
                decision="pending",
            ))
            if member.dedupe_status in (None, "pending"):
                member.dedupe_status = "analyzed"
            if not member.dedupe_group_id:
                member.dedupe_group_id = group.id
        checked.add(p.id)
        created += 1
    db.commit()
    return ok({"groups_created": created, "pending_count": len(pending),
               "ingested_count": len(ingested)},
              f"已比对 {len(pending)} 份待筛重简历，新增 {created} 组疑似重复")


@router.get("/task/{task_id}")
def get_task(task_id: str):
    task = task_service.get(task_id)
    if not task:
        raise NotFoundError("任务不存在")
    return ok({
        "task_id": task["task_id"],
        "status": task["status"],
        "progress": task["progress"],
        "message": task["message"],
        "result": task["result"],
    })
