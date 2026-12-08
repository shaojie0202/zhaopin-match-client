"""面试记录模型（V2.1）

候选人面试日程与结果，支撑「面试日程」与「候选人流程」看板。
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class Interview(Base):
    __tablename__ = "interviews"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1, index=True)
    resume_id = Column(Integer, index=True)
    jd_id = Column(Integer, index=True)
    round = Column(String(20))                      # 初试/复试/终试
    scheduled_at = Column(DateTime)
    interviewer = Column(String(100))
    status = Column(String(20), default="待安排")     # 待安排/已安排/已完成/已取消
    result = Column(String(20))                     # 通过/不通过/待定
    note = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
