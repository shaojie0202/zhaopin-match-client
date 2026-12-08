"""匹配服务 - JD↔简历 与 简历↔简历"""
import uuid
import numpy as np
from typing import List, Dict
from app.core.config import MATCH_TOP_N_REASON
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service
from app.utils.text import to_json_array


def _resume_text(resume) -> str:
    """拼接简历文本用于向量化"""
    parts = [resume.raw_text or ""]
    skills = to_json_array(resume.skills)
    if skills:
        parts.append("技能：" + "、".join(skills))
    if resume.summary:
        parts.append("简介：" + resume.summary)
    return "\n".join(parts)


def _keyword_hit_score(jd_text: str, resume_skills: List[str]) -> float:
    """关键信息命中率：JD 中提到的技能在简历中的覆盖率"""
    if not resume_skills:
        return 0.0
    jd_lower = jd_text.lower()
    hits = sum(1 for s in resume_skills if s.lower() in jd_lower)
    return hits / len(resume_skills)


def _bars_dims(res: Dict) -> Dict:
    """把 BARS 维度明细转成前端能直接展示的形状

    BARS 用 level/rationale/evidence，旧前端读的是 score/reason，
    这里两个都给上，前端不必等接口改造就能显示档位与依据。
    """
    dims = {}
    for key, d in (res.get("dimensions") or {}).items():
        item = dict(d)
        item["reason"] = d.get("rationale") or ""
        item["level"] = d.get("level")
        dims[key] = item
    return dims


def match_jd(jd_text: str, resumes: List, generate_reason: bool = True, jd=None,
             on_progress=None, on_bars_progress=None,
             bars_engine=None, confidence_min=None, llm_top_n=None) -> List[Dict]:
    """JD ↔ 简历库匹配

    V2.11.6：传入 jd 对象时统一走 BARS 行为锚定判档，
    与「暂存库 AI 筛选」「评审页重新判档」同一套口径，
    同一个 JD 不会再在两个页面上算出两个分数；
    不传 jd 时保留旧的「语义 70% + 技能 30%」算法（向后兼容）。

    on_progress(i, total)：生成 AI 理由阶段逐条回调，用于把"卡在 30%"的静默期变成可见进度。
    on_bars_progress(i, total, resume)：模型复核阶段回调。
    """
    if not resumes:
        return []

    # 关键：JD 与简历必须联合向量化，保证 TF-IDF 词表/维度一致
    jd_vec, resume_vecs = embedding_service.embed_pair(
        jd_text, [_resume_text(r) for r in resumes]
    )

    # 余弦相似度 0-1
    sims = embedding_service.cosine_similarity_matrix(jd_vec, resume_vecs).flatten()
    sems = [float(s) for s in sims]

    results = []
    if jd is not None:
        # ---- V2.11.6：BARS 档位卡 ----
        from app.services import bars_service

        cfg = bars_service.current_settings()
        engine = bars_engine if bars_engine in ("rule", "llm", "hybrid") else cfg["engine"]
        conf_min = confidence_min if confidence_min is not None else cfg["confidence_min"]
        top_n = llm_top_n if llm_top_n is not None else cfg["llm_top_n"]

        judged = bars_service.evaluate_batch(
            jd, resumes, sems=sems, engine=engine,
            confidence_min=conf_min, llm_top_n=top_n,
            on_progress=on_bars_progress,
        )
        for item in judged:
            resume = item["resume"]
            res = item["result"]
            results.append({
                "resume": resume,
                "score": res["score"],
                "grade": res["grade"],
                "semantic": round(item["semantic"], 3),
                "keyword": round(_keyword_hit_score(jd_text, to_json_array(resume.skills)), 3),
                "dimensions": _bars_dims(res),
                "weights": res["weights"],
                "bars": res,
            })
    else:
        for i, resume in enumerate(resumes):
            semantic = sems[i]
            skills = to_json_array(resume.skills)
            keyword = _keyword_hit_score(jd_text, skills)
            # 旧算法（兼容）
            score = (semantic * 0.7 + keyword * 0.3) * 100
            results.append({
                "resume": resume,
                "score": round(min(score, 100.0), 1),
                "semantic": round(semantic, 3),
                "keyword": round(keyword, 3),
            })

    # 排序
    results.sort(key=lambda x: x["score"], reverse=True)

    # Top-N 生成 AI 理由（控制 LLM 调用量）
    if generate_reason:
        top_n = min(MATCH_TOP_N_REASON, len(results))
        for idx, item in enumerate(results[:top_n], 1):
            # 本地 7B 模型每条理由要几十秒，不回报进度就会看起来像卡死
            if on_progress:
                try:
                    on_progress(idx, top_n)
                except Exception:
                    pass
            item["reason"] = llm_service.generate_match_reason(
                jd_text, item["resume"].raw_text or "", item["score"]
            )

    # 命中技能：BARS 走同义组判定，旧链路仍用字面包含
    for item in results:
        if item.get("matched_skills"):
            continue
        bars = item.get("bars") or {}
        skill_dim = (bars.get("dimensions") or {}).get("skill") or {}
        evidence = " ".join(skill_dim.get("evidence") or [])
        matched = [s for s in to_json_array(item["resume"].skills)
                   if s and s in evidence]
        if not matched:
            matched = [s for s in to_json_array(item["resume"].skills)
                       if s.lower() in jd_text.lower()]
        item["matched_skills"] = matched

    # 补 rank
    for rank, item in enumerate(results, 1):
        item["rank"] = rank
        item.setdefault("reason", "未进入前N，未生成AI理由")
        item.setdefault("matched_skills", [])

    return results


def find_similar(target_resume, resumes: List, top_n: int = 10) -> List[Dict]:
    """简历 ↔ 简历相似度：找相似简历"""
    others = [r for r in resumes if r.id != target_resume.id]
    if not others:
        return []

    all_texts = [_resume_text(target_resume)] + [_resume_text(r) for r in others]
    vecs = embedding_service.embed(all_texts)
    sims = embedding_service.cosine_similarity_matrix(vecs[0:1], vecs[1:]).flatten()

    results = []
    for i, resume in enumerate(others):
        results.append({
            "resume": resume,
            "similarity": round(float(sims[i]) * 100, 1),
        })
    results.sort(key=lambda x: x["similarity"], reverse=True)
    top = results[:top_n]
    for i, item in enumerate(top, start=1):
        item["rank"] = i
    return top


def new_task_id() -> str:
    return f"task-{uuid.uuid4().hex[:12]}"
