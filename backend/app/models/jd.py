"""JD 岗位描述模型"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class JD(Base):
    __tablename__ = "jds"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1, index=True)
    title = Column(String(200), nullable=False)
    text = Column(Text, nullable=False)
    requirements = Column(Text)
    tags = Column(Text)
    # V2.0 五维权重（整数百分比，默认合计100）
    weight_hard = Column(Integer, default=20)       # 硬性条件
    weight_skill = Column(Integer, default=35)      # 技能匹配
    weight_industry = Column(Integer, default=15)   # 行业经验
    weight_stability = Column(Integer, default=10)  # 工作稳定性
    weight_salary_location = Column(Integer, default=20)  # 薪资地点
    # V2.0 硬性条件阈值
    min_education = Column(String(50))      # 最低学历
    min_years = Column(Integer)             # 最低工作年限
    required_major = Column(String(100))    # 要求专业
    required_certificates = Column(Text)    # 要求证书 JSON 数组
    # V2.0 匹配基准值
    target_industry = Column(String(100))   # 目标行业
    salary_range = Column(String(100))      # 薪资范围（原文）
    work_location = Column(String(100))     # 工作地点
    headcount = Column(Integer, default=1)  # V2.1 需求人数
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
