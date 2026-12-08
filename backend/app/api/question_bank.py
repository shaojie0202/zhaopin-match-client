"""岗位面试题库 API（V2.11）

- GET    /question-bank/positions        有 JD 的岗位列表 + 各自题量（左侧导航）
- GET    /question-bank?jd_id=           某岗位题库（题干/考察点/参考答案/评分标准/追问）
- POST   /question-bank/generate         建后台生成任务，立即返回 task_id（不再随请求存亡）
- GET    /question-bank/generate/status  读生成任务进度（切页/重进页面后继续跟踪）
- POST   /question-bank/generate/cancel  取消生成（批间停下，保留已生成部分）
- POST   /question-bank                  手工新增一题
- PATCH  /question-bank/{id}             编辑（改过即标 manual，重新生成不覆盖）
- DELETE /question-bank/{id}             删除

题库以岗位为单位：一个 JD 一套题，避免通用题库和具体岗位对不上。

生成放后台线程执行的原因：本地 7B 出 6 题约 1–3 分钟。原先同步占用请求，
用户切到别的页面组件卸载，响应无人接收、进度条消失，回来看到旧列表，
体感就是"切页就中断"。现在任务独立于请求存续，切页只丢 UI，不丢任务。
"""
import json
import threading
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.models.jd import JD
from app.models.question_bank import QuestionBankItem
from app.schemas.common import ok
from app.services import question_bank_service as qbs
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/question-bank", tags=["面试题库"])

# 取消标记：task_id -> True。只在内存里，任务本就是进程内线程。
_stop_flags = {}
_stop_lock = threading.Lock()
TASK_TYPE = "question_bank"


class GenerateIn(BaseModel):
    jd_id: int
    use_llm: bool = True
    count: int = qbs.DEFAULT_COUNT
    replace: bool = False


class ItemIn(BaseModel):
    jd_id: int
    question: str
    category: Optional[str] = "专业深度"
    difficulty: Optional[str] = "进阶"
    focus: Optional[str] = None
    jd_basis: Optional[str] = None
    ref_answer: Optional[dict] = None
    rubric: Optional[List[dict]] = None
    probe: Optional[List[str]] = None


class ItemPatch(BaseModel):
    question: Optional[str] = None
    category: Optional[str] = None
    difficulty: Optional[str] = None
    focus: Optional[str] = None
    jd_basis: Optional[str] = None
    ref_answer: Optional[dict] = None
    rubric: Optional[List[dict]] = None
    probe: Optional[List[str]] = None
    status: Optional[str] = None


@router.get("/positions")
def positions(db: Session = Depends(get_db)):
    """岗位列表 + 题量统计。没有 JD 就没有题库，这里只列已有 JD 的岗位"""
    rows = db.query(JD).order_by(JD.id.desc()).all()
    counts = {}
    for (jd_id, n) in db.query(
        QuestionBankItem.jd_id, func.count(QuestionBankItem.id)
    ).filter(QuestionBankItem.status == "active").group_by(QuestionBankItem.jd_id).all():
        counts[jd_id] = n
    return ok([{
        "id": j.id,
        "title": j.title,
        "headcount": j.headcount or 1,
        "question_count": counts.get(j.id, 0),
        "has_jd": bool((j.text or "").strip()),
    } for j in rows])


@router.get("")
def listing(jd_id: int = Query(..., description="岗位 ID"),
            include_archived: bool = False,
            db: Session = Depends(get_db)):
    jd = db.query(JD).filter(JD.id == jd_id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="岗位不存在")
    q = db.query(QuestionBankItem).filter(QuestionBankItem.jd_id == jd_id)
    if not include_archived:
        q = q.filter(QuestionBankItem.status == "active")
    rows = q.order_by(QuestionBankItem.sort_order, QuestionBankItem.id).all()
    items = [qbs.to_dict(r) for r in rows]

    by_cat = {}
    for it in items:
        by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
    max_score = sum(max((r["score"] for r in it["rubric"]), default=5) for it in items)
    return ok({
        "jd": {"id": jd.id, "title": jd.title, "text": jd.text or "",
               "headcount": jd.headcount or 1},
        "items": items,
        "counts": {"total": len(items), "by_category": by_cat,
                   "max_score": max_score},
        "categories": list(qbs.CATEGORIES),
        "difficulties": list(qbs.DIFFICULTIES),
    })


