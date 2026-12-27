"""候选人流程 / 评审 / 人才库 / 面试 API（V2.1）

看板按招聘阶段分组；评审页复用五维打分器输出维度明细；
人才库聚合已淘汰/入库候选人与技能标签。
"""
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.resume import Resume
from app.models.jd import JD
from app.models.interview import Interview
from app.schemas.common import ok
from app.services import scoring_service
from app.utils.text import to_json_array

router = APIRouter(prefix="/api/v1", tags=["candidates"])

# 看板列定义（Offer 归入「Offer/入职」列，已淘汰与人才库只在汇总里计）
BOARD_COLUMNS = [
    ("待评估", "待评估"),
    ("初试", "初试"),
    ("复试", "复试"),
    ("背调", "背调"),
    ("待发Offer", "待发 Offer"),
    ("Offer/入职", "Offer / 入职"),
    ("已入职", "已入职"),
]

STAGE_ALIAS = {"Offer": "Offer/入职"}


def _log(db, actor_type, action, detail, resume_id=None, actor_name=None):
    from app.models.activity import Activity
    db.add(Activity(actor_type=actor_type, actor_name=actor_name,
                    action=action, detail=detail, resume_id=resume_id))
    db.commit()


def _jd_map(db):
    return {j.id: j for j in db.query(JD).all()}


def _card(r, jd_map):
    from app.services import bars_service

    jd = jd_map.get(r.jd_id)
    bars = bars_service.load_persisted(r) or {}
    return {
        "id": r.id,
        "name": r.name or r.file_name,
        "score": r.match_score,
        "grade": r.grade,
        "stage": r.stage or "待评估",
        "position": jd.title if jd else "未指定岗位",
        "education": r.education,
        "experience_years": r.experience_years,
        "expected_location": r.expected_location,
        "skills": to_json_array(r.skills)[:6],
        "summary": r.summary,
        "bars_confidence": getattr(r, "bars_confidence", None) or bars.get("confidence"),
        "bars_levels": bars.get("level_summary"),
        "bars_needs_review": bool(getattr(r, "bars_review", 0) or bars.get("needs_review")),
        "bars_veto": bool(getattr(r, "bars_veto", 0) or (bars.get("hard_gate") or {}).get("veto")),
    }


@router.get("/candidates/board")
def board(db: Session = Depends(get_db)):
    """候选人看板：按阶段分列"""
    jd_map = _jd_map(db)
    resumes = db.query(Resume).all()

    groups = {key: [] for key, _ in BOARD_COLUMNS}
    rejected = 0
    talent = 0
    for r in resumes:
        stage = r.stage or "待评估"
        if stage == "已淘汰":
            rejected += 1
            continue
        if stage == "人才库":
            talent += 1
            continue
        col = STAGE_ALIAS.get(stage, stage)
        if col not in groups:
            col = "待评估"
        groups[col].append(_card(r, jd_map))
    db.commit()

    columns = []
    for key, label in BOARD_COLUMNS:
        cards = sorted(groups[key], key=lambda c: -(c["score"] or 0))
        columns.append({"key": key, "label": label, "cards": cards, "count": len(cards)})

    # 在流程 = 待评估以外的推进中阶段（不含已入职）
    in_progress = sum(c["count"] for c in columns if c["key"] not in ("待评估", "已入职"))
    return ok({
        "columns": columns,
        "summary": {
            "in_progress": in_progress,
            "rejected": rejected,
            "talent_pool": talent,
            "total": len(resumes),
        },
    })


class StageIn(BaseModel):
    stage: str
    note: Optional[str] = None


@router.patch("/candidates/{resume_id}/stage")
def update_stage(resume_id: int, payload: StageIn, db: Session = Depends(get_db)):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="候选人不存在")
    old = r.stage or "待评估"
    r.stage = payload.stage
    if payload.note:
        r.review_note = payload.note
    db.commit()
    _log(db, "human", "阶段流转",
         f"{r.name or r.file_name}：{old} → {payload.stage}"
         + (f"（{payload.note}）" if payload.note else ""),
         r.id, "招聘负责人")
    return ok({"id": r.id, "stage": r.stage}, "已更新阶段")


