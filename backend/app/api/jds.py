"""JD 管理 API"""
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.exceptions import AIServiceError, NotFoundError
from app.schemas.common import ok
from app.schemas.jd import JDCreate, JDUpdate
from app.utils.text import from_json_array, to_json_array
import app.repositories.jd_repo as repo

router = APIRouter(prefix="/api/v1/jds", tags=["JD管理"])


def _jd_out(jd, candidate_count: Optional[int] = None):
    return {
        "id": jd.id,
        "title": jd.title,
        "text": jd.text,
        "requirements": jd.requirements,
        "tags": to_json_array(jd.tags),
        # V2.0 五维权重与硬性条件
        "weight_hard": jd.weight_hard if hasattr(jd, "weight_hard") else 20,
        "weight_skill": jd.weight_skill if hasattr(jd, "weight_skill") else 35,
        "weight_industry": jd.weight_industry if hasattr(jd, "weight_industry") else 15,
        "weight_stability": jd.weight_stability if hasattr(jd, "weight_stability") else 10,
        "weight_salary_location": jd.weight_salary_location if hasattr(jd, "weight_salary_location") else 20,
        "min_education": jd.min_education if hasattr(jd, "min_education") else None,
        "min_years": jd.min_years if hasattr(jd, "min_years") else None,
        "required_major": jd.required_major if hasattr(jd, "required_major") else None,
        "required_certificates": to_json_array(jd.required_certificates) if hasattr(jd, "required_certificates") else [],
        "target_industry": jd.target_industry if hasattr(jd, "target_industry") else None,
        "salary_range": jd.salary_range if hasattr(jd, "salary_range") else None,
        "work_location": jd.work_location if hasattr(jd, "work_location") else None,
        "headcount": jd.headcount if hasattr(jd, "headcount") else 1,
        # V2.3 已归集到本岗位的候选人数
        "candidate_count": candidate_count,
        "created_at": str(jd.created_at) if jd.created_at else None,
        "updated_at": str(jd.updated_at) if jd.updated_at else None,
    }


@router.get("")
def list_jds(db: Session = Depends(get_db)):
    from app.models.resume import Resume
    counts = dict(
        db.query(Resume.jd_id, func.count(Resume.id))
        .filter(Resume.jd_id.isnot(None))
        .group_by(Resume.jd_id)
        .all()
    )
    return ok([_jd_out(j, counts.get(j.id, 0)) for j in repo.list_all(db)])


class JDDraftRequest(BaseModel):
    title: str
    hints: Optional[str] = None


@router.post("/generate-draft")
def generate_draft(data: JDDraftRequest):
    """按职位名称调大模型生成通用岗位职责 + 任职要求（仅出草稿，需人工确认后保存）"""
    title = (data.title or "").strip()
    if not title:
        raise AIServiceError("请先填写职位名称")
    from app.services.llm_service import llm_service
    if not llm_service.is_available():
        raise AIServiceError("本地大模型未启动，无法生成 JD，请手动填写或先启动 Ollama")
    draft = llm_service.generate_jd_draft(title, data.hints or "")
    return ok(draft, "JD 草稿已生成")


@router.get("/{jd_id}")
def get_jd(jd_id: int, db: Session = Depends(get_db)):
    jd = repo.get(db, jd_id)
    if not jd:
        raise NotFoundError("JD 不存在")
    return ok(_jd_out(jd))


@router.get("/{jd_id}/candidates")
def jd_candidates(jd_id: int, db: Session = Depends(get_db)):
    """该职位下已归集的候选人（匹配后自动归集，按总分降序）"""
    from app.core.config import MATCH_COLLECT_SCORE
    from app.models.resume import Resume

    jd = repo.get(db, jd_id)
    if not jd:
        raise NotFoundError("JD 不存在")
    rows = (
        db.query(Resume)
        .filter(Resume.jd_id == jd_id)
        .order_by(Resume.match_score.is_(None), Resume.match_score.desc())
        .all()
    )
    from app.services import bars_service
    cards = [{
        "id": r.id,
        "name": r.name or r.file_name,
        "score": r.match_score,
        "grade": r.grade,
        "stage": r.stage or "待评估",
        # 早期规则（全量归集）留下的低分挂靠，标记出来，重新匹配后会自动校正
        "below_threshold": r.match_score is not None and r.match_score < MATCH_COLLECT_SCORE,
        # V2.11.6：与简历库同一套口径，职位管理里直接能看到库归属与 BARS 档位
        "library": getattr(r, "library", None),
        "bars_levels": (bars_service.load_persisted(r) or {}).get("level_summary"),
        "bars_confidence": getattr(r, "bars_confidence", None),
        "bars_needs_review": bool(getattr(r, "bars_review", 0)),
        "education": r.education,
        "experience_years": r.experience_years,
        "major": r.major,
        "industry": r.industry,
        "expected_salary": r.expected_salary,
        "expected_location": r.expected_location,
        "skills": to_json_array(r.skills)[:6],
        "summary": r.summary,
    } for r in rows]
    return ok({
        "jd_id": jd.id,
        "jd_title": jd.title,
        "total": len(cards),
        "collect_threshold": MATCH_COLLECT_SCORE,
        "candidates": cards,
    })


@router.post("")
def create_jd(data: JDCreate, db: Session = Depends(get_db)):
    jd = repo.create(db, {
        "title": data.title,
        "text": data.text,
        "requirements": data.requirements,
        "tags": from_json_array(data.tags),
        "weight_hard": data.weight_hard,
        "weight_skill": data.weight_skill,
        "weight_industry": data.weight_industry,
        "weight_stability": data.weight_stability,
        "weight_salary_location": data.weight_salary_location,
        "min_education": data.min_education,
        "min_years": data.min_years,
        "required_major": data.required_major,
        "required_certificates": from_json_array(data.required_certificates),
        "target_industry": data.target_industry,
        "salary_range": data.salary_range,
        "work_location": data.work_location,
        "headcount": data.headcount or 1,
    })
    return ok(_jd_out(jd), "创建成功")


@router.put("/{jd_id}")
def update_jd(jd_id: int, data: JDUpdate, db: Session = Depends(get_db)):
    jd = repo.get(db, jd_id)
    if not jd:
        raise NotFoundError("JD 不存在")
    update_data = data.model_dump(exclude_unset=True)
    if "tags" in update_data:
        update_data["tags"] = from_json_array(update_data["tags"])
    if "required_certificates" in update_data:
        update_data["required_certificates"] = from_json_array(update_data["required_certificates"])
    repo.update(db, jd, update_data)
    return ok(_jd_out(jd), "更新成功")


@router.delete("/{jd_id}")
def delete_jd(jd_id: int, db: Session = Depends(get_db)):
    if not repo.delete(db, jd_id):
        raise NotFoundError("JD 不存在")
    return ok({"id": jd_id}, "删除成功")
