"""导出 API"""
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from fastapi import Depends
from app.core.database import get_db
from app.core.exceptions import NotFoundError
from app.services import export_service
from app.services.task_service import task_service
from app.services import dedupe_service
import app.repositories.resume_repo as resume_repo
from io import BytesIO

router = APIRouter(prefix="/api/v1/exports", tags=["导出"])


@router.get("/matching/{task_id}")
def export_matching(task_id: str, format: str = Query("xlsx", pattern="^(xlsx|csv)$")):
    task = task_service.get(task_id)
    if not task or task["status"] != "completed":
        raise NotFoundError("匹配任务不存在或未完成")
    results = (task["result"] or {}).get("results", [])
    # 导出服务需要完整 resume 对象，这里用简化数据构造
    from types import SimpleNamespace
    items = []
    for r in results:
        resume = SimpleNamespace(
            name=r.get("name"), phone=r.get("phone"), email=r.get("email"),
            experience_years=r.get("experience_years"), education=r.get("education"),
        )
        items.append({
            "rank": r.get("rank"), "resume": resume, "score": r.get("score"),
            "reason": r.get("reason"), "matched_skills": r.get("matched_skills", []),
        })
    content = export_service.export_matching_report(items, format)
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if format == "xlsx" else "text/csv"
    filename = f"matching_report.{format}"
    return StreamingResponse(
        BytesIO(content), media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/dedupe")
def export_dedupe(format: str = Query("xlsx", pattern="^(xlsx|csv)$"), db: Session = Depends(get_db)):
    resumes = resume_repo.list_all(db)
    report = dedupe_service.scan_duplicates(resumes)
    content = export_service.export_dedupe_report(
        report["exact_groups"], report["suspect_groups"], format
    )
    media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if format == "xlsx" else "text/csv"
    filename = f"dedupe_report.{format}"
    return StreamingResponse(
        BytesIO(content), media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
