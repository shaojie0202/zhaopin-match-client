"""简历 API"""
import os
import re
import json
import uuid
import shutil
import hashlib
import threading
from pathlib import Path
from fastapi import APIRouter, Depends, UploadFile, File, Form, Query, BackgroundTasks, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List

from app.core.config import (
    UPLOAD_DIR, MAX_FILE_SIZE, ALLOWED_EXTENSIONS, LIBRARY_PENDING,
)
from app.core.database import get_db, SessionLocal
from app.core.exceptions import FileTypeError, FileTooLargeError, NotFoundError
from app.schemas.common import ok
from app.schemas.resume import TagUpdate
from app.utils.text import (
    content_hash, from_json_array, mask_email, mask_phone, to_json_array,
)
import app.repositories.resume_repo as repo
from app.services import parser_service, dedupe_service, resume_delete_service, bars_service
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/resumes", tags=["简历库"])


def _library_candidates(db, new_resume) -> list:
    """取库里可能与新简历同人的候选。

    以前筛重只拿导入任务自己的 pool 快照比对：用户同时导入两批相同文件时，
    两个任务各看各的快照，互相看不见对方刚入库的那份，
    于是「贾瑞峰 ×2」「任时琼 ×2」这类重复对**根本不会生成重复组**，
    简历就卡在「待筛重」里，没法转入岗位暂存库、也没法参与匹配。

    库不大时整库取出来比对（口径与人工扫描完全一致，规范化后的姓名/电话也能命中）；
    库很大时按身份字段预筛，避免每导入一份就全量比对。
    """
    from sqlalchemy import or_
    from app.models.resume import Resume

    base = db.query(Resume).filter(
        Resume.id != new_resume.id,
        Resume.duplicate_status != "discarded",
    )
    total = db.query(Resume.id).filter(
        Resume.duplicate_status != "discarded").count()
    if total <= 2000:
        return base.all()

    conds = []
    if new_resume.name:
        conds.append(Resume.name == new_resume.name)
    if new_resume.phone:
        conds.append(Resume.phone == new_resume.phone)
    if new_resume.email:
        conds.append(Resume.email == new_resume.email)
    if new_resume.content_hash:
        conds.append(Resume.content_hash == new_resume.content_hash)
    if not conds:
        return []
    return base.filter(or_(*conds)).all()


def _register_import_duplicates(db, new_resume, pool: list) -> int:
    """入库即筛重：与已有简历按姓名/电话/邮箱任一项一致比对，生成待人工处理的分组"""
    from app.models.dedupe import DuplicateGroup, DuplicateGroupItem

    # 用库里实时查到的候选（不再依赖导入任务自己的旧快照）
    candidates = _library_candidates(db, new_resume)

    hits = dedupe_service.match_against_library(new_resume, candidates)
    if not hits:
        return 0

    # 同一个人已经被分到某个待处理组里了 → 并进去，别再拆一个新组出来
    hit_ids = [h["resume"].id for h in hits]
    pending_ids = {gi.group_id for gi in db.query(DuplicateGroupItem).filter(
        DuplicateGroupItem.resume_id.in_(hit_ids)).all()}
    if pending_ids:
        existing_group = db.query(DuplicateGroup).filter(
            DuplicateGroup.id.in_(pending_ids),
            DuplicateGroup.status == "pending",
        ).first()
        if existing_group is not None:
            already = db.query(DuplicateGroupItem).filter(
                DuplicateGroupItem.group_id == existing_group.id,
                DuplicateGroupItem.resume_id == new_resume.id,
            ).first()
            if not already:
                hit = hits[0]
                db.add(DuplicateGroupItem(
                    group_id=existing_group.id,
                    resume_id=new_resume.id,
                    similarity=hit["text_similarity"],
                    match_field="、".join(hit["matched_fields"]),
                    field_details=json.dumps(hit["fields"], ensure_ascii=False),
                    decision="pending",
                ))
            if new_resume.dedupe_status in (None, "pending"):
                new_resume.dedupe_status = "analyzed"
            if not new_resume.dedupe_group_id:
                new_resume.dedupe_group_id = existing_group.id
            db.commit()
            return len(hits)

    analysis = dedupe_service.analysis_from_hits(new_resume, hits)
    group = DuplicateGroup(
        group_type="suspect", status="pending", source="import",
        analysis=json.dumps(analysis, ensure_ascii=False),
    )
    db.add(group)
    db.flush()
    details_map = {h["resume"].id: h for h in hits}
    for member in [new_resume] + [h["resume"] for h in hits]:
        h = details_map.get(member.id)
        matched = h["matched_fields"] if h else []
        db.add(DuplicateGroupItem(
            group_id=group.id,
            resume_id=member.id,
            similarity=h["text_similarity"] if h else None,
            match_field="、".join(matched) if matched else None,
            field_details=json.dumps(h["fields"], ensure_ascii=False) if h else None,
            decision="pending",
        ))
        if member.dedupe_status in (None, "pending"):
            member.dedupe_status = "analyzed"
        if not member.dedupe_group_id:
            member.dedupe_group_id = group.id
    db.commit()
    return len(hits)


