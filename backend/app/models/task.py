"""任务模型"""
from sqlalchemy import Column, String, Integer, Text, DateTime, func
from app.core.database import Base


class Task(Base):
    __tablename__ = "tasks"

    task_id = Column(String(50), primary_key=True)
    user_id = Column(Integer, default=1)
    type = Column(String(30), nullable=False)
    status = Column(String(20), default="pending", index=True)
    progress = Column(Integer, default=0)
    message = Column(String(255))
    params = Column(Text)
    result_summary = Column(Text)
    error_message = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
