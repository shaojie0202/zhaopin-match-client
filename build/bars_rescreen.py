"""按 BARS 评分卡重跑全部简历的分级（生产库）

用法（在 backend 同级执行，注意指向生产数据目录）：
    LOCALAI_APP_DIR=%LOCALAPPDATA%\\LocalAIRecruit python build/bars_rescreen.py [engine]

流程：岗位维度 → 语义相似度 → 规则判档 → 前 N 名模型复核 → 档位分加权 → 分级入库
只更新判档结论、等级与库归属，不删除任何简历。
"""
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "backend"))

from app.core.config import LIBRARY_DISCARDED  # noqa: E402
from app.core.database import init_db, SessionLocal  # noqa: E402
from app.models.jd import JD  # noqa: E402
from app.models.match import MatchResult  # noqa: E402
from app.models.resume import Resume  # noqa: E402
from app.services import bars_service  # noqa: E402
from app.api.bars import semantic_of, bars_settings  # noqa: E402
from app.api.staging import library_of  # noqa: E402


def main():
    engine = sys.argv[1] if len(sys.argv) > 1 else None
    init_db()
    cfg = bars_settings()
    engine = engine or cfg["engine"]
    db = SessionLocal()
    now = datetime.now()
    print(f"引擎={engine} 复核阈值={cfg['confidence_min']} 复核份数={cfg['llm_top_n']}", flush=True)
    print(f"DB={os.environ.get('LOCALAI_APP_DIR')}", flush=True)

    total_changed = 0
    for jd in db.query(JD).order_by(JD.id).all():
        resumes = (
            db.query(Resume)
            .filter(Resume.jd_id == jd.id, Resume.library != LIBRARY_DISCARDED)
            .all()
        )
        if not resumes:
            continue
        print(f"\n== 「{jd.title}」{len(resumes)} 份 ==", flush=True)
        sims = semantic_of(jd.text, resumes)
        prelim = []
        for r, sem in zip(resumes, sims):
            base = bars_service.compute(jd, r, semantic=sem, engine="rule",
                                        confidence_min=cfg["confidence_min"])
            prelim.append((r, sem, base))
        prelim.sort(key=lambda x: -x[2]["score"])

        for idx, (r, sem, base) in enumerate(prelim):
            quota = len(prelim) if engine == "llm" else (cfg["llm_top_n"] if engine == "hybrid" else 0)
            if idx < quota:
                print(f"  [模型复核 {idx + 1}/{quota}] {r.name or r.file_name}", flush=True)
                res = bars_service.compute(jd, r, semantic=sem, engine=engine,
                                           confidence_min=cfg["confidence_min"])
            else:
                res = base
            old = (r.library, r.grade, r.match_score)
            bars_service.persist(r, res)
            r.grade = res["grade"]
            r.match_score = int(round(res["score"]))
            r.score_jd_id = jd.id
            r.library = library_of(res["grade"])
            r.screened_at = now
            r.graded_at = now
            r.stage = "待评估" if r.library == "候选人库" else r.library
            db.add(MatchResult(
                task_id="bars-rescreen-20261206", match_type="bars_rescreen",
                target_resume_id=r.id, score=float(res["score"]),
                reason=(res.get("llm_note") or "；".join(res["flags"]) or
                        f"BARS {res['level_summary']} / 置信度 {res['confidence']}"),
                rank=idx + 1,
                bars_detail=json.dumps(res, ensure_ascii=False),
                bars_confidence=res["confidence"],
            ))
            total_changed += 1
            flag = "需复核" if res["needs_review"] else ""
            veto = "否决" if res["hard_gate"]["veto"] else ""
            print(f"  {r.name or r.file_name:8s} {res['score']:5.1f} {res['grade']} "
                  f"{res['level_summary']:22s} conf={res['confidence']:3d} "
                  f"{old[0]}→{r.library} {flag}{veto}", flush=True)
        db.commit()

    print(f"\n完成：{total_changed} 份简历按 BARS 重新分级", flush=True)
    counts = {}
    for r in db.query(Resume).all():
        counts[r.library] = counts.get(r.library, 0) + 1
    print("库分布:", json.dumps(counts, ensure_ascii=False), flush=True)
    db.close()


if __name__ == "__main__":
    main()
