"""操作日志模型 - 可追溯"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class OperationLog(Base):
    __tablename__ = "operation_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1)
    action = Column(String(50), nullable=False)
    target_type = Column(String(50))
    target_id = Column(Integer)
    detail = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
