"""应用设置读写（本地 app_settings 表）"""
from typing import Dict

from app.core.config import DEFAULT_SETTINGS
from app.core.database import SessionLocal
from app.models.settings import AppSetting


def get_all() -> Dict[str, str]:
    db = SessionLocal()
    try:
        values = {row.key: row.value for row in db.query(AppSetting).all()}
    finally:
        db.close()
    result = dict(DEFAULT_SETTINGS)
    result.update(values)
    return result


def get(key: str, default=None):
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        return row.value if row else (DEFAULT_SETTINGS.get(key, default))
    finally:
        db.close()


def set_many(values: Dict[str, str]) -> Dict[str, str]:
    db = SessionLocal()
    try:
        for key, value in values.items():
            row = db.query(AppSetting).filter(AppSetting.key == key).first()
            if row:
                row.value = "" if value is None else str(value)
            else:
                db.add(AppSetting(key=key, value="" if value is None else str(value)))
        db.commit()
    finally:
        db.close()
    return get_all()


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return value[:2] + "***"
    return value[:4] + "***" + value[-4:]
