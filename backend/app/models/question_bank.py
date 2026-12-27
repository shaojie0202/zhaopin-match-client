"""岗位面试题库模型（V2.11）

题库挂在岗位下：一个 JD 生成一套题，每题自带考察点、参考答案要点、
三档评分标准与追问。题目来源分三种（source）：
  rule    —— 规则从 JD 条目直接套模板出的题
  llm     —— 模型在规则骨架上补写的题目、答案与评分标准
  manual  —— 人工新增或改过，重新生成时不覆盖
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class QuestionBankItem(Base):
    __tablename__ = "question_bank"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1, index=True)
    jd_id = Column(Integer, index=True, nullable=False)
    category = Column(String(20), default="专业深度")   # 专业深度/职责落地/项目复盘/业绩核实/协作软性/动机稳定/情景应变/加分项
    difficulty = Column(String(10), default="进阶")     # 基础/进阶/挑战
    question = Column(Text, nullable=False)             # 题干
    focus = Column(String(200))                          # 考察点（这道题在验什么）
    jd_basis = Column(Text)                              # JD 原文依据（哪一条）
    ref_answer = Column(Text)                            # JSON: {"key_points": [...], "sample": "..."}
    rubric = Column(Text)                                # JSON: [{"level","score","desc"}, ...]
    probe = Column(Text)                                 # JSON: 追问数组
    source = Column(String(10), default="llm")
    status = Column(String(10), default="active", index=True)  # active / archived
    sort_order = Column(Integer, default=0)
    generated_at = Column(DateTime)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
