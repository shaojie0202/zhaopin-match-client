"""任务进度 API"""
from typing import Optional

from fastapi import APIRouter
from app.core.exceptions import NotFoundError
from app.schemas.common import ok
from app.services.task_service import task_service

router = APIRouter(prefix="/api/v1/tasks", tags=["任务"])


def _task_out(task: dict) -> dict:
    result = task.get("result") or {}
    params = task.get("params") or {}
    return {
        "task_id": task["task_id"],
        "type": task["type"],
        "status": task["status"],
        "progress": task["progress"],
        "message": task["message"],
        "result": task.get("result"),
        "error": task.get("error"),
        "params": params,
        # 匹配任务关键信息，前端无需再反查岗位
        "jd_id": params.get("jd_id"),
        "jd_title": params.get("jd_title"),
        "collected": result.get("collected"),
        "counts": result.get("counts"),
        "total": len(result.get("results") or []) or None,
    }


@router.get("/running")
def list_running(type: Optional[str] = None):
    """运行中的任务（含刚结束的），用于跨页面 / 重进页面恢复跟踪"""
    return ok([_task_out(t) for t in task_service.list_running(task_type=type)])


@router.get("/{task_id}")
def get_task(task_id: str):
    task = task_service.get(task_id)
    if not task:
        raise NotFoundError("任务不存在")
    return ok(_task_out(task))
