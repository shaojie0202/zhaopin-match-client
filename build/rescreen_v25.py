"""V2.5 修复后正式库重解析 + 按岗位重筛（一次性维护脚本）

用法：python build/rescreen_v25.py
前置：Ollama 运行且已安装 qwen2.5:7b + bge-m3；正式库已备份。
"""
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(r"F:\WORKBUDDY\2026-12-03-19-56-41\local-ai-recruit-platform")
os.environ["LOCALAI_APP_DIR"] = r"C:\Users\shaoj\AppData\Local\LocalAIRecruit"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.core.database import SessionLocal
from app.core.config import LIBRARY_STAGING
from app.api.resumes import _do_reparse
from app.api.staging import grade_of, library_of
from app.services.task_service import task_service
from app.services import match_service
from app.models.resume import Resume
from app.models.jd import JD
from app.models.match import MatchResult
from app.models.activity import Activity

# 用户确认的归岗口径：运维 6 份（含郭菁芸/段一卓），财务 5 份
GROUPS = {
    1: [1, 2, 3, 4, 5, 6],      # ERP 运维工程师
    3: [13, 14, 15, 16, 17],    # 财务经理
}

if os.environ.get("SKIP_REPARSE") == "1":
    print("STEP 1/3 跳过（本次已成功重解析）", flush=True)
else:
    print("STEP 1/3 全字段重新解析", flush=True)
    tid = task_service.create("reparse", {})
    _do_reparse(tid)
    t = task_service.get(tid)
    print("REPARSE", t.get("status"), t.get("result"), t.get("error"), flush=True)
    if t.get("status") not in ("success", "completed"):
        raise SystemExit("重解析失败，终止重筛")

db = SessionLocal()
try:
    print("STEP 2/3 归岗到暂存库", flush=True)
    for jd_id, ids in GROUPS.items():
        jd = db.query(JD).filter(JD.id == jd_id).first()
        for rid in ids:
            r = db.query(Resume).filter(Resume.id == rid).first()
            if not r:
                continue
            r.jd_id = jd.id
            r.score_jd_id = jd.id
            r.library = LIBRARY_STAGING
            r.stage = "待评估"
            db.add(Activity(
                actor_type="human", action="人工归岗",
                detail=f"{r.name or r.file_name} → 「{jd.title}」暂存库，准备按该岗位重筛",
                resume_id=r.id, actor_name="招聘负责人",
            ))
    db.commit()

    print("STEP 3/3 按岗位五维重筛 + 分级入库", flush=True)
    final = []
    for jd_id, ids in GROUPS.items():
        jd = db.query(JD).filter(JD.id == jd_id).first()
        resumes = db.query(Resume).filter(Resume.id.in_(ids)).all()
        sid = task_service.create("screen_jd", {"jd_id": jd_id})
        results = match_service.match_jd(jd.text, resumes, generate_reason=True, jd=jd)
        counts = {"S": 0, "A": 0, "B": 0, "C": 0}
        now = datetime.now()
        for item in results:
            r = item["resume"]
            score = float(item.get("score") or 0)
            grade = grade_of(score)
            target = library_of(grade)
            r.grade = grade
            r.match_score = int(round(score))
            r.score_jd_id = jd.id
            r.jd_id = jd.id
            r.library = target
            r.screened_at = now
            r.graded_at = now
            r.stage = "待评估" if target == "候选人库" else target
            counts[grade] += 1
            db.add(MatchResult(
                task_id=sid, match_type="staging_screen",
                target_resume_id=r.id, score=score,
                reason=item.get("reason"), rank=item.get("rank"),
            ))
            dims = item.get("dimensions", {})
            final.append({
                "id": r.id, "name": r.name, "jd": jd.title,
                "score": round(score, 1), "grade": grade, "library": target,
                "semantic": item.get("semantic"),
                "skill_dim": dims.get("skill", {}).get("score"),
                "hard_dim": dims.get("hard", {}).get("score"),
            })
        db.add(Activity(
            actor_type="ai", action="暂存库AI筛选",
            detail=(f"「{jd.title}」{len(resumes)} 份重新打分："
                    f"S {counts['S']} / A {counts['A']} / B {counts['B']} / C {counts['C']}"),
        ))
        db.commit()
        task_service.complete(sid, {"jd_id": jd_id, "jd_title": jd.title,
                                    "counts": counts, "total": len(resumes)})
        print("JD", jd.title, counts, flush=True)

    print("RESULT_JSON=" + __import__("json").dumps(final, ensure_ascii=False), flush=True)
finally:
    db.close()
