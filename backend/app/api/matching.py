"""匹配 API"""
import json
import threading
from datetime import datetime

from pydantic import BaseModel
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.core.database import SessionLocal, get_db
from app.core.exceptions import NotFoundError
from app.schemas.common import ok
from app.utils.text import to_json_array, mask_phone, mask_email
import app.repositories.resume_repo as resume_repo
import app.repositories.jd_repo as jd_repo
from app.services import match_service
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/matching", tags=["匹配"])


class JDMatchRequest(BaseModel):
    jd_id: int


class SimilarRequest(BaseModel):
    resume_id: int


def _serialize_result(item: dict) -> dict:
    r = item["resume"]
    bars = item.get("bars") or {}
    return {
        "rank": item.get("rank"),
        "resume_id": r.id,
        "name": r.name,
        "phone": mask_phone(r.phone),
        "email": mask_email(r.email),
        "score": item.get("score", item.get("similarity")),
        "grade": item.get("grade"),
        "reason": item.get("reason") or ("内容相似度 " + str(item.get("score", item.get("similarity"))) + "%" if "similarity" in item else ""),
        "matched_skills": item.get("matched_skills", []),
        "experience_years": r.experience_years,
        "education": r.education,
        # V2.0 新增
        "industry": r.industry if hasattr(r, "industry") else None,
        "major": r.major if hasattr(r, "major") else None,
        "expected_salary": r.expected_salary if hasattr(r, "expected_salary") else None,
        "expected_location": r.expected_location if hasattr(r, "expected_location") else None,
        "age": r.age if hasattr(r, "age") else None,
        "gender": r.gender if hasattr(r, "gender") else None,
        "dimensions": item.get("dimensions"),
        "weights": item.get("weights"),
        # V2.11.6 BARS 档位信息
        "level_summary": bars.get("level_summary"),
        "confidence": bars.get("confidence"),
        "engine": bars.get("engine"),
        "needs_review": bool(bars.get("needs_review")),
        "veto": bool((bars.get("hard_gate") or {}).get("veto")),
        "flags": bars.get("flags") or [],
    }


def _grade_of(score: float) -> str:
    """按总分定级：S≥85 / A≥75 / B≥60 / C<60（阈值统一取自配置）"""
    from app.core.config import GRADE_S_SCORE, GRADE_A_SCORE, GRADE_B_SCORE
    value = float(score or 0)
    if value >= GRADE_S_SCORE:
        return "S"
    if value >= GRADE_A_SCORE:
        return "A"
    if value >= GRADE_B_SCORE:
        return "B"
    return "C"


# 库等级排序：只允许往更高的库走，避免把已入库的高等级简历降级抹掉
_LIBRARY_RANK = {
    "待筛重": 0, "暂存库": 0, "甄别库": 1, "人才库": 2, "候选人库": 3,
}


def _promote_library(r, target_library: str, now) -> bool:
    """把简历推进到对应等级库（只升不降）

    V2.11.6：以前「职位管理 → 已归集候选人」只写 jd_id，不写 library，
    于是同一批人在职位管理看得到、在简历库的人才库·B 里却是 0 条。
    现在归集时同步写库归属，两处口径一致。
    """
    cur = getattr(r, "library", None) or "待筛重"
    if cur == "重复丢弃":
        return False
    if _LIBRARY_RANK.get(target_library, 0) <= _LIBRARY_RANK.get(cur, 0):
        return False
    r.library = target_library
    r.screened_at = now
    r.graded_at = now
    return True