def _save_and_parse(files_data: list, task_id: str, source_channel: str = "批量导入", jd_id: int = None):
    """后台任务：保存文件并解析入库"""
    from app.core.database import SessionLocal
    db = SessionLocal()
    try:
        total = len(files_data)
        pool = list(repo.list_all(db))
        # 已经入库过的"同一个文件"（字节级相同）直接跳过：
        # 上一次导入被中断时重导同一批文件，不会再堆出一堆待人工处理的重复组
        from app.models.resume import Resume
        existing_hashes = {r.file_hash for r in db.query(Resume.file_hash)
                           .filter(Resume.file_hash.isnot(None)).all()}
        dedupe_hits = 0
        skipped = 0
        skipped_names = []
        for idx, (filename, content) in enumerate(files_data):
            task_service.update(
                task_id,
                int((idx + 1) / total * 100),
                f"正在解析第 {idx + 1}/{total} 份简历：{filename}",
            )
            fh = hashlib.sha256(content).hexdigest()
            if fh in existing_hashes:
                skipped += 1
                skipped_names.append(filename)
                task_service.update(
                    task_id,
                    int((idx + 1) / total * 100),
                    f"跳过已入库的同一文件（第 {idx + 1}/{total} 份）：{filename}",
                )
                continue
            ext = Path(filename).suffix.lower()
            saved_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
            with open(saved_path, "wb") as f:
                f.write(content)

            try:
                parsed = parser_service.parse_resume(str(saved_path))
                # V2.10：先按文件名+页眉痕迹识别来源，再用它决定落库渠道
                from app.services import source_service
                guess = source_service.detect(filename, parsed["raw_text"])
                if source_channel == "自动识别":
                    channel_value = guess["channel"] if guess["auto_ok"] else source_service.UNKNOWN
                else:
                    channel_value = source_channel
                resume = repo.create(db, {
                    "file_name": filename,
                    "file_path": str(saved_path),
                    "file_hash": parsed["file_hash"],
                    "content_hash": parsed.get("content_hash"),
                    "raw_text": parsed["raw_text"],
                    "name": parsed["name"],
                    "phone": parsed["phone"],
                    "email": parsed["email"],
                    "skills": from_json_array(parsed["skills"]),
                    "experience_years": parsed["experience_years"],
                    "education": parsed["education"],
                    "summary": parsed["summary"],
                    "industry": parsed.get("industry"),
                    "expected_salary": parsed.get("expected_salary"),
                    "expected_location": parsed.get("expected_location"),
                    "company_history": from_json_array(parsed.get("company_history", [])),
                    "major": parsed.get("major"),
                    "certificates": from_json_array(parsed.get("certificates", [])),
                    "age": parsed.get("age") or None,
                    "gender": parsed.get("gender") or None,
                    "parse_status": "success",
                    "parse_method": parsed["parse_method"],
                    "stage": "待评估",
                    "source_channel": channel_value,
                    "source_auto": guess["channel"],
                    "source_confidence": guess["confidence"],
                    "source_evidence": guess["evidence"][:250],
                    "source_locked": 0,
                    "jd_id": jd_id,
                })
                # V2.4：入库第一道闸门——按姓名/电话/邮箱筛重，不自动归集
                dedupe_hits += _register_import_duplicates(db, resume, pool)
                pool.append(resume)
                if parsed.get("file_hash"):
                    existing_hashes.add(parsed["file_hash"])
                try:
                    from app.models.activity import Activity
                    db.add(Activity(
                        actor_type="system",
                        action="简历接入",
                        detail=f"{parsed.get('name') or filename} 已接入待筛重"
                               f"（{parsed.get('education') or '学历未知'}·{channel_value}）",
                    ))
                    db.commit()
                except Exception:
                    db.rollback()
            except Exception as e:
                # 解析失败也入库，标记 failed
                repo.create(db, {
                    "file_name": filename,
                    "file_path": str(saved_path),
                    "parse_status": "failed",
                    "parse_method": "error",
                    "raw_text": f"解析失败: {e}",
                })
        task_service.complete(task_id, {
            "imported": total - skipped,
            "skipped": skipped,
            "skipped_names": skipped_names[:10],
            "dedupe_hits": dedupe_hits,
            "message": (f"导入 {total - skipped} 份"
                        + (f"，跳过 {skipped} 份已入库的同一文件" if skipped else "")
                        + f"，检出 {dedupe_hits} 处身份字段疑似重复，待人工处理"),
        })
    finally:
        db.close()


