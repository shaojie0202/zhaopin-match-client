"""工作日志模型（V2.1）

记录 AI / 系统 / 人工 的操作流水，支撑「工作日志」页与 AI 能力统计。
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class Activity(Base):
    __tablename__ = "activities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1, index=True)
    actor_type = Column(String(10), default="system", index=True)  # ai/system/human
    actor_name = Column(String(50))
    action = Column(String(50))          # 动作：简历接入/AI初筛/阶段流转/人工评审...
    detail = Column(Text)
    resume_id = Column(Integer, index=True)
    created_at = Column(DateTime, server_default=func.now(), index=True)
