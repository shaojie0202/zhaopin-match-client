"""匹配结果模型"""
from sqlalchemy import Column, Integer, String, Float, Text, DateTime, func
from app.core.database import Base


class MatchResult(Base):
    __tablename__ = "match_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(50), nullable=False, index=True)
    user_id = Column(Integer, default=1)
    match_type = Column(String(20), nullable=False)   # jd / similar
    jd_id = Column(Integer, index=True)
    source_resume_id = Column(Integer, index=True)
    target_resume_id = Column(Integer, nullable=False)
    score = Column(Float, nullable=False)
    reason = Column(Text)
    matched_skills = Column(Text)
    rank = Column(Integer)
    # V2.6：BARS 判档留痕（同一份简历多轮筛选可追溯当时的档位与置信度）
    bars_detail = Column(Text)
    bars_confidence = Column(Integer)
    created_at = Column(DateTime, server_default=func.now())