@router.post("/import")
async def import_resumes(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    source_channel: str = Form("批量导入"),
    jd_id: int = Form(None),
):
    """批量导入简历"""
    files_data = []
    for file in files:
        ext = Path(file.filename or "").suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise FileTypeError(f"不支持的文件类型: {ext}")
        content = await file.read()
        if len(content) > MAX_FILE_SIZE:
            raise FileTooLargeError()
        files_data.append((file.filename, content))

    task_id = task_service.create("import", {"count": len(files_data)})
    # 用线程执行，避免阻塞事件循环
    thread = threading.Thread(target=_save_and_parse, args=(files_data, task_id, source_channel, jd_id), daemon=True)
    thread.start()
    return ok({"task_id": task_id, "message": "导入任务已创建"}, "导入任务已创建")


@router.post("/sources/detect")
def detect_sources(
    payload: dict = None,
    db: Session = Depends(get_db),
):
    """批量识别来源：从文件名与页眉痕迹判定渠道

    body 可传 {"dry_run": true} 只看结果不落库、
    {"overwrite": false} 只补空值不覆盖已有来源。
    人工锁定（source_locked=1）的简历永远不会被覆盖。
    """
    from app.services import source_service
    payload = payload or {}
    dry_run = bool(payload.get("dry_run"))
    overwrite = payload.get("overwrite", True)
    result = source_service.backfill(db, overwrite=overwrite, dry_run=dry_run)
    if not dry_run and result["changed"]:
        try:
            from app.models.activity import Activity
            db.add(Activity(
                actor_type="system",
                action="识别来源",
                detail=f"按文件名与页眉痕迹识别 {result['scanned']} 份，"
                       f"更新 {result['changed']} 份来源，"
                       f"{result['unidentified']} 份无可识别痕迹",
            ))
            db.commit()
        except Exception:
            db.rollback()
    return ok(result, "来源识别完成" if not dry_run else "仅为预演，未写入数据库")