def _running_task_of(jd_id: int) -> Optional[dict]:
    """同一岗位是否已有生成中的任务，避免连点跑两份"""
    for t in task_service.list_running(task_type=TASK_TYPE, recent_seconds=0):
        if (t.get("params") or {}).get("jd_id") == jd_id:
            return t
    return None


def _should_stop(task_id: str):
    def check() -> bool:
        with _stop_lock:
            return bool(_stop_flags.get(task_id))
    return check


def _run_generate(task_id: str, jd_id: int, use_llm: bool, count: int, replace: bool) -> None:
    """后台线程：生成 → 写库 → 记活动。自带会话，不依赖任何请求的 db"""
    db = SessionLocal()
    try:
        jd = db.query(JD).filter(JD.id == jd_id).first()
        if not jd:
            task_service.fail(task_id, "岗位不存在")
            return
        task_service.update(task_id, 3, "正在拆解岗位 JD 的考察条目", "running")

        def on_progress(done: int, total: int, msg: str) -> None:
            pct = 5 + int(done / max(total, 1) * 85)
            task_service.update(task_id, min(pct, 90), msg, "running")

        items, engine, note = qbs.generate(
            jd, use_llm=use_llm, count=count,
            on_progress=on_progress, should_stop=_should_stop(task_id),
        )
        if not items:
            task_service.fail(task_id, note or "生成失败：JD 拆不出可考察条目")
            return

        task_service.update(task_id, 92, "正在写入题库", "running")
        stat = qbs.sync(db, jd, items, replace=replace, engine=engine)
        from app.models.activity import Activity
        db.add(Activity(actor_type="ai", action="生成面试题库",
                        detail=f"{jd.title}：{engine} 生成 {len(items)} 题，新增 {stat['added']}，"
                               f"复用 {stat['skipped']}，库内共 {stat['total']} 题"))
        db.commit()
        task_service.complete(task_id, {
            **stat, "engine": engine, "note": note, "generated": len(items),
            "jd_id": jd_id, "jd_title": jd.title,
        })
    except Exception as exc:  # 后台线程异常必须落成 failed，否则前端会一直转
        task_service.fail(task_id, f"{type(exc).__name__}: {exc}")
    finally:
        with _stop_lock:
            _stop_flags.pop(task_id, None)
        db.close()


