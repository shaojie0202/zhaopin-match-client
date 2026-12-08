"""数据备份 API —— 一键备份 / 恢复 / 清空

对外交付必备：使用者必须能随时把数据带走、也能随时彻底销毁。
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.common import ok
from app.services import backup_service
from io import BytesIO

router = APIRouter(prefix="/api/v1/backup", tags=["数据备份"])


class PurgeIn(BaseModel):
    confirm: bool = False


@router.get("/stats")
def backup_stats(db: Session = Depends(get_db)):
    """数据概况：存了多少、占多大、在哪"""
    return ok(backup_service.collect_stats())


@router.get("/pack")
def download_backup():
    """下载完整备份包（数据库 + 简历原文件）"""
    try:
        content, filename = backup_service.backup_pack()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"备份失败：{e}")
    return StreamingResponse(
        BytesIO(content),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/restore")
async def restore_backup(file: UploadFile = File(...)):
    """上传备份包并恢复数据。

    恢复前会自动把当前数据另存一份到 data/_restore_safety_<时间戳>/，
    出问题可手动回退。
    """
    name = (file.filename or "").lower()
    if not name.endswith(".zip"):
        raise HTTPException(status_code=400, detail="请上传 .zip 备份包")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="备份包为空")
    # zip 魔数校验，避免把非 zip 文件传进来
    if not content.startswith(b"PK"):
        raise HTTPException(status_code=400, detail="文件不是有效的备份包")

    try:
        return ok(backup_service.restore_pack(content, confirm=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"恢复失败：{e}")


@router.post("/purge")
def purge_data(payload: PurgeIn, db: Session = Depends(get_db)):
    """清空全部业务数据（不可逆）。模型配置保留。"""
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="清空数据需要显式确认")
    try:
        return ok(backup_service.purge_all(confirm=True))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清空失败：{e}")