@router.patch("/{resume_id}/source")
def set_source(resume_id: int, payload: dict, db: Session = Depends(get_db)):
    """人工指定来源：写入即锁定，后续批量识别不再覆盖"""
    resume = repo.get(db, resume_id)
    if not resume:
        raise NotFoundError("简历不存在")
    channel = str((payload or {}).get("channel") or "").strip()
    if not channel:
        raise NotFoundError("请指定来源渠道")
    resume.source_channel = channel
    resume.source_locked = 1
    resume.source_evidence = "人工指定"
    db.commit()
    return ok({"id": resume.id, "source_channel": resume.source_channel,
               "source_locked": 1}, "来源已更新并锁定")


@router.get("")
def list_resumes(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    tag: str = None,
    db: Session = Depends(get_db),
):
    """简历列表（敏感字段脱敏）"""
    total, items = repo.list_paginated(db, page, page_size, tag)
    # V2.3 归集后展示所属岗位名
    try:
        from app.models.jd import JD
        jd_map = {j.id: j.title for j in db.query(JD).all()}
    except Exception:
        jd_map = {}
    result = []
    for r in items:
        bars = bars_service.load_persisted(r) or {}
        result.append({
            "id": r.id,
            "file_name": r.file_name,
            "name": r.name,
            "phone": mask_phone(r.phone),
            "email": mask_email(r.email),
            "skills": to_json_array(r.skills),
            "experience_years": r.experience_years,
            "education": r.education,
            "major": r.major if hasattr(r, "major") else None,
            "industry": r.industry if hasattr(r, "industry") else None,
            "expected_salary": r.expected_salary if hasattr(r, "expected_salary") else None,
            "expected_location": r.expected_location if hasattr(r, "expected_location") else None,
            "age": r.age if hasattr(r, "age") else None,
            "gender": r.gender if hasattr(r, "gender") else None,
            "tags": to_json_array(r.tags),
            "parse_status": r.parse_status,
            "parse_method": r.parse_method,
            "duplicate_status": r.duplicate_status,
            # V2.1 招聘流程字段
            "stage": r.stage or "待评估",
            "grade": r.grade,
            "match_score": r.match_score,
            "source_channel": r.source_channel,
            # V2.10 来源识别依据，前端用于展示「凭什么判成这个来源」
            "source_auto": getattr(r, "source_auto", None),
            "source_confidence": getattr(r, "source_confidence", None),
            "source_evidence": getattr(r, "source_evidence", None),
            "source_locked": getattr(r, "source_locked", 0) or 0,
            "jd_id": r.jd_id,
            "jd_title": jd_map.get(r.jd_id),
            # V2.4 筛重与库归属
            "library": getattr(r, "library", None) or LIBRARY_PENDING,
            "dedupe_status": getattr(r, "dedupe_status", None) or "pending",
            "dedupe_group_id": getattr(r, "dedupe_group_id", None),
            "score_jd_id": getattr(r, "score_jd_id", None),
            # V2.11.6 BARS 判档结论（与评审页、职位管理同一份数据）
            "bars_levels": bars.get("level_summary"),
            "bars_confidence": getattr(r, "bars_confidence", None),
            "bars_engine": getattr(r, "bars_engine", None),
            "created_at": str(r.created_at) if r.created_at else None,
        })
    return ok({"total": total, "items": result})