@router.post("/generate")
def generate(payload: GenerateIn, db: Session = Depends(get_db)):
    """创建生成任务并立即返回 task_id（耗时 1–3 分钟，跑在后台线程）"""
    jd = db.query(JD).filter(JD.id == payload.jd_id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if not (jd.text or "").strip():
        raise HTTPException(status_code=400, detail="该岗位还没有 JD 正文，无法出题")

    running = _running_task_of(jd.id)
    if running:
        return ok({"task_id": running["task_id"], "jd_id": jd.id, "reused": True},
                  "该岗位已在生成中，已接上原任务")

    task_id = task_service.create(TASK_TYPE, {
        "jd_id": jd.id, "jd_title": jd.title,
        "use_llm": payload.use_llm, "count": payload.count, "replace": payload.replace,
    })
    threading.Thread(
        target=_run_generate,
        args=(task_id, jd.id, payload.use_llm, payload.count, payload.replace),
        daemon=True,
    ).start()
    return ok({"task_id": task_id, "jd_id": jd.id, "reused": False}, "生成任务已创建")


@router.get("/generate/status")
def generate_status(task_id: str = Query(..., description="生成任务 ID")):
    """读生成进度；任务在内存里，应用重启后按中断处理"""
    t = task_service.get(task_id)
    if not t:
        from app.models.task import Task
        db = SessionLocal()
        try:
            row = db.query(Task).filter(Task.task_id == task_id).first()
            if not row:
                raise HTTPException(status_code=404, detail="任务不存在")
            interrupted = row.status in ("pending", "running")
            return ok({
                "task_id": task_id, "status": "failed" if interrupted else row.status,
                "progress": row.progress or 0,
                "message": "任务已中断（应用重启或进程退出），可重新生成" if interrupted else (row.message or ""),
                "error": "interrupted" if interrupted else row.error_message,
                "params": json.loads(row.params or "{}"),
                "result": json.loads(row.result_summary) if row.result_summary else None,
                "cancellable": False,
            })
        finally:
            db.close()
    return ok({
        "task_id": task_id,
        "status": t["status"],
        "progress": t["progress"],
        "message": t["message"],
        "error": t["error"],
        "params": t.get("params") or {},
        "result": t.get("result"),
        # 起始时间（epoch 秒）：切页回来重接进度时，用时接着算而不是从 0 开始
        "started_at": t.get("created_at"),
        "cancellable": t["status"] in ("pending", "running"),
    })


class CancelIn(BaseModel):
    task_id: str


@router.post("/generate/cancel")
def cancel_generate(payload: CancelIn):
    """取消生成：批间停下，已生成的题照常写入（不白跑）"""
    t = task_service.get(payload.task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    if t["status"] not in ("pending", "running"):
        return ok({"cancelled": False}, "任务已结束，无需取消")
    with _stop_lock:
        _stop_flags[payload.task_id] = True
    task_service.update(payload.task_id, t["progress"], "正在取消，等当前这题出完", "running")
    return ok({"cancelled": True}, "已请求取消")


@router.post("")
def create(payload: ItemIn, db: Session = Depends(get_db)):
    jd = db.query(JD).filter(JD.id == payload.jd_id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="岗位不存在")
    if not (payload.question or "").strip():
        raise HTTPException(status_code=400, detail="题干不能为空")
    rubric = payload.rubric or [
        {"level": lv, "score": sc, "desc": qbs.default_rubric(lv)}
        for lv, sc in qbs.RUBRIC_LEVELS
    ]
    row = QuestionBankItem(
        jd_id=payload.jd_id,
        question=payload.question.strip(),
        category=payload.category if payload.category in qbs.CATEGORIES else "专业深度",
        difficulty=payload.difficulty if payload.difficulty in qbs.DIFFICULTIES else "进阶",
        focus=payload.focus,
        jd_basis=payload.jd_basis,
        ref_answer=json.dumps(payload.ref_answer or {"key_points": [], "sample": ""},
                              ensure_ascii=False),
        rubric=json.dumps(rubric, ensure_ascii=False),
        probe=json.dumps(payload.probe or [], ensure_ascii=False),
        source="manual",
        status="active",
        sort_order=999,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return ok(qbs.to_dict(row), "已新增题目")


@router.patch("/{item_id}")
def update(item_id: int, payload: ItemPatch, db: Session = Depends(get_db)):
    row = db.query(QuestionBankItem).filter(QuestionBankItem.id == item_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="题目不存在")
    data = payload.dict(exclude_unset=True)
    for field in ("question", "focus", "jd_basis", "status", "category", "difficulty"):
        if field in data and data[field] is not None:
            setattr(row, field, data[field])
    for field in ("ref_answer", "rubric", "probe"):
        if field in data and data[field] is not None:
            setattr(row, field, json.dumps(data[field], ensure_ascii=False))
    # 人工改过就锁定来源，重新生成不覆盖
    if row.source != "manual":
        row.source = "manual"
    db.commit()
    db.refresh(row)
    return ok(qbs.to_dict(row), "已保存")


@router.delete("/{item_id}")
def remove(item_id: int, db: Session = Depends(get_db)):
    row = db.query(QuestionBankItem).filter(QuestionBankItem.id == item_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="题目不存在")
    db.delete(row)
    db.commit()
    return ok({"id": item_id}, "已删除")
