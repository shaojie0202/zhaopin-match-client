"""BARS 判档 API（V2.6）

- GET  /bars/card                 评分卡定义（五维 × L0–L3 行为锚点）
- GET  /bars/{resume_id}          读取某份简历的 BARS 结论（无则实时计算，不落库）
- POST /bars/{resume_id}/evaluate 单份重算并落库（engine 可覆盖全局设置）
- POST /bars/jd/{jd_id}/evaluate-all  按岗位批量重算（后台任务，只改判档结论，不动库归属）
"""
import threading
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import (
    BARS_ENGINES, BARS_ENGINE_DEFAULT, BARS_CONFIDENCE_MIN, BARS_LLM_REVIEW_TOP_N,
)
from app.core.database import get_db, SessionLocal
from app.core.exceptions import NotFoundError
from app.models.activity import Activity
from app.models.jd import JD
from app.models.resume import Resume
from app.schemas.common import ok
from app.services import bars_service, interview_service, settings_service
from app.services.embedding_service import embedding_service
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1", tags=["BARS"])


def bars_settings() -> dict:
    """从设置读 BARS 参数（热生效，无需重启）

    实现已下沉到 bars_service.current_settings()，
    「暂存库筛选」「职位匹配」「评审页重判」读的是同一份配置。
    """
    return bars_service.current_settings()


def semantic_of(jd_text: str, resumes) -> list:
    """批量算语义相似度（JD 与简历必须联合向量化）"""
    if not resumes:
        return []
    from app.services.match_service import _resume_text
    try:
        jd_vec, res_vecs = embedding_service.embed_pair(
            jd_text or "", [_resume_text(r) for r in resumes]
        )
        sims = embedding_service.cosine_similarity_matrix(jd_vec, res_vecs).flatten()
        return [float(x) for x in sims]
    except Exception:
        return [0.5] * len(resumes)


def evaluate_one(db: Session, resume: Resume, jd: JD, engine: Optional[str] = None,
                 semantic: Optional[float] = None, write: bool = True) -> dict:
    """单份简历 BARS 评价；write=True 时把结果写回简历并留痕"""
    cfg = bars_settings()
    engine = engine if engine in BARS_ENGINES else cfg["engine"]
    if semantic is None:
        semantic = (semantic_of(jd.text, [resume]) or [0.5])[0]
    result = bars_service.compute(jd, resume, semantic=semantic, engine=engine,
                                  confidence_min=cfg["confidence_min"])
    if write:
        bars_service.persist(resume, result)
        resume.match_score = int(round(result["score"]))
        resume.grade = result["grade"]
        resume.score_jd_id = jd.id
        db.add(Activity(
            actor_type="ai", action="BARS 判档",
            detail=(f"{resume.name or resume.file_name} · 「{jd.title}」："
                    f"{result['score']} 分 / {result['grade']} 级 / "
                    f"档位 {result['level_summary']} / 置信度 {result['confidence']}"
                    + ("／需人工复核" if result["needs_review"] else "")),
            resume_id=resume.id,
        ))
        db.commit()
    return result


@router.get("/bars/card")
def get_card():
    """BARS 评分卡：五维度行为锚点 + 档位分 + 分级阈值 + 置信度口径"""
    return ok(bars_service.anchor_card())


@router.get("/bars/settings")
def get_bars_settings():
    cfg = bars_settings()
    cfg["engines"] = [
        {"value": "rule", "label": "规则判档", "hint": "仅按结构化事实判档，快、可离线、确定性最高"},
        {"value": "hybrid", "label": "规则 + 模型复核", "hint": "规则先判，得分靠前的候选人再由模型按评分卡复核并引用原文"},
        {"value": "llm", "label": "全部模型判档", "hint": "每份简历都走模型，最贴合原文语义，耗时较长"},
    ]
    return ok(cfg)


@router.get("/bars/{resume_id}")
def get_bars(resume_id: int, fresh: bool = Query(False), engine: Optional[str] = None,
             db: Session = Depends(get_db)):
    """读取 BARS 结论；fresh=true 时重新计算（不覆盖落库结果）"""
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise NotFoundError("简历不存在")
    jd_id = resume.score_jd_id or resume.jd_id
    jd = db.query(JD).filter(JD.id == jd_id).first() if jd_id else None
    if not jd:
        return ok({"resume_id": resume.id, "evaluated": False,
                   "message": "该简历未关联岗位，无法判档"})

    if not fresh:
        cached = bars_service.load_persisted(resume)
        if cached:
            cached.update({"resume_id": resume.id, "evaluated": True, "cached": True,
                           "jd_id": jd.id, "jd_title": jd.title})
            return ok(cached)

    # 无落库结果时按规则引擎即时算出（毫秒级）；模型复核请走 POST /evaluate
    result = evaluate_one(db, resume, jd, engine=engine or "rule", write=fresh)
    result.update({"resume_id": resume.id, "evaluated": True, "cached": False,
                   "jd_id": jd.id, "jd_title": jd.title})
    return ok(result)


