"""去重分组模型"""
from sqlalchemy import Column, Integer, String, Float, Text, DateTime, ForeignKey, func
from app.core.database import Base


class DuplicateGroup(Base):
    __tablename__ = "duplicate_groups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1)
    group_type = Column(String(20), nullable=False)   # exact / suspect
    status = Column(String(20), default="pending", index=True)
    keep_resume_id = Column(Integer)
    created_at = Column(DateTime, server_default=func.now())
    confirmed_at = Column(DateTime)
    # V2.4 比对分析与人工处理
    analysis = Column(Text)          # JSON：逐份逐字段比对结论与建议
    jd_id = Column(Integer)          # 人工补选的目标岗位
    handled_by = Column(String(50))  # 处理人
    handle_note = Column(Text)       # 人工说明
    source = Column(String(20), default="manual")  # manual / import（导入自动筛重）


class DuplicateGroupItem(Base):
    __tablename__ = "duplicate_group_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    group_id = Column(Integer, ForeignKey("duplicate_groups.id"), index=True, nullable=False)
    resume_id = Column(Integer, nullable=False)
    similarity = Column(Float)
    match_field = Column(String(50))
    field_details = Column(Text)     # JSON：姓名/电话/邮箱逐项比对结果
    decision = Column(String(20), default="pending")  # pending / kept / duplicate
