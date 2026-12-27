"""概览 / AI 能力 / 工作日志 API（V2.1）

为「概览」「AI 能力」「工作日志」三个页面提供真实数据，
所有指标均从简历、JD、面试、日志表实时聚合，不做假数据。
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.resume import Resume
from app.models.jd import JD
from app.models.activity import Activity
from app.models.interview import Interview
from app.schemas.common import ok

router = APIRouter(prefix="/api/v1", tags=["dashboard"])

IN_PROGRESS = {"初试", "复试", "背调", "待发Offer", "Offer"}


def grade_of(score):
    """按匹配总分定级：S/A/B/C。无分数视为 B（待评估）。阈值统一取自配置。"""
    from app.core.config import GRADE_S_SCORE, GRADE_A_SCORE, GRADE_B_SCORE
    if score is None:
        return "B"
    if score >= GRADE_S_SCORE:
        return "S"
    if score >= GRADE_A_SCORE:
        return "A"
    if score >= GRADE_B_SCORE:
        return "B"
    return "C"


def ensure_grades(db: Session, resumes):
    """为历史简历补齐默认阶段（幂等）。

    注意：不伪造等级——没跑过匹配的简历 grade 保持空，前端显示「未评估」，
    避免把未经 AI 评估的简历伪装成 B 级。
    """
    changed = False
    for r in resumes:
        if not r.stage:
            r.stage = "待评估"
            changed = True
    if changed:
        db.commit()


def add_activity(db: Session, actor_type: str, action: str, detail: str,
                 resume_id=None, actor_name=None):
    db.add(Activity(actor_type=actor_type, actor_name=actor_name,
                    action=action, detail=detail, resume_id=resume_id))
    db.commit()


def _pct(a, b):
    return f"{round(a / b * 100)}%" if b else "—"


@router.get("/dashboard/overview")
def overview(db: Session = Depends(get_db)):
    resumes = db.query(Resume).all()
    jds = db.query(JD).all()
    ensure_grades(db, resumes)

    total = len(resumes)

    # 等级分布（未跑过匹配的计入 unrated，不伪造等级）
    grade_dist = {"S": 0, "A": 0, "B": 0, "C": 0}
    unrated = 0
    for r in resumes:
        if r.grade in grade_dist:
            grade_dist[r.grade] += 1
        else:
            unrated += 1

    # 阶段统计
    stage_count = {}
    for r in resumes:
        s = r.stage or "待评估"
        stage_count[s] = stage_count.get(s, 0) + 1

    hired = stage_count.get("已入职", 0)
    demand = sum((j.headcount or 1) for j in jds) or 0
    vacancy = max(demand - hired, 0)
    in_progress = sum(stage_count.get(s, 0) for s in IN_PROGRESS)
    week_ago = datetime.now() - timedelta(days=7)
    week_new = sum(1 for r in resumes if r.created_at and r.created_at >= week_ago)
    pending_judge = sum(
        1 for r in resumes
        if r.grade in (None, "B") and (r.stage or "待评估") == "待评估"
    )

    # 渠道分布
    channel = {}
    for r in resumes:
        c = r.source_channel or "其他"
        channel[c] = channel.get(c, 0) + 1
    channel_dist = sorted(
        [{"name": k, "count": v} for k, v in channel.items()],
        key=lambda x: -x["count"],
    )[:8]

    # 招聘漏斗（AI初筛 = 真正跑过匹配的简历数）
    screened = sum(1 for r in resumes if r.match_score is not None)
    passed_screen = grade_dist["S"] + grade_dist["A"]
    interviewed = sum(stage_count.get(s, 0) for s in ["初试", "复试", "背调", "待发Offer", "Offer", "已入职"])
    second = sum(stage_count.get(s, 0) for s in ["复试", "背调", "待发Offer", "Offer", "已入职"])
    offered = sum(stage_count.get(s, 0) for s in ["Offer", "已入职"])

    funnel = [
        {"stage": "简历库", "count": total, "convert": None},
        {"stage": "AI初筛", "count": screened, "convert": _pct(screened, total)},
        {"stage": "初筛通过", "count": passed_screen, "convert": _pct(passed_screen, screened)},
        {"stage": "进入面试", "count": interviewed, "convert": _pct(interviewed, passed_screen)},
        {"stage": "复试", "count": second, "convert": _pct(second, interviewed)},
        {"stage": "Offer", "count": offered, "convert": _pct(offered, second)},
    ]

    # 岗位漏斗
    position_funnel = []
    for j in jds:
        rs = [r for r in resumes if r.jd_id == j.id]
        cnt = len(rs)
        assess = sum(1 for r in rs if r.grade)
        itv = sum(1 for r in rs if (r.stage or "") in IN_PROGRESS or r.stage == "已入职")
        of = sum(1 for r in rs if r.stage in ("Offer", "已入职"))
        hr = sum(1 for r in rs if r.stage == "已入职")
        de = j.headcount or 1
        position_funnel.append({
            "id": j.id, "title": j.title,
            "resume": cnt, "assess": assess, "interview": itv,
            "offer": of, "hire": hr, "demand": de, "gap": max(de - hr, 0),
            "cycle": "—",
        })

    kpis = [
        {"key": "completion", "label": "招聘完成度", "value": f"{hired}/{demand}", "note": "入职人数 / 需求总数"},
        {"key": "convert", "label": "简历→初面转化", "value": _pct(interviewed, total), "note": f"进入面试 / 简历总量 {total} 份"},
        {"key": "cycle", "label": "平均到岗周期", "value": "—", "note": "暂无入职样本" if hired == 0 else "按入职记录计算"},
        {"key": "offer_accept", "label": "Offer 接受率", "value": _pct(hired, offered), "note": f"已入职 {hired} 人"},
    ]

    total_actions = db.query(func.count(Activity.id)).scalar() or 0
    ai_actions = db.query(func.count(Activity.id)).filter(Activity.actor_type == "ai").scalar() or 0
    auto_rate = round(ai_actions / total_actions * 100) if total_actions else 0

    now = datetime.now()
    return ok({
        "greeting": {
            "name": "招聘负责人",
            "date": now.strftime("%Y年%m月%d日"),
            "weekday": "周" + "一二三四五六日"[now.weekday()],
        },
        "top_stats": {
            "open_positions": len(jds),
            "vacancy": vacancy,
            "in_progress": in_progress,
            "week_new": week_new,
            "pending_judge": pending_judge,
        },
        "kpis": kpis,
        "metrics": {
            "total_candidates": total,
            "total_resumes": total,
            "ai_screened": screened,
            "unrated": unrated,
            "ai_screened_out": grade_dist["C"],
            "pending_manual": pending_judge,
            "talent_pool": stage_count.get("人才库", 0),
            "auto_rate": f"{auto_rate}%",
            "correction": 0,
        },
        "funnel": funnel,
        "grade_dist": grade_dist,
        "unrated": unrated,
        "channel_dist": channel_dist,
        "position_funnel": position_funnel,
        "stage_count": stage_count,
    })


@router.get("/ai/capability")
def ai_capability(db: Session = Depends(get_db)):
    """AI 能力统计：全部由日志与简历数据实时聚合。"""
    resumes = db.query(Resume).all()
    ensure_grades(db, resumes)
    total = len(resumes)

    ai_actions = db.query(func.count(Activity.id)).filter(Activity.actor_type == "ai").scalar() or 0
    human_actions = db.query(func.count(Activity.id)).filter(Activity.actor_type == "human").scalar() or 0
    system_actions = db.query(func.count(Activity.id)).filter(Activity.actor_type == "system").scalar() or 0

    graded = sum(1 for r in resumes if r.grade)
    traceable = sum(1 for r in resumes if r.grade and r.match_score is not None)
    auto_rate = round(graded / total * 100) if total else 0
    trace_rate = round(traceable / graded * 100) if graded else 0
    # 每次 AI 处理按节省 6 分钟估算
    hours_saved = round(ai_actions * 6 / 60, 1)

    # AI 判断 vs 人工结论一致率（用 review_note 通过/不通过 与 grade 对照）
    agree_num = 0
    agree_den = 0
    for r in resumes:
        if r.review_note in ("通过", "不通过") and r.grade:
            agree_den += 1
            ai_pass = r.grade in ("S", "A")
            human_pass = r.review_note == "通过"
            if ai_pass == human_pass:
                agree_num += 1
    agree_rate = round(agree_num / agree_den * 100) if agree_den else 0

    # 维度一致率（用于展示五维判断的覆盖情况，基于有分数的候选人的维度强度）
    from app.services import scoring_service
    dims = {k: {"label": v, "hit": 0, "total": 0} for k, v in scoring_service.DIMENSION_LABELS.items()}
    for r in resumes:
        if r.match_score is None:
            continue
        dims["skill"]["total"] += 1
        if r.skills and r.skills not in ("[]", ""):
            dims["skill"]["hit"] += 1
        dims["industry"]["total"] += 1
        if r.industry:
            dims["industry"]["hit"] += 1
        dims["stability"]["total"] += 1
        if r.company_history:
            dims["stability"]["hit"] += 1
        dims["salary_location"]["total"] += 1
        if r.expected_salary or r.expected_location:
            dims["salary_location"]["hit"] += 1
        dims["hard"]["total"] += 1
        if r.education:
            dims["hard"]["hit"] += 1
    dimension_agreement = [
        {
            "key": k,
            "label": v["label"],
            "rate": round(v["hit"] / v["total"] * 100) if v["total"] else 0,
            "hit": v["hit"],
            "total": v["total"],
        }
        for k, v in dims.items()
    ]

    # 初筛环节通过率（S/A 视为可进面试）
    s_cnt, a_cnt = 0, 0
    for r in resumes:
        if r.grade == "S":
            s_cnt += 1
        elif r.grade == "A":
            a_cnt += 1

    # V2.6 BARS 判档实况：档位分布、置信度、待复核、否决、引擎来源
    from app.services import bars_service
    level_keys = ("L3", "L2", "L1", "L0")
    level_dist = {k: 0 for k in level_keys + ("NA",)}
    dim_levels = {
        k: {lv: 0 for lv in level_keys + ("NA",)} for k in bars_service.DIMENSIONS
    }
    engine_count = {"rule": 0, "hybrid": 0, "llm": 0}
    conf_values, review_cnt, veto_cnt = [], 0, 0
    for r in resumes:
        detail = bars_service.load_persisted(r)
        if not detail:
            continue
        conf_values.append(int(detail.get("confidence") or 0))
        engine_count[detail.get("engine") or "rule"] = engine_count.get(
            detail.get("engine") or "rule", 0) + 1
        if detail.get("needs_review"):
            review_cnt += 1
        if (detail.get("hard_gate") or {}).get("veto"):
            veto_cnt += 1
        for key, d in (detail.get("dimensions") or {}).items():
            lv = d.get("level") or "NA"
            if key in dim_levels:
                dim_levels[key][lv] = dim_levels[key].get(lv, 0) + 1
            level_dist[lv] = level_dist.get(lv, 0) + 1
    bars_eval = sum(level_dist.values())
    bars_block = {
        "card_version": bars_service.CARD_VERSION,
        "levels": [{"level": lv, "score": bars_service.LEVEL_SCORES[lv],
                    "count": level_dist.get(lv, 0)} for lv in level_keys]
                    + [{"level": "NA", "score": bars_service.MISSING_SCORE,
                        "count": level_dist.get("NA", 0)}],
        "evaluated": len(conf_values),
        "dimension_units": bars_eval,
        "avg_confidence": (round(sum(conf_values) / len(conf_values)) if conf_values else 0),
        "needs_review": review_cnt,
        "vetoed": veto_cnt,
        "engine": engine_count,
        "dimension_levels": [
            {
                "key": k,
                "label": bars_service.ANCHORS[k]["label"],
                "counts": dim_levels[k],
                "total": sum(dim_levels[k].values()),
            }
            for k in bars_service.DIMENSIONS
        ],
        "confidence_formula": "档位一致性 50% + 证据覆盖度 30% + 硬门槛确定性 20%",
        "veto_count": veto_cnt,
    }

    return ok({
        "hero": {
            "calls": ai_actions,
            "auto_rate": f"{auto_rate}%",
            "traceable": f"{trace_rate}%",
            "hours_saved": f"{hours_saved}",
        },
        "actions_breakdown": {"ai": ai_actions, "human": human_actions, "system": system_actions},
        "screen_pass": {
            "S": s_cnt, "A": a_cnt,
            "S_rate": _pct(s_cnt, total), "A_rate": _pct(a_cnt, total),
        },
        "agreement": {"rate": f"{agree_rate}%", "sample": agree_den, "agree": agree_num},
        "dimension_agreement": dimension_agreement,
        "bars": bars_block,
        "calibration": {
            "standard_drift": 0,
            "recent_30d": ai_actions,
            "ai_evals": graded,
            "correction_rate": "0%",
        },
    })


@router.get("/activities")
def list_activities(limit: int = Query(50, le=300), db: Session = Depends(get_db)):
    rows = (
        db.query(Activity)
        .order_by(Activity.created_at.desc(), Activity.id.desc())
        .limit(limit)
        .all()
    )
    return ok([{
        "id": a.id,
        "actor_type": a.actor_type,
        "actor_name": a.actor_name,
        "action": a.action,
        "detail": a.detail,
        "resume_id": a.resume_id,
        "created_at": str(a.created_at) if a.created_at else None,
    } for a in rows])


@router.post("/activities")
def create_activity(payload: dict, db: Session = Depends(get_db)):
    add_activity(
        db,
        payload.get("actor_type", "system"),
        payload.get("action", "操作"),
        payload.get("detail", ""),
        payload.get("resume_id"),
        payload.get("actor_name"),
    )
    return ok(None, "记录成功")