def _bars_of(r, db, fresh: bool = False):
    """取该候选人的 BARS 判档结论（优先读落库结果，缺失或要求刷新时实时计算）"""
    from app.services import bars_service
    from app.api.bars import bars_settings, semantic_of

    jd = None
    jd_id = r.score_jd_id or r.jd_id
    if jd_id:
        jd = db.query(JD).filter(JD.id == jd_id).first()
    if not jd:
        return None, None
    if not fresh:
        cached = bars_service.load_persisted(r)
        if cached:
            return cached, jd
    cfg = bars_settings()
    sims = semantic_of(jd.text, [r])
    # 即时算用规则引擎（毫秒级）；需要模型复核时走 POST /bars/{id}/evaluate
    result = bars_service.compute(jd, r, semantic=(sims or [0.5])[0],
                                  engine="rule", confidence_min=cfg["confidence_min"])
    return result, jd


@router.get("/candidates/{resume_id}/review")
def candidate_review(resume_id: int, fresh: bool = False, db: Session = Depends(get_db)):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="候选人不存在")
    bars, jd = _bars_of(r, db, fresh=fresh)
    from app.services import bars_service

    # 旧数据兜底：V2.11 之前落库的判档结果没有 deductions，按同样口径现算一份（纯规则、毫秒级）
    if bars and "deductions" not in bars:
        bars = {
            **bars,
            "deductions": bars_service._build_deductions(
                r, jd, bars.get("dimensions") or {}, bars.get("hard_gate") or {},
                bars.get("missing_dims") or [], bars.get("flags") or [],
                bars.get("score") or 0,
            ),
        }

    dims = []
    if bars:
        for k, v in bars["dimensions"].items():
            dims.append({
                **v,
                "key": k,
                "label": v.get("label") or bars_service.DIMENSION_LABELS[k],
                "levels": bars_service.ANCHORS[k]["levels"],
                "question": bars_service.ANCHORS[k]["question"],
            })
        # 低档在前，便于先看短板
        order = {"L0": 0, "L1": 1, "NA": 2, "L2": 3, "L3": 4}
        dims.sort(key=lambda d: order.get(d["level"], 5))

    return ok({
        "id": r.id,
        "name": r.name or r.file_name,
        # 以 BARS 结论为准，避免"卡片 40 分 / 判档 67 分"两套数字并存
        "grade": (bars or {}).get("grade") or r.grade,
        "score": (bars or {}).get("score") if bars else r.match_score,
        "stage": r.stage or "待评估",
        "position": jd.title if jd else "未指定岗位",
        "jd_id": jd.id if jd else None,
        "dimensions": dims,
        "bars": bars,
        "raw_text": r.raw_text,
        "review_note": r.review_note,
        "manual_deductions": _manual_deductions(r),
        "education": r.education,
        "experience_years": r.experience_years,
        "major": r.major,
        "industry": r.industry,
        "expected_salary": r.expected_salary,
        "expected_location": r.expected_location,
        "skills": to_json_array(r.skills),
        "summary": r.summary,
        "age": r.age,
        "gender": r.gender,
    })


class ReviewIn(BaseModel):
    conclusion: str          # 通过 / 不通过
    note: Optional[str] = None


@router.post("/candidates/{resume_id}/review")
def submit_review(resume_id: int, payload: ReviewIn, db: Session = Depends(get_db)):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="候选人不存在")
    r.review_note = payload.conclusion
    if payload.conclusion == "通过":
        if (r.stage or "待评估") in ("待评估", "初试"):
            r.stage = "复试"
    else:
        r.stage = "已淘汰"
    db.commit()
    _log(db, "human", "人工评审",
         f"{r.name or r.file_name}：{payload.conclusion}"
         + (f"，{payload.note}" if payload.note else ""),
         r.id, "招聘负责人")
    return ok({"id": r.id, "stage": r.stage, "conclusion": payload.conclusion}, "评审已保存")


def _manual_deductions(r) -> list:
    """人工补充的扣分项（只作评审记录，不改动自动判档分数）"""
    raw = getattr(r, "manual_deductions", None)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return data if isinstance(data, list) else []


class DeductionIn(BaseModel):
    title: str                  # 扣分项名称
    reason: Optional[str] = None  # 依据/事实
    points: Optional[float] = None  # 人工估的失分（仅参考，不进总分）


@router.post("/candidates/{resume_id}/deductions")
def add_deduction(resume_id: int, payload: DeductionIn, db: Session = Depends(get_db)):
    """加一条人工扣分项：系统判档看不出来的风险，由招聘负责人自己记"""
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="候选人不存在")
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="扣分项名称不能为空")
    rows = _manual_deductions(r)
    rows.append({
        "title": title,
        "reason": (payload.reason or "").strip(),
        "points": round(float(payload.points), 1) if payload.points is not None else None,
        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })
    r.manual_deductions = json.dumps(rows, ensure_ascii=False)
    db.commit()
    _log(db, "human", "人工扣分项", f"{r.name or r.file_name}：{title}", r.id, "招聘负责人")
    return ok({"manual_deductions": rows}, "已记录扣分项")


