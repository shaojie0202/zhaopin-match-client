"""月度招聘报告 API（V2.9 → V2.11.2 改为后台任务）

- GET  /reports/months                      有数据的月份列表
- GET  /reports/monthly?month=              当月统计底座（纯规则，不调模型）
- GET  /reports/monthly/saved               上次模型生成的报告（无则 null）
- POST /reports/monthly/generate            建生成任务，立即返回 task_id
- GET  /reports/monthly/generate/status     读生成进度（切页/重进页面后继续跟踪）
- POST /reports/monthly/generate/cancel     取消生成（不落盘，已算的统计不予保留）

生成放后台线程的原因与题库一致：原先一个同步请求要等模型 30–60 秒，
用户切到别的页面组件卸载，响应无人接收、进度条消失，回到页面看不到结果，
体感就是"切页就中断"。现在任务独立于请求，切页只丢 UI，不丢任务。
"""
import json
import threading
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.schemas.common import ok
from app.services import report_service
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/reports", tags=["月度报告"])

TASK_TYPE = "monthly_report"

# 取消标记：task_id -> True。与题库同一套路，只在内存里
_stop_flags = {}
_stop_lock = threading.Lock()


class GenerateIn(BaseModel):
    month: Optional[str] = None


class CancelIn(BaseModel):
    task_id: str


def _should_stop(task_id: str):
    def check() -> bool:
        with _stop_lock:
            return bool(_stop_flags.get(task_id))
    return check


def _running_task_of(month: str) -> Optional[dict]:
    """同一月份已有生成中的任务就不重复跑，直接接上"""
    for t in task_service.list_running(task_type=TASK_TYPE, recent_seconds=0):
        if (t.get("params") or {}).get("month") == month:
            return t
    return None


def _run_generate(task_id: str, month: str) -> None:
    """后台线程：统计 → 模型撰写 → 落盘。自带会话，不依赖任何请求的 db"""
    db = SessionLocal()
    try:
        payload = report_service.generate_ai(
            db, month,
            on_progress=lambda pct, msg: task_service.update(task_id, pct, msg, "running"),
            should_stop=_should_stop(task_id),
        )
        ai = payload.get("ai") or {}
        value = payload["period"]["value"]

        if payload.get("cancelled"):
            task_service.fail(task_id, ai.get("error") or "已取消，本次生成结果未保存")
            return
        if not ai.get("ok"):
            task_service.fail(task_id, ai.get("error") or "模型未返回可用内容")
            return

        # 结果只回收一份摘要：完整正文已落盘，页面直接用 /monthly/saved 取，
        # 不往任务结果里塞十几 KB 的底稿，避免任务表越写越胖
        note = ai.get("save_error")
        task_service.complete(task_id, {
            "month": value,
            "ok": True,
            "cancelled": False,
            "word_count": ai.get("word_count"),
            "section_count": len(ai.get("sections") or []),
            "model": (ai.get("engine") or {}).get("model"),
            "generated_at": ai.get("generated_at"),
            "save_error": note,
        }, message="报告已生成" + ("（落盘失败，仅本次可读）" if note else ""))
    except Exception as exc:  # 后台线程异常必须落成 failed，否则前端会一直转
        task_service.fail(task_id, f"{type(exc).__name__}: {exc}")
    finally:
        with _stop_lock:
            _stop_flags.pop(task_id, None)
        db.close()


@router.get("/months")
def months(db: Session = Depends(get_db)):
    """可选的报告月份（倒序）"""
    return ok(report_service.available_months(db))


@router.get("/monthly")
def monthly(month: Optional[str] = Query(None, description="YYYY-MM，缺省为本月"),
            db: Session = Depends(get_db)):
    """当月统计底座：kpi / 漏斗 / 分级 / 分岗位 / 渠道 / 面试 / 环比 / 规则体检"""
    return ok(report_service.monthly(db, month))


@router.get("/monthly/saved")
def saved(month: Optional[str] = Query(None)):
    """上次生成的报告（含模型正文）；没有生成过返回 null"""
    return ok(report_service.load_saved(month))


@router.post("/monthly/generate")
def generate(payload: Optional[GenerateIn] = None, db: Session = Depends(get_db)):
    """创建生成任务并立即返回 task_id（本地 7B 约 30–60 秒，跑在后台线程）"""
    y, m = report_service.parse_month(payload.month if payload else None)
    month = f"{y}-{m:02d}"

    running = _running_task_of(month)
    if running:
        return ok({"task_id": running["task_id"], "month": month, "reused": True},
                  f"{month} 已在生成中，已接上原任务")

    task_id = task_service.create(TASK_TYPE, {"month": month})
    threading.Thread(target=_run_generate, args=(task_id, month), daemon=True).start()
    return ok({"task_id": task_id, "month": month, "reused": False}, "生成任务已创建")


@router.get("/monthly/generate/status")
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
                "task_id": task_id,
                "status": "failed" if interrupted else row.status,
                "progress": row.progress or 0,
                "message": "任务已中断（应用重启或进程退出），可重新生成" if interrupted
                           else (row.message or ""),
                "error": "interrupted" if interrupted else row.error_message,
                "params": json.loads(row.params or "{}"),
                "result": None,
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


@router.post("/monthly/generate/cancel")
def cancel_generate(payload: CancelIn):
    """取消生成：正在调模型的那一次不会被腰斩（HTTP 请求不可中断），
    但返回后会丢弃结果、不落盘，避免留下半份报告"""
    t = task_service.get(payload.task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    if t["status"] not in ("pending", "running"):
        return ok({"cancelled": False}, "任务已结束，无需取消")
    with _stop_lock:
        _stop_flags[payload.task_id] = True
    task_service.update(payload.task_id, t["progress"], "正在取消，当前这次模型调用结束后即丢弃结果", "running")
    return ok({"cancelled": True}, "已请求取消")
