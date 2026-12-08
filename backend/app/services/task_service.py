"""任务进度服务 - 内存 + 数据库双写"""
import threading
import time
import uuid
from typing import Dict, List, Optional
from app.core.database import SessionLocal
from app.models.task import Task


class TaskService:
    def __init__(self):
        self._tasks: Dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, task_type: str, params: dict = None) -> str:
        task_id = f"task-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._tasks[task_id] = {
                "task_id": task_id,
                "type": task_type,
                "status": "pending",
                "progress": 0,
                "message": "任务已创建",
                "result": None,
                "error": None,
                "params": dict(params or {}),
                "created_at": time.time(),
            }
        # 持久化
        db = SessionLocal()
        try:
            import json
            task = Task(
                task_id=task_id,
                type=task_type,
                status="pending",
                progress=0,
                message="任务已创建",
                params=json.dumps(params or {}, ensure_ascii=False),
            )
            db.add(task)
            db.commit()
        finally:
            db.close()
        return task_id

    def update(self, task_id: str, progress: int, message: str, status: str = "running"):
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].update({
                    "progress": progress,
                    "message": message,
                    "status": status,
                })
        db = SessionLocal()
        try:
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if task:
                task.progress = progress
                task.message = message
                task.status = status
                db.commit()
        finally:
            db.close()

    def complete(self, task_id: str, result: dict = None, message: str = "任务完成"):
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].update({
                    "status": "completed",
                    "progress": 100,
                    "message": message,
                    "result": result,
                    "finished_at": time.time(),
                })
        db = SessionLocal()
        try:
            import json
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if task:
                task.status = "completed"
                task.progress = 100
                task.message = message
                task.result_summary = json.dumps(result or {}, ensure_ascii=False, default=str)
                db.commit()
        finally:
            db.close()

    def fail(self, task_id: str, error: str):
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].update({
                    "status": "failed",
                    "message": "任务失败",
                    "error": error,
                    "finished_at": time.time(),
                })
        db = SessionLocal()
        try:
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if task:
                task.status = "failed"
                task.error_message = error
                db.commit()
        finally:
            db.close()

    def get(self, task_id: str) -> Optional[dict]:
        """取任务：先看内存，再回落到数据库。

        内存里没有通常意味着应用重启过——后台任务是进程内线程，重启即消失，
        但数据库里还留着任务记录与结果，不回落就等于"任务不存在"，
        用户会看到匹配结果凭空消失。
        """
        with self._lock:
            t = self._tasks.get(task_id)
            if t:
                return dict(t)
        db = SessionLocal()
        try:
            row = db.query(Task).filter(Task.task_id == task_id).first()
            if not row:
                return None
            return self._row_to_task(row)
        finally:
            db.close()

    @staticmethod
    def _row_to_task(row) -> dict:
        import json

        def _loads(raw, default):
            if not raw:
                return default
            try:
                return json.loads(raw)
            except Exception:
                return default

        created = getattr(row, "created_at", None)
        updated = getattr(row, "updated_at", None)
        ts = None
        if created is not None:
            try:
                ts = created.timestamp()
            except Exception:
                ts = None
        finished_at = None
        if row.status in ("completed", "failed") and updated is not None:
            try:
                finished_at = updated.timestamp()
            except Exception:
                finished_at = None
        return {
            "task_id": row.task_id,
            "type": row.type,
            "status": row.status,
            "progress": row.progress or 0,
            "message": row.message or "",
            "result": _loads(row.result_summary, None),
            "error": row.error_message,
            "params": _loads(row.params, {}) or {},
            "created_at": ts,
            "finished_at": finished_at,
            "from_db": True,
        }

    def list_running(self, task_type: Optional[str] = None, recent_seconds: float = 60.0) -> List[dict]:
        """列出运行中的任务（含刚刚结束的），供前端跨页面/重进页面后恢复跟踪。

        recent_seconds：结束不超过该秒数的任务也一并返回，
        避免前端切换页面回来的轮询空档里漏掉"已完成"事件。

        内存 + 数据库双读：应用重启后内存是空的，但数据库里还有任务，
        不双读的话重开页面就接不上上一次的匹配/导入。
        """
        now = time.time()
        out = []
        seen = set()
        with self._lock:
            for t in self._tasks.values():
                if task_type and t["type"] != task_type:
                    continue
                if t["status"] in ("pending", "running"):
                    out.append(dict(t))
                elif t.get("finished_at") and now - t["finished_at"] <= recent_seconds:
                    out.append(dict(t))
                seen.add(t["task_id"])
        # 数据库补齐（重启后内存没有的那部分）
        db = SessionLocal()
        try:
            q = db.query(Task)
            if task_type:
                q = q.filter(Task.type == task_type)
            for row in q.all():
                if row.task_id in seen:
                    continue
                item = self._row_to_task(row)
                if item["status"] in ("pending", "running"):
                    out.append(item)
                elif item.get("finished_at") and now - item["finished_at"] <= recent_seconds:
                    out.append(item)
        finally:
            db.close()
        out.sort(key=lambda x: x.get("created_at") or 0)
        return out

    def mark_interrupted(self) -> int:
        """把残留的 pending/running 任务标记为已中断（应用重启即执行）。

        后台任务跑在进程内线程里，进程一停就没人收尾，数据库里会永远挂着
        「进行中」的任务，用户既看不到结果也重新发起不了。
        """
        db = SessionLocal()
        try:
            rows = db.query(Task).filter(Task.status.in_(["pending", "running"])).all()
            for row in rows:
                row.status = "failed"
                row.message = "任务已中断"
                row.error_message = "应用关闭或重启导致任务中断，可重新发起"
            if rows:
                db.commit()
            return len(rows)
        finally:
            db.close()


task_service = TaskService()