def _do_reparse(task_id: str):
    """后台任务：V2.5 全字段重解析（修复姓名双字重复、带空格电话、学历年限技能）"""
    from app.services.llm_service import llm_service
    from app.utils.text import normalize_education, undo_double_char, extract_identity_fields

    db = None
    try:
        db = SessionLocal()
        resumes = repo.list_all(db)
        updated = 0
        failed = 0
        fixed_identity = 0
        for idx, r in enumerate(resumes):
            task_service.update(
                task_id,
                int((idx + 1) / len(resumes) * 100) if resumes else 100,
                f"正在重新解析 {idx + 1}/{len(resumes)}：{r.name or r.file_name}",
            )
            if not r.raw_text or r.raw_text.startswith("解析失败"):
                failed += 1
                continue
            try:
                # 先清洗双字重复，再交给 LLM（与导入新流程一致）
                cleaned = undo_double_char(r.raw_text)
                structured = llm_service.extract_resume_info(cleaned)
            except Exception:
                # LLM 不可用时仍做正则身份兜底
                structured = {}
                cleaned = undo_double_char(r.raw_text)

            for f in ("name", "education", "major", "industry", "gender", "summary"):
                if structured.get(f):
                    structured[f] = undo_double_char(str(structured[f]))

            # 身份字段：LLM 结果与正则兜底，正则优先修电话（11 位纯数字）
            identity = extract_identity_fields(cleaned)
            name = structured.get("name") or r.name
            phone = identity.get("phone") or re.sub(r"\D", "", str(structured.get("phone") or "")) or r.phone
            email = structured.get("email") or identity.get("email") or r.email
            if phone and re.fullmatch(r"1[3-9]\d{9}", phone):
                pass
            else:
                phone = identity.get("phone") or r.phone
            if (name != r.name) or (phone != r.phone) or (email != r.email):
                fixed_identity += 1

            skills = structured.get("skills", [])
            if isinstance(skills, str):
                skills = [s.strip() for s in skills.split(",") if s.strip()]
            company_history = structured.get("company_history", [])
            if isinstance(company_history, str):
                import json
                try:
                    company_history = json.loads(company_history)
                except (json.JSONDecodeError, TypeError):
                    company_history = []
            certificates = structured.get("certificates", [])
            if isinstance(certificates, str):
                certificates = [s.strip() for s in certificates.split(",") if s.strip()]
            education, edu_major = normalize_education(structured.get("education"))

            update = {
                "raw_text": cleaned,
                # 清洗后的正文变了，正文哈希同步重算（V2.11）
                "content_hash": content_hash(cleaned),
                "name": name,
                "phone": phone,
                "email": email,
                "skills": from_json_array(skills) or r.skills,
                "industry": structured.get("industry") or None,
                "expected_salary": structured.get("expected_salary") or None,
                "expected_location": structured.get("expected_location") or None,
                "company_history": from_json_array(company_history),
                "major": (structured.get("major") or "").strip() or edu_major or None,
                "certificates": from_json_array(certificates),
                "age": structured.get("age") or None,
                "gender": structured.get("gender") or None,
                "education": education or r.education,
                # 字段变了，旧的 BARS 判档即失效：清空明细并标记需重新判档
                "bars_detail": None,
                "bars_confidence": None,
                "bars_engine": None,
                "bars_review": 1,
                "bars_veto": 0,
            }
            years = structured.get("experience_years")
            if years not in (None, "", 0):
                try:
                    update["experience_years"] = int(years)
                except (TypeError, ValueError):
                    pass
            repo.update(db, r, update)
            updated += 1
        task_service.complete(task_id, {
            "total": len(resumes), "updated": updated,
            "failed": failed, "fixed_identity": fixed_identity,
        })
    except Exception as e:
        task_service.fail(task_id, str(e))
    finally:
        if db is not None:
            db.close()


@router.post("/reparse")
def reparse_resumes():
    """V2.5：全字段重新解析（后台任务）

    修复双字重复姓名、带空格虚拟电话、学历/年限/技能不准。
    用已存的 raw_text 先清洗再重跑抽取，不重新读文件、不删数据。
    完成后建议到「简历筛重」页补扫一次，校正身份重复。
    """
    task_id = task_service.create("reparse", {})
    thread = threading.Thread(target=_do_reparse, args=(task_id,), daemon=True)
    thread.start()
    return ok({"task_id": task_id}, "重新解析任务已创建")