@router.delete("/candidates/{resume_id}/deductions")
def remove_deduction(resume_id: int, index: int, db: Session = Depends(get_db)):
    r = db.query(Resume).filter(Resume.id == resume_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="候选人不存在")
    rows = _manual_deductions(r)
    if index < 0 or index >= len(rows):
        raise HTTPException(status_code=400, detail="扣分项序号超出范围")
    rows.pop(index)
    r.manual_deductions = json.dumps(rows, ensure_ascii=False) if rows else None
    db.commit()
    return ok({"manual_deductions": rows}, "已删除")


@router.get("/talent-pool")
def talent_pool(keyword: str = "", skill: str = "", db: Session = Depends(get_db)):
    """人才库：已淘汰与主动入库的候选人 + 技能标签云"""
    q = db.query(Resume).filter(Resume.stage.in_(["已淘汰", "人才库"]))
    if keyword:
        like = f"%{keyword}%"
        q = q.filter(or_(Resume.name.like(like), Resume.skills.like(like),
                         Resume.major.like(like), Resume.industry.like(like)))
    if skill:
        q = q.filter(Resume.skills.like(f"%{skill}%"))
    rows = q.order_by(Resume.id.desc()).all()

    jd_map = _jd_map(db)
    cards = [_card(r, jd_map) for r in rows]

    # 技能标签云：全库技能频次 Top 24
    freq = {}
    for r in db.query(Resume).all():
        for s in to_json_array(r.skills):
            s = str(s).strip()
            if s:
                freq[s] = freq.get(s, 0) + 1
    tags = sorted(freq.items(), key=lambda x: -x[1])[:24]

    return ok({
        "cards": cards,
        "total": len(cards),
        "skill_tags": [{"name": k, "count": v} for k, v in tags],
    })


@router.get("/distribute")
def distribute(db: Session = Depends(get_db)):
    """简历管理页右侧分流结果"""
    resumes = db.query(Resume).all()
    sa, b, c = 0, 0, 0
    for r in resumes:
        g = r.grade or "B"
        if g in ("S", "A"):
            sa += 1
        elif g == "B":
            b += 1
        else:
            c += 1
    unassigned = sum(1 for r in resumes if not r.jd_id)
    return ok({
        "s_a": sa,
        "b": b,
        "c": c,
        "total": len(resumes),
        "unassigned": unassigned,
    })


@router.get("/interviews")
def list_interviews(db: Session = Depends(get_db)):
    rows = db.query(Interview).order_by(Interview.scheduled_at.desc(), Interview.id.desc()).all()
    jd_map = _jd_map(db)
    out = []
    for i in rows:
        r = db.query(Resume).filter(Resume.id == i.resume_id).first()
        jd = jd_map.get(i.jd_id)
        out.append({
            "id": i.id,
            "resume_id": i.resume_id,
            "name": (r.name if r else None) or "—",
            "position": jd.title if jd else "—",
            "round": i.round,
            "scheduled_at": str(i.scheduled_at) if i.scheduled_at else None,
            "interviewer": i.interviewer,
            "status": i.status,
            "result": i.result,
            "note": i.note,
        })
    return ok(out)


class InterviewIn(BaseModel):
    resume_id: int
    jd_id: Optional[int] = None
    round: str = "初试"
    scheduled_at: Optional[str] = None
    interviewer: Optional[str] = None
    status: str = "已安排"


@router.post("/interviews")
def create_interview(payload: InterviewIn, db: Session = Depends(get_db)):
    from datetime import datetime
    dt = None
    if payload.scheduled_at:
        try:
            dt = datetime.fromisoformat(payload.scheduled_at.replace("Z", "+00:00").replace("+00:00", ""))
        except (ValueError, AttributeError):
            dt = None
    iv = Interview(
        resume_id=payload.resume_id,
        jd_id=payload.jd_id,
        round=payload.round,
        scheduled_at=dt,
        interviewer=payload.interviewer,
        status=payload.status,
        result=None,
    )
    db.add(iv)
    db.commit()
    db.refresh(iv)
    _log(db, "human", "安排面试", f"候选人 #{payload.resume_id} · {payload.round}", payload.resume_id, "招聘负责人")
    return ok({"id": iv.id}, "面试已安排")