def _run_jd_match(jd_text: str, task_id: str, jd=None):
    """后台执行 JD 匹配

    V2.11.6：判档口径与「暂存库 AI 筛选」「评审页重新判档」完全一致（都走 BARS），
    并把库归属（library）、打分依据岗位（score_jd_id）、BARS 明细一起写回。

    归集规则：总分 ≥ MATCH_COLLECT_SCORE（默认 60，即 B 级起）的简历才自动挂到该职位下，
    并按等级同步进入对应库（S/A→候选人库、B→人才库、C→甄别库）；
    低于阈值的简历只记录评分与等级，不污染职位的候选人列表。
    """
    db = SessionLocal()
    try:
        from app.core.config import MATCH_COLLECT_SCORE
        from app.services import bars_service
        from app.api.staging import library_of

        cfg = bars_service.current_settings()
        task_service.update(task_id, 10, "正在加载简历库...")
        resumes = resume_repo.list_all(db)
        task_service.update(task_id, 30, f"正在按 BARS 判档 {len(resumes)} 份简历...")

        def _on_reason(i, total):
            # 生成 AI 理由是耗时大头（本地 7B 每条几十秒），必须让进度可见
            pct = 40 + int(45 * (i - 1) / max(total, 1))
            task_service.update(task_id, pct, f"正在生成 AI 匹配理由 {i}/{total}…")

        def _on_bars(i, total, resume):
            pct = 30 + int(10 * (i - 1) / max(total, 1))
            name = getattr(resume, "name", None) or getattr(resume, "file_name", "") or ""
            task_service.update(task_id, pct, f"模型按评分卡复核 {i}/{total}：{name}")

        results = match_service.match_jd(
            jd_text, resumes, generate_reason=True, jd=jd,
            on_progress=_on_reason, on_bars_progress=_on_bars,
            bars_engine=cfg["engine"], confidence_min=cfg["confidence_min"],
            llm_top_n=cfg["llm_top_n"])
        task_service.update(task_id, 90, "正在生成结果...")
        serialized = [_serialize_result(r) for r in results]

        # 持久化结果摘要 + 写回候选人等级与阶段（接入即分流）
        from app.models.match import MatchResult
        from app.models.activity import Activity
        s_cnt = a_cnt = b_cnt = c_cnt = 0
        collected = 0
        promoted = 0
        now = datetime.now()
        for item in results:
            bars = item.get("bars") or {}
            mr = MatchResult(
                task_id=task_id, match_type="jd",
                jd_id=jd.id if jd else None,      # 之前漏写，导致历史匹配结果挂不上岗位
                target_resume_id=item["resume"].id,
                score=item["score"], reason=item.get("reason"),
                rank=item.get("rank"),
                bars_detail=json.dumps(bars, ensure_ascii=False) if bars else None,
                bars_confidence=bars.get("confidence"),
            )
            db.add(mr)
            # ---- V2.1 写回候选人字段 ----
            r = item["resume"]
            score = float(item.get("score") or 0)
            g = item.get("grade") or _grade_of(score)
            touched = False
            # ---- V2.3 归集到职位：达到阈值才归集，且「高分岗位优先」----
            if jd is not None:
                if score >= MATCH_COLLECT_SCORE:
                    # 未归集 / 已在本岗位 / 分数高于当前归属岗位 → 归集到本岗位
                    if r.jd_id is None or r.jd_id == jd.id or score > float(r.match_score or 0):
                        r.jd_id = jd.id
                        r.match_score = int(round(score))
                        r.grade = g
                        r.score_jd_id = jd.id
                        touched = True
                        collected += 1
                        # 同步库归属：让「职位管理已归集」与「简历库 → 人才库·B」口径一致
                        if _promote_library(r, library_of(g), now):
                            promoted += 1
                elif r.jd_id == jd.id:
                    # 原本挂在本岗位，重算后不达标 → 撤出归集
                    r.jd_id = None
                    r.match_score = int(round(score))
                    r.grade = g
                    r.score_jd_id = jd.id
                    touched = True
                elif r.jd_id is None:
                    # 没有任何归属：只记分数，用于人才库/看板展示
                    r.match_score = int(round(score))
                    r.grade = g
                    r.score_jd_id = jd.id
                    touched = True
            else:
                r.match_score = int(round(score))
                r.grade = g
                touched = True
            # BARS 明细落库：评审页、简历库、看板复用同一份判档结论
            if bars:
                bars_service.persist(r, bars)
            # 仅在本次匹配改写了该简历等级、且阶段为「待评估」时自动分流，不覆盖人工已推进的阶段
            # （库里标签也一并重算：老版本会把 C 级标成「人才库」，等级变了标签必须跟着走）
            if touched and (not r.stage or r.stage in ("待评估", "人才库", "甄别库", "候选人库", "暂存库")):
                if g in ("S", "A"):
                    r.stage = "初试"
                else:
                    # B/C 不推进到面试阶段，留给人工在库里处理
                    r.stage = "待评估"
            if g == "S":
                s_cnt += 1
            elif g == "A":
                a_cnt += 1
            elif g == "B":
                b_cnt += 1
            else:
                c_cnt += 1
        db.add(Activity(
            actor_type="ai", action="AI初筛",
            detail=(f"「{jd.title if jd else 'JD'}」按 BARS 判档 {len(results)} 份简历："
                    f"S {s_cnt} / A {a_cnt} / B {b_cnt} / C {c_cnt}，"
                    f"其中 {collected} 份（≥{MATCH_COLLECT_SCORE} 分）已归集到该职位"
                    + (f"，{promoted} 份同步入库" if promoted else "")
                    + "；S·A 自动进入初试"),
        ))
        db.commit()
        # 任务结果里带上归集信息，前端完成通知可直接展示
        task_service.complete(task_id, {
            "results": serialized,
            "collected": collected,
            "promoted": promoted,
            "jd_id": jd.id if jd else None,
            "jd_title": jd.title if jd else None,
            "collect_threshold": MATCH_COLLECT_SCORE,
            "engine": cfg["engine"],
        })
    except Exception as e:
        task_service.fail(task_id, str(e))
    finally:
        db.close()


@router.post("/jd")
def match_jd(data: JDMatchRequest, db: Session = Depends(get_db)):
    """JD ↔ 简历库匹配（后台任务，切换页面不中断）"""
    jd = jd_repo.get(db, data.jd_id)
    if not jd:
        raise NotFoundError("JD 不存在")
    # 同一岗位已有正在跑的匹配任务 → 直接复用，避免重复起任务
    for t in task_service.list_running(task_type="match_jd", recent_seconds=0):
        if t["status"] in ("pending", "running") and (t.get("params") or {}).get("jd_id") == jd.id:
            return ok({"task_id": t["task_id"], "jd_id": jd.id, "jd_title": jd.title},
                      "该岗位已在匹配中")
    task_id = task_service.create("match_jd", {"jd_id": jd.id, "jd_title": jd.title})
    thread = threading.Thread(target=_run_jd_match, args=(jd.text, task_id, jd), daemon=True)
    thread.start()
    return ok({"task_id": task_id, "jd_id": jd.id, "jd_title": jd.title}, "匹配任务已创建")


@router.get("/jd/{task_id}/results")
def get_match_results(task_id: str):
    """获取 JD 匹配结果"""
    task = task_service.get(task_id)
    if not task:
        raise NotFoundError("任务不存在")
    return ok({
        "status": task["status"],
        "progress": task["progress"],
        "message": task["message"],
        "results": (task["result"] or {}).get("results", []),
    })


@router.post("/similar")
def find_similar(data: SimilarRequest, db: Session = Depends(get_db)):
    """简历 ↔ 简历相似查找（同步，百份级够快）"""
    target = resume_repo.get(db, data.resume_id)
    if not target:
        raise NotFoundError("简历不存在")
    resumes = resume_repo.list_all(db)
    results = match_service.find_similar(target, resumes, top_n=10)
    return ok([_serialize_result(r) for r in results])