@router.get("/bars/{resume_id}/guide")
def get_guide(resume_id: int, fresh: bool = Query(False), db: Session = Depends(get_db)):
    """复试提纲：关键面试点 + 疑点 / 候选问题 / 需要验证的项（只读，不触发模型、不写库）"""
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise NotFoundError("简历不存在")
    jd_id = resume.score_jd_id or resume.jd_id
    jd = db.query(JD).filter(JD.id == jd_id).first() if jd_id else None
    if not jd:
        return ok({
            "resume_id": resume.id, "name": resume.name or resume.file_name,
            "evaluated": False, "tone": "normal",
            "readiness": "该简历未关联岗位，无法生成复试提纲",
            "headline": "", "keypoints": [], "doubts": [], "questions": [],
            "verifications": [],
            "counts": {"keypoints": 0, "gaps": 0, "doubts": 0, "high": 0,
                       "questions": 0, "verifications": 0, "blocking": 0},
        })

    cached = None if fresh else bars_service.load_persisted(resume)
    bars = cached
    if not bars:
        cfg = bars_settings()
        sem = (semantic_of(jd.text, [resume]) or [0.5])[0]
        bars = bars_service.compute(jd, resume, semantic=sem, engine="rule",
                                    confidence_min=cfg["confidence_min"])
    guide = interview_service.build_guide(resume, jd, bars)
    guide.update({
        "resume_id": resume.id,
        "name": resume.name or resume.file_name,
        "jd_id": jd.id,
        "jd_title": jd.title,
        "evaluated": True,
        "cached": cached is not None,
    })
    return ok(guide)


@router.post("/bars/{resume_id}/evaluate")
def re_evaluate(resume_id: int, engine: Optional[str] = None, db: Session = Depends(get_db)):
    """单份重算并落库（评审页「重新判档」按钮）"""
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise NotFoundError("简历不存在")
    jd_id = resume.score_jd_id or resume.jd_id
    jd = db.query(JD).filter(JD.id == jd_id).first() if jd_id else None
    if not jd:
        raise NotFoundError("该简历未关联岗位，无法判档")
    result = evaluate_one(db, resume, jd, engine=engine, write=True)
    result.update({"resume_id": resume.id, "jd_id": jd.id, "jd_title": jd.title})
    return ok(result, f"已按 BARS 重新判档：{result['score']} 分 / {result['grade']} 级")


def _run_batch(jd_id: int, task_id: str, engine: str):
    """后台批量重算：只更新判档结论与等级，不改变简历所在库（人工可再决定是否调库）"""
    db = SessionLocal()
    try:
        jd = db.query(JD).filter(JD.id == jd_id).first()
        if not jd:
            task_service.fail(task_id, "岗位不存在")
            return
        resumes = db.query(Resume).filter(Resume.jd_id == jd_id).all()
        if not resumes:
            task_service.complete(task_id, {"jd_id": jd_id, "jd_title": jd.title, "total": 0})
            return

        cfg = bars_settings()
        task_service.update(task_id, 20, f"正在对 {len(resumes)} 份简历计算语义与档位...")
        sims = semantic_of(jd.text, resumes)

        # 规则先判，得到排序，供 hybrid 挑前 N 名做模型复核
        prelim = []
        for r, sem in zip(resumes, sims):
            base = bars_service.compute(jd, r, semantic=sem, engine="rule",
                                        confidence_min=cfg["confidence_min"])
            prelim.append((r, sem, base))
        prelim.sort(key=lambda x: -x[2]["score"])

        results = []
        for idx, (r, sem, base) in enumerate(prelim):
            use_llm = engine in ("llm", "hybrid") and (engine == "llm" or idx < cfg["llm_top_n"])
            if use_llm:
                task_service.update(task_id, 20 + int(70 * idx / max(1, len(prelim))),
                                    f"模型复核 {idx + 1}/{min(len(prelim), cfg['llm_top_n'])}：{r.name or r.file_name}")
                res = bars_service.compute(jd, r, semantic=sem, engine=engine,
                                           confidence_min=cfg["confidence_min"])
            else:
                res = base
            bars_service.persist(r, res)
            r.match_score = int(round(res["score"]))
            r.grade = res["grade"]
            r.score_jd_id = jd.id
            results.append({
                "resume_id": r.id, "name": r.name or r.file_name,
                "score": res["score"], "grade": res["grade"],
                "confidence": res["confidence"], "levels": res["level_summary"],
                "engine": res["engine"], "needs_review": res["needs_review"],
                "veto": res["hard_gate"]["veto"],
            })

        counts = {"S": 0, "A": 0, "B": 0, "C": 0}
        for item in results:
            counts[item["grade"]] += 1
        db.add(Activity(
            actor_type="ai", action="BARS 批量判档",
            detail=(f"「{jd.title}」{len(resumes)} 份简历按 BARS 重新判档（{engine}）："
                    f"S {counts['S']} / A {counts['A']} / B {counts['B']} / C {counts['C']}；"
                    f"需人工复核 {sum(1 for x in results if x['needs_review'])} 份"),
        ))
        db.commit()
        task_service.complete(task_id, {
            "jd_id": jd_id, "jd_title": jd.title, "counts": counts,
            "total": len(resumes), "results": sorted(results, key=lambda x: -x["score"]),
            "message": "BARS 判档完成（未改动库归属）",
        })
    except Exception as e:
        task_service.fail(task_id, str(e))
    finally:
        db.close()


@router.post("/bars/jd/{jd_id}/evaluate-all")
def batch_evaluate(jd_id: int, engine: Optional[str] = None, db: Session = Depends(get_db)):
    """按岗位批量重算 BARS（后台任务）"""
    jd = db.query(JD).filter(JD.id == jd_id).first()
    if not jd:
        raise NotFoundError("岗位不存在")
    cfg = bars_settings()
    engine = engine if engine in BARS_ENGINES else cfg["engine"]
    task_id = task_service.create("bars_batch", {"jd_id": jd_id, "jd_title": jd.title,
                                                "engine": engine})
    threading.Thread(target=_run_batch, args=(jd_id, task_id, engine), daemon=True).start()
    return ok({"task_id": task_id, "jd_id": jd_id, "jd_title": jd.title, "engine": engine},
              "BARS 批量判档任务已创建")
