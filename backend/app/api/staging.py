"""岗位暂存库与各人才库 API"""
import threading
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import (
    LIBRARY_STAGING, LIBRARY_CANDIDATE, LIBRARY_TALENT,
    LIBRARY_SCREENING, LIBRARY_PENDING, LIBRARY_DISCARDED,
    GRADE_S_SCORE, GRADE_A_SCORE, GRADE_B_SCORE,
)
from app.core.database import get_db, SessionLocal
from app.core.exceptions import NotFoundError
from app.schemas.common import ok
from app.utils.text import mask_phone, mask_email, to_json_array
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1", tags=["暂存库"])


def grade_of(score) -> str:
    """按总分定级：S≥85 / A≥75 / B≥60 / C<60"""
    value = float(score or 0)
    if value >= GRADE_S_SCORE:
        return "S"
    if value >= GRADE_A_SCORE:
        return "A"
    if value >= GRADE_B_SCORE:
        return "B"
    return "C"


def library_of(grade: str) -> str:
    """S/A → 候选人库，B → 人才库，C → 甄别库"""
    if grade in ("S", "A"):
        return LIBRARY_CANDIDATE
    if grade == "B":
        return LIBRARY_TALENT
    return LIBRARY_SCREENING


def _card(r, jd_map):
    from app.services import bars_service

    jd = jd_map.get(r.jd_id)
    bars = bars_service.load_persisted(r) or {}
    return {
        "id": r.id,
        "name": r.name or r.file_name,
        "file_name": r.file_name,
        "phone": mask_phone(r.phone),
        "email": mask_email(r.email),
        "education": r.education,
        "experience_years": r.experience_years,
        "major": r.major,
        "industry": r.industry,
        "skills": to_json_array(r.skills)[:8],
        "source_channel": r.source_channel,
        "jd_id": r.jd_id,
        "jd_title": jd.title if jd else None,
        "grade": r.grade,
        "match_score": r.match_score,
        "library": getattr(r, "library", None),
        "bars_confidence": getattr(r, "bars_confidence", None) or bars.get("confidence"),
        "bars_engine": getattr(r, "bars_engine", None) or bars.get("engine"),
        "bars_levels": bars.get("level_summary"),
        "bars_needs_review": bool(getattr(r, "bars_review", 0) or bars.get("needs_review")),
        "bars_veto": bool(getattr(r, "bars_veto", 0) or (bars.get("hard_gate") or {}).get("veto")),
        "created_at": str(r.created_at) if r.created_at else None,
    }


def _jd_map(db):
    from app.models.jd import JD
    return {j.id: j for j in db.query(JD).all()}