@router.get("/{resume_id}")
def get_resume(resume_id: int, db: Session = Depends(get_db)):
    """简历详情"""
    r = repo.get(db, resume_id)
    if not r:
        raise NotFoundError("简历不存在")
    return ok({
        "id": r.id,
        "file_name": r.file_name,
        "name": r.name,
        "phone": r.phone,
        "email": r.email,
        "skills": to_json_array(r.skills),
        "experience_years": r.experience_years,
        "education": r.education,
        "major": r.major if hasattr(r, "major") else None,
        "industry": r.industry if hasattr(r, "industry") else None,
        "expected_salary": r.expected_salary if hasattr(r, "expected_salary") else None,
        "expected_location": r.expected_location if hasattr(r, "expected_location") else None,
        "company_history": to_json_array(r.company_history) if hasattr(r, "company_history") else [],
        "certificates": to_json_array(r.certificates) if hasattr(r, "certificates") else [],
        "age": r.age if hasattr(r, "age") else None,
        "gender": r.gender if hasattr(r, "gender") else None,
        "summary": r.summary,
        "tags": to_json_array(r.tags),
        "raw_text": r.raw_text,
        "parse_status": r.parse_status,
        "duplicate_status": r.duplicate_status,
        "created_at": str(r.created_at) if r.created_at else None,
    })


@router.put("/{resume_id}/tags")
def update_tags(resume_id: int, data: TagUpdate, db: Session = Depends(get_db)):
    """更新简历标签"""
    r = repo.get(db, resume_id)
    if not r:
        raise NotFoundError("简历不存在")
    repo.update(db, r, {"tags": from_json_array(data.tags)})
    return ok({"id": resume_id, "tags": data.tags})


class BatchDeleteIn(BaseModel):
    ids: List[int]
    force: bool = False


def _audit_delete(db: Session, stat: dict) -> None:
    """删除是破坏性操作，必须留痕：操作日志 + 活动流"""
    from app.models.activity import Activity
    from app.models.log import OperationLog
    if not stat.get("deleted"):
        return
    detail = (f"删除简历 {stat['deleted']} 份：{'、'.join(stat.get('deleted_names') or [])}"
              f"；连带清理原件 {stat.get('files', 0)} 个"
              + (f"、面试记录 {stat['interviews']} 条" if stat.get("interviews") else ""))
    db.add(Activity(actor_type="human", action="删除简历", detail=detail))
    for rid in stat.get("deleted_ids") or []:
        db.add(OperationLog(user_id=1, action="delete", target_type="resume", target_id=rid))
    db.commit()


@router.post("/delete-preview")
def delete_preview(payload: BatchDeleteIn, db: Session = Depends(get_db)):
    """删除前预检：哪些可删、哪些被面试记录挡住（前端据此决定是否要二次确认）"""
    return ok(resume_delete_service.check(db, payload.ids))


@router.post("/batch-delete")
def batch_delete(payload: BatchDeleteIn, db: Session = Depends(get_db)):
    """批量删除简历：连带删除原件、匹配结果、去重分组项；有面试记录默认拒绝"""
    stat = resume_delete_service.delete_many(db, payload.ids, force=payload.force)
    if not stat["deleted"]:
        raise HTTPException(
            status_code=409,
            detail="；".join(f"{b['name']}：{b['reason']}" for b in stat["blocked"])
                   or "这些简历已不存在",
        )
    _audit_delete(db, stat)
    msg = f"已删除 {stat['deleted']} 份简历"
    if stat["blocked"]:
        msg += f"，另有 {len(stat['blocked'])} 份因有面试记录未删"
    return ok(stat, msg)


@router.delete("/{resume_id}")
def delete_resume(resume_id: int, force: bool = Query(False, description="连同面试记录一起删"),
                  db: Session = Depends(get_db)):
    """删除单份简历"""
    stat = resume_delete_service.delete_many(db, [resume_id], force=force)
    if not stat["deleted"]:
        if stat["blocked"]:
            raise HTTPException(status_code=409, detail=stat["blocked"][0]["reason"])
        raise NotFoundError("简历不存在")
    _audit_delete(db, stat)
    return ok(stat, "删除成功")
