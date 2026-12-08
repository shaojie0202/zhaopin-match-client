"""FastAPI 主入口"""
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.database import init_db
from app.core.exceptions import AppError
from app.schemas.common import fail
from app.api import (
    resumes, jds, matching, dedupe, tasks, exports, dashboard, candidates, staging, settings,
    bars, reports, question_bank, backup, onboarding,
)

app = FastAPI(title="本地AI招聘助手", version="1.0.0", docs_url="/api/docs")


@app.on_event("startup")
def startup():
    init_db()
    # 后台任务跑在进程内线程里，重启即中断：把残留的「进行中」任务标记为已中断，
    # 否则它们会永远挂在任务列表里，用户既看不到结果也重新发起不了
    try:
        from app.services.task_service import task_service
        n = task_service.mark_interrupted()
        if n:
            print(f"[启动] 已标记 {n} 个中断任务")
    except Exception as e:  # 清理失败不影响启动
        print(f"[启动] 清理中断任务失败：{e}")


# 全局异常处理
@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.code, content=fail(exc.code, exc.message))


# 注册 API 路由
app.include_router(resumes.router)
app.include_router(jds.router)
app.include_router(matching.router)
app.include_router(dedupe.router)
app.include_router(staging.router)
app.include_router(settings.router)
app.include_router(tasks.router)
app.include_router(exports.router)
app.include_router(dashboard.router)
app.include_router(candidates.router)
app.include_router(bars.router)
app.include_router(reports.router)
app.include_router(question_bank.router)
app.include_router(backup.router)
app.include_router(onboarding.router)


# 健康检查
@app.get("/api/health")
def health():
    from app.services.llm_service import llm_service
    from app.services.embedding_service import embedding_service
    return {
        "status": "ok",
        "ollama": llm_service.is_available(),
        "model_provider": llm_service.current_config()["provider"],
        "model_name": llm_service.current_config()["model"],
        "embedding_backend": embedding_service.backend_name(),
    }


# 托管前端静态文件（交付模式）
# exe 打包场景：dist 被打进 _MEIPASS/frontend/dist，用 sys._MEIPASS 定位
import sys
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles


class SPAStaticFiles(StaticFiles):
    """支持 SPA history 路由：找不到静态文件时回退到 index.html。

    否则直接访问 /overview、/pipeline 等前端路由会 404，
    桌面窗口里刷新页面就会白屏。
    """

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


if getattr(sys, "frozen", False):
    FRONTEND_DIST = Path(sys._MEIPASS) / "frontend" / "dist"
else:
    FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", SPAStaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