@router.get("/staging")
def list_staging(
    jd_id: int = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """岗位暂存库：人工筛重放行、等待 AI 筛选的简历"""
    from app.models.resume import Resume
    q = db.query(Resume).filter(Resume.library == LIBRARY_STAGING)
    if jd_id:
        q = q.filter(Resume.jd_id == jd_id)
    total = q.count()
    rows = (
        q.order_by(Resume.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    jd_map = _jd_map(db)
    return ok({
        "total": total,
        "items": [_card(r, jd_map) for r in rows],
        "jd_id": jd_id,
    })


@router.get("/staging/summary")
def staging_summary(db: Session = Depends(get_db)):
    """按岗位汇总暂存数量，供岗位卡片与筛选下拉使用"""
    from app.models.resume import Resume
    from app.models.jd import JD
    rows = (
        db.query(Resume.jd_id, Resume.id)
        .filter(Resume.library == LIBRARY_STAGING)
        .all()
    )
    counts = {}
    for jd_id, _ in rows:
        key = jd_id or 0
        counts[key] = counts.get(key, 0) + 1
    result = []
    for jd in db.query(JD).order_by(JD.id).all():
        result.append({"jd_id": jd.id, "title": jd.title, "count": counts.get(jd.id, 0)})
    unassigned = counts.get(0, 0)
    if unassigned:
        result.append({"jd_id": 0, "title": "未指定岗位", "count": unassigned})
    return ok({"positions": result, "total": len(rows)})


@router.get("/libraries")
def library_counts(db: Session = Depends(get_db)):
    """各库数量统计"""
    from app.models.resume import Resume
    rows = db.query(Resume.library, Resume.id).all()
    counts = {name: 0 for name in (
        LIBRARY_PENDING, LIBRARY_STAGING, LIBRARY_CANDIDATE,
        LIBRARY_TALENT, LIBRARY_SCREENING, LIBRARY_DISCARDED,
    )}
    for library, _ in rows:
        key = library or LIBRARY_PENDING
        counts[key] = counts.get(key, 0) + 1
    return ok({
        "counts": counts,
        "labels": {
            LIBRARY_PENDING: "待筛重",
            LIBRARY_STAGING: "岗位暂存库",
            LIBRARY_CANDIDATE: "候选人库",
            LIBRARY_TALENT: "人才库",
            LIBRARY_SCREENING: "甄别库",
            LIBRARY_DISCARDED: "重复丢弃",
        },
    })


@router.get("/library/{library_name}")
def list_library(
    library_name: str,
    jd_id: int = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """按库查看简历：候选人库 / 人才库 / 甄别库"""
    from app.models.resume import Resume
    allowed = {LIBRARY_CANDIDATE, LIBRARY_TALENT, LIBRARY_SCREENING}
    if library_name not in allowed:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="不支持的库名称")
    q = db.query(Resume).filter(Resume.library == library_name)
    if jd_id:
        q = q.filter(Resume.jd_id == jd_id)
    total = q.count()
    rows = (
        q.order_by(Resume.match_score.desc(), Resume.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    jd_map = _jd_map(db)
    return ok({
        "total": total,
        "library": library_name,
        "items": [_card(r, jd_map) for r in rows],
    })


class TransferRequest(BaseModel):
    resume_ids: List[int]
    target_library: str
    target_jd_id: int = None
    note: str = None


@router.post("/library/transfer")
def transfer_resumes(data: TransferRequest, db: Session = Depends(get_db)):
    """V2.5：跨库手动转移，可同时改库和岗位（S/A、B、C 三库间）"""
    from fastapi import HTTPException
    from app.models.resume import Resume
    from app.models.jd import JD
    from app.models.activity import Activity

    allowed = {LIBRARY_CANDIDATE, LIBRARY_TALENT, LIBRARY_SCREENING}
    if data.target_library not in allowed:
        raise HTTPException(status_code=400, detail="目标库不合法")
    if not data.resume_ids:
        raise HTTPException(status_code=400, detail="请先勾选简历")

    target_jd = None
    if data.target_jd_id:
        target_jd = db.query(JD).filter(JD.id == data.target_jd_id).first()
        if not target_jd:
            raise HTTPException(status_code=400, detail="目标岗位不存在")

    moved = []
    for rid in data.resume_ids:
        r = db.query(Resume).filter(Resume.id == rid).first()
        if not r:
            continue
        old_lib, old_jd = r.library, r.jd_id
        r.library = data.target_library
        if data.target_jd_id:
            r.jd_id = data.target_jd_id
            r.score_jd_id = data.target_jd_id
        r.graded_at = datetime.now()
        # 转移后阶段随目标库走
        r.stage = ("待评估" if data.target_library == LIBRARY_CANDIDATE
                   else data.target_library)
        db.add(Activity(
            actor_type="human", action="跨库转移",
            detail=(f"{r.name or r.file_name}：{old_lib or '待筛重'} → {data.target_library}"
                    + (f"，岗位调整至「{target_jd.title}」" if target_jd else "")
                    + (f"；{data.note}" if data.note else "")),
            resume_id=r.id, actor_name="招聘负责人",
        ))
        moved.append({"id": r.id, "name": r.name or r.file_name,
                      "from": old_lib, "to": data.target_library})

    db.commit()
    library_labels = {
        LIBRARY_CANDIDATE: "拟面试库", LIBRARY_TALENT: "人才库",
        LIBRARY_SCREENING: "甄选库",
    }
    return ok({
        "moved": moved,
        "count": len(moved),
        "target_library": library_labels.get(data.target_library, data.target_library),
    }, f"已将 {len(moved)} 份简历转移到「{library_labels.get(data.target_library, data.target_library)}」")


def _run_screen(jd_id: int, task_id: str, engine: str = None):
    """后台执行：对某岗位暂存库批量 BARS 判档并分级入库"""
    import json

    from app.models.resume import Resume
    from app.models.jd import JD
    from app.models.match import MatchResult
    from app.models.activity import Activity
    from app.services import bars_service
    from app.api.bars import bars_settings, semantic_of

    db = SessionLocal()
    try:
        jd = db.query(JD).filter(JD.id == jd_id).first()
        if not jd:
            task_service.fail(task_id, "岗位不存在")
            return
        resumes = (
            db.query(Resume)
            .filter(Resume.library == LIBRARY_STAGING, Resume.jd_id == jd_id)
            .all()
        )
        if not resumes:
            task_service.complete(task_id, {
                "jd_id": jd_id, "jd_title": jd.title,
                "counts": {"S": 0, "A": 0, "B": 0, "C": 0}, "total": 0,
                "message": "该岗位暂存库暂无简历",
            })
            return

        cfg = bars_settings()
        engine = engine if engine in ("rule", "llm", "hybrid") else cfg["engine"]
        task_service.update(task_id, 15, f"正在计算 {len(resumes)} 份简历与「{jd.title}」的语义相似度...")
        sims = semantic_of(jd.text, resumes)

        # 规则判档先跑一遍：确定性高、可批量，同时给出排序供模型复核取前 N
        task_service.update(task_id, 30, "正在按行为锚点逐维度规则判档...")

        def _on_bars(i, total, resume):
            task_service.update(task_id, 30 + int(60 * (i - 1) / max(1, total)),
                                f"模型按评分卡复核 {i}/{total}：{resume.name or resume.file_name}")

        # 与「职位匹配」共用同一份批处理实现，保证两条链路的判档口径完全一致
        judged = bars_service.evaluate_batch(
            jd, resumes, sems=sims, engine=engine,
            confidence_min=cfg["confidence_min"], llm_top_n=cfg["llm_top_n"],
            on_progress=_on_bars)

        counts = {"S": 0, "A": 0, "B": 0, "C": 0}
        summary = []
        now = datetime.now()
        for idx, item in enumerate(judged):
            r = item["resume"]
            res = item["result"]
            bars_service.persist(r, res)
            grade = res["grade"]
            target = library_of(grade)
            r.grade = grade
            r.match_score = int(round(res["score"]))
            r.score_jd_id = jd.id
            r.jd_id = jd.id
            r.library = target
            r.screened_at = now
            r.graded_at = now
            r.stage = "待评估" if target == LIBRARY_CANDIDATE else target
            counts[grade] += 1
            summary.append({
                "resume_id": r.id, "name": r.name or r.file_name,
                "score": r.match_score, "grade": grade, "library": target,
                "confidence": res["confidence"], "levels": res["level_summary"],
                "engine": res["engine"], "needs_review": res["needs_review"],
                "veto": res["hard_gate"]["veto"],
                "flags": res["flags"],
            })
            reason = res.get("llm_note") or "；".join(res["flags"]) or (
                f"BARS 档位 {res['level_summary']}，置信度 {res['confidence']}"
            )
            db.add(MatchResult(
                task_id=task_id, match_type="staging_screen",
                target_resume_id=r.id, score=float(res["score"]),
                reason=reason, rank=idx + 1,
                bars_detail=json.dumps(res, ensure_ascii=False),
                bars_confidence=res["confidence"],
            ))

        review_cnt = sum(1 for x in summary if x["needs_review"])
        db.add(Activity(
            actor_type="ai", action="暂存库BARS筛选",
            detail=(f"「{jd.title}」暂存库 {len(resumes)} 份简历按 BARS 判档（{engine}）："
                    f"S {counts['S']} / A {counts['A']} → 候选人库；"
                    f"B {counts['B']} → 人才库；C {counts['C']} → 甄别库；"
                    f"需人工复核 {review_cnt} 份"),
        ))
        db.commit()
        task_service.complete(task_id, {
            "jd_id": jd_id,
            "jd_title": jd.title,
            "counts": counts,
            "total": len(resumes),
            "engine": engine,
            "needs_review": review_cnt,
            "results": summary,
            "message": "BARS 判档完成，已按档位分级入库",
        })
    except Exception as e:
        task_service.fail(task_id, str(e))
    finally:
        db.close()


@router.post("/staging/{jd_id}/screen")
def screen_staging(jd_id: int, engine: str = None, db: Session = Depends(get_db)):
    """人工触发：对该岗位暂存库全部简历批量 BARS 判档并分级入库（后台任务）"""
    from app.models.jd import JD

    jd = db.query(JD).filter(JD.id == jd_id).first()
    if not jd:
        raise NotFoundError("岗位不存在")
    for task in task_service.list_running(task_type="screen_jd", recent_seconds=0):
        if (task.get("params") or {}).get("jd_id") == jd_id:
            return ok({"task_id": task["task_id"], "jd_id": jd_id, "jd_title": jd.title},
                      "该岗位正在判档中")
    task_id = task_service.create("screen_jd", {"jd_id": jd_id, "jd_title": jd.title,
                                                "engine": engine})
    threading.Thread(target=_run_screen, args=(jd_id, task_id, engine), daemon=True).start()
    return ok({"task_id": task_id, "jd_id": jd_id, "jd_title": jd.title}, "BARS 判档任务已创建")


@router.get("/staging/{task_id}/screen-result")
def screen_result(task_id: str):
    """获取暂存库 AI 筛选任务结果"""
    task = task_service.get(task_id)
    if not task:
        raise NotFoundError("任务不存在")
    result = task.get("result") or {}
    return ok({
        "status": task["status"],
        "progress": task["progress"],
        "message": task["message"],
        "counts": result.get("counts", {}),
        "results": result.get("results", []),
    })
