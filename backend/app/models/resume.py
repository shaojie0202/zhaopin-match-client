"""简历模型"""
from sqlalchemy import Column, Integer, String, Text, DateTime, func
from app.core.database import Base


class Resume(Base):
    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, default=1, index=True)
    file_name = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    file_hash = Column(String(64), index=True)
    raw_text = Column(Text)
    name = Column(String(100))
    phone = Column(String(50))
    email = Column(String(100))
    skills = Column(Text)            # JSON 数组字符串
    experience_years = Column(Integer)
    education = Column(String(50))
    summary = Column(Text)
    # V2.0 五维打分新增字段
    industry = Column(String(100))         # 所在行业
    expected_salary = Column(String(100))  # 期望薪资（原文，可能含区间）
    expected_location = Column(String(100))  # 期望工作地点
    company_history = Column(Text)         # 工作履历 JSON：[{company,title,years}]
    major = Column(String(100))            # 专业
    certificates = Column(Text)            # 证书 JSON 数组字符串
    age = Column(Integer)                  # 年龄（仅展示，不参与打分）
    gender = Column(String(10))            # 性别（仅展示，不参与打分）
    parse_status = Column(String(20), default="pending")
    parse_method = Column(String(20))
    duplicate_status = Column(String(20), default="normal", index=True)
    # V2.1 招聘流程字段（候选人 = 简历主体）
    stage = Column(String(20), default="待评估", index=True)   # 待评估/初试/复试/背调/待发Offer/Offer/已入职/已淘汰/人才库
    grade = Column(String(4), index=True)                      # S/A/B/C 初筛等级
    match_score = Column(Integer)                              # 最近一次匹配总分
    source_channel = Column(String(50))                        # 来源渠道
    # V2.10 来源自动识别（与人工指定的 source_channel 分开记账，便于审计）
    source_auto = Column(String(50))                           # 系统识别出的来源
    source_confidence = Column(Integer)                        # 识别置信度 0-98
    source_evidence = Column(String(255))                      # 判定依据（命中的文件名/页眉痕迹）
    source_locked = Column(Integer, default=0)                 # 1=人工确认或修改过，批量识别不再覆盖
    jd_id = Column(Integer, index=True)                        # 关联岗位
    review_note = Column(Text)                                 # 人工评审结论
    tags = Column(Text)              # JSON 数组字符串
    # V2.4 筛重与分级入库
    library = Column(String(20), default="待筛重", index=True)  # 待筛重/暂存库/候选人库/人才库/甄别库/重复丢弃
    dedupe_status = Column(String(20), default="pending", index=True)  # pending/analyzed/confirmed
    dedupe_group_id = Column(Integer, index=True)   # 归属的疑似重复组
    dedupe_note = Column(Text)                      # 人工筛重说明
    screened_at = Column(DateTime)                  # AI 筛选完成时间
    graded_at = Column(DateTime)                    # 分级入库时间
    score_jd_id = Column(Integer)                   # 打分所依据的岗位
    # V2.6 BARS 判档结果（完整可审计明细存 JSON，其余为查询用的冗余列）
    bars_detail = Column(Text)                      # BARS 完整结果 JSON
    bars_confidence = Column(Integer)               # 置信度 0-100
    bars_engine = Column(String(20))                # rule / hybrid / llm
    bars_review = Column(Integer, default=0)        # 1 = 需人工复核
    bars_veto = Column(Integer, default=0)          # 1 = 触发硬门槛一票否决
    # V2.11 正文哈希去重 + 人工扣分项
    content_hash = Column(String(64), index=True)   # 归一化正文的 sha256（剔站点页眉后）
    manual_deductions = Column(Text)                # JSON：人工补充的扣分项，不动自动判档
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
