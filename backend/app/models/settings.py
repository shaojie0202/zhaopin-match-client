"""应用设置（键值存储）

用于保存模型接入配置（本地 Ollama / 云端 OpenAI 兼容 API）。
密钥以明文保存在本地数据目录，仅本机可读，不上传任何外部服务。
"""
from sqlalchemy import Column, String, Text, DateTime, func
from app.core.database import Base


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
