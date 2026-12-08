"""匹配链路口径统一与库归属同步的单元测试（V2.11.6）

要守住的三条底线：
1) 旧连续分算法不再误判专业多选（「财务/会计/金融」 vs 「会计学」）与证书同义
   （岗位「中级职称」 vs 简历「中级会计师」）；
2) 技能覆盖率改成双向口径，中文改写不再判 0 命中；
3) 职位匹配归集时必须同步写库归属，否则「职位管理看得到、简历库找不到」。
"""
import json

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.jd import JD
from app.models.resume import Resume
# 下面几个模型必须显式 import：Base.metadata 只建已 import 的表
from app.models.task import Task
from app.models.activity import Activity
from app.models.match import MatchResult
from app.services import bars_service, match_service, scoring_service


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------
class FakeResume:
    """最小简历对象（不落库，只给打分器用）"""

    def __init__(self, **kw):
        defaults = dict(
            id=1, name="张三", education="本科", experience_years=8,
            major="会计学", certificates='["中级会计师"]',
            skills='["成本管理","财务分析","会计核算"]',
            industry="制造业", expected_salary="8k-12k", expected_location="苏州",
            company_history='[{"company":"A","years":"5年"}]',
            raw_text="负责成本管理、预算管理与会计核算，熟悉会计准则。",
            summary="十年制造业财务管理经验。",
            age=30, gender="男",
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


class FakeJD:
    def __init__(self, **kw):
        defaults = dict(
            id=1, title="财务经理", text="负责全面财务管理、成本控制、预算管理与会计核算。",
            min_education="大专", min_years=5,
            required_major="财务/会计/金融", required_certificates='["中级职称"]',
            target_industry="制造业", salary_range="8k-12k", work_location="苏州",
            tags='["财务管理","成本控制"]',
            weight_hard=15, weight_skill=40, weight_industry=30,
            weight_stability=5, weight_salary_location=10,
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    # 后台任务会自己开一条会话并用完就 close，测试里必须给独立会话，
    # 否则会把测试自己的 session 关掉、导致对象 detached
    session.Session = Session
    yield session
    session.close()


# ---------------------------------------------------------------------------
# 1) 旧连续分算法的三个硬伤
# ---------------------------------------------------------------------------
def test_major_multi_select_not_treated_as_whole_string():
    """岗位写「财务/会计/金融」，简历写「会计学」应算专业对口（旧实现判不符）"""
    j = FakeJD()
    r = FakeResume(major="会计学")
    dim = scoring_service.score_hard(r, j)
    assert "专业匹配" in dim["reason"]

    r2 = FakeResume(major="财务学")
    assert "专业匹配" in scoring_service.score_hard(r2, j)["reason"]

    # 真正跨专业的仍然要判不符
    r3 = FakeResume(major="汉语言文字学")
    assert "专业不符" in scoring_service.score_hard(r3, j)["reason"]


def test_certificate_synonym_recognized():
    """岗位要「中级职称」，简历写「中级会计师」应判命中（旧实现判缺证）"""
    j = FakeJD()
    r = FakeResume(certificates='["助理会计师","中级会计师"]')
    dim = scoring_service.score_hard(r, j)
    assert "证书命中" in dim["reason"]
    assert "缺证书" not in dim["reason"]

    # 级别不够仍要判缺证（岗位要中级，简历只有初级）
    r2 = FakeResume(certificates='["会计初级职称"]')
    assert "缺证书" in scoring_service.score_hard(r2, j)["reason"]

    # 专业方向不同不能算命中（岗位点名要会计师，给的是经济师）
    j2 = FakeJD(required_certificates='["中级会计师"]')
    r3 = FakeResume(certificates='["中级经济师"]')
    assert "缺证书" in scoring_service.score_hard(r3, j2)["reason"]

    # 但岗位只写「中级职称」时，中级经济师同样算满足（泛称不限方向）
    assert "证书命中" in scoring_service.score_hard(r3, j)["reason"]


def test_skill_coverage_uses_two_sided_denominator():
    """简历技能远多于岗位要求时，覆盖率不应被简历技能条数稀释"""
    j = FakeJD()
    many = ["成本管理", "财务分析", "会计核算", "资金管理", "预算编制", "报表编制",
            "税务筹划", "审计", "内控", "erp", "sap", "excel", "sql", "python"]
    r = FakeResume(skills=json.dumps(many, ensure_ascii=False))
    dim = scoring_service.score_skill(j.text, 0.5, many, r.raw_text, j.tags)
    # 旧口径：命中 3 条 / 简历 14 条 = 21%
    # 双向口径：简历侧 3/14=21%，岗位侧 财务管理/成本控制 均命中 = 100% → 60%
    assert dim["score"] > 40
    assert "技能覆盖" in dim["reason"]


def test_bars_and_legacy_share_same_major_and_cert_verdict():
    """BARS 引擎与旧算法对专业/证书的结论必须一致（同一套原语）"""
    j = FakeJD()
    r = FakeResume(major="会计学", certificates='["中级会计师"]')
    res = bars_service.compute(j, r, semantic=0.6, engine="rule")
    hard = res["dimensions"]["hard"]
    assert hard["level"] == "L3"          # 学历+年限+专业+证书全达标
    assert res["score"] > 60


# ---------------------------------------------------------------------------
# 2) 匹配链路统一到 BARS
# ---------------------------------------------------------------------------
def _patch_embedding(monkeypatch):
    class FakeEmb:
        @staticmethod
        def embed_pair(a, b):
            return np.array([[1.0, 0.0]]), np.array([[1.0, 0.0] for _ in b])

        @staticmethod
        def cosine_similarity_matrix(a, b):
            return np.array([[0.62] for _ in range(len(b))])

    monkeypatch.setattr(match_service.embedding_service, "embed_pair", FakeEmb.embed_pair)
    monkeypatch.setattr(match_service.embedding_service, "cosine_similarity_matrix",
                        FakeEmb.cosine_similarity_matrix)
    monkeypatch.setattr(match_service.llm_service, "generate_match_reason",
                        lambda jd, txt, score: "理由")


def test_match_jd_with_jd_uses_bars_scoring(monkeypatch):
    """传入 jd 时必须走 BARS，返回里要带等级与档位"""
    _patch_embedding(monkeypatch)
    monkeypatch.setattr(bars_service, "current_settings",
                        lambda: {"engine": "rule", "confidence_min": 70, "llm_top_n": 0})
    j = FakeJD()
    resumes = [FakeResume(id=1, name="张天龙")]

    out = match_service.match_jd(j.text, resumes, generate_reason=False, jd=j)
    assert len(out) == 1
    assert out[0]["grade"] in ("S", "A", "B", "C")
    assert out[0]["bars"]["level_summary"]
    assert out[0]["dimensions"]["skill"]["level"].startswith("L")
    # 前端读的是 reason 字段，BARS 的 rationale 必须同时给出
    assert out[0]["dimensions"]["skill"]["reason"]


def test_match_jd_without_jd_keeps_legacy_path(monkeypatch):
    """不传 jd 时保持旧算法（语义70%+技能30%），向后兼容"""
    _patch_embedding(monkeypatch)
    resumes = [FakeResume(id=1)]
    out = match_service.match_jd("JD 文本", resumes, generate_reason=False)
    assert "bars" not in out[0]
    assert "dimensions" not in out[0]


# ---------------------------------------------------------------------------
# 3) 归集时同步写库归属（职位管理 vs 简历库口径一致）
# ---------------------------------------------------------------------------
def _make_resume(db, name, grade_expect="B"):
    r = Resume(
        user_id=1, file_name=f"{name}.pdf", file_path=f"/tmp/{name}.pdf",
        name=name, education="本科", experience_years=10, major="会计学",
        certificates='["中级会计师"]',
        skills=json.dumps(["成本管理", "财务分析", "会计核算"], ensure_ascii=False),
        industry="制造业", expected_salary="8k-12k", expected_location="苏州",
        company_history=json.dumps([{"company": "A", "years": "5年"}], ensure_ascii=False),
        raw_text="负责成本管理、预算管理与会计核算。",
        duplicate_status="normal", dedupe_status="confirmed",
        library="待筛重", stage="待评估",
    )
    db.add(r)
    db.commit()
    return r


def test_collected_resume_lands_in_talent_library(db, monkeypatch):
    """归集到职位的简历必须同时写 library，人才库·B 里要能查到"""
    from app.api import matching as matching_api
    from app.api import staging as staging_api
    from app.services import task_service as task_service_mod

    _patch_embedding(monkeypatch)
    monkeypatch.setattr(bars_service, "current_settings",
                        lambda: {"engine": "rule", "confidence_min": 70, "llm_top_n": 0})
    monkeypatch.setattr(matching_api, "SessionLocal", lambda: db.Session())
    monkeypatch.setattr(task_service_mod, "SessionLocal", lambda: db.Session())

    jd = JD(user_id=1, title="财务经理",
            text="负责全面财务管理、成本控制、预算管理与会计核算。",
            min_education="大专", min_years=5,
            required_major="财务/会计/金融", required_certificates='["中级职称"]',
            target_industry="制造业", salary_range="8k-12k", work_location="苏州",
            tags='["财务管理","成本控制"]',
            weight_hard=15, weight_skill=40, weight_industry=30,
            weight_stability=5, weight_salary_location=10)
    db.add(jd)
    db.commit()

    r = _make_resume(db, "张天龙")
    task_id = task_service_mod.task_service.create("match_jd", {"jd_id": jd.id})
    matching_api._run_jd_match(jd.text, task_id, jd)

    db.expire_all()
    fresh = db.query(Resume).filter(Resume.id == r.id).first()
    # 归集到岗位
    assert fresh.jd_id == jd.id
    assert fresh.score_jd_id == jd.id
    assert fresh.grade in ("S", "A", "B")
    # 库归属同步写入：等级对应候选人库 / 人才库
    assert fresh.library in ("人才库", "候选人库")
    # BARS 明细落库，评审页与简历库可直接复用
    assert fresh.bars_detail and json.loads(fresh.bars_detail)["dimensions"]

    # 人才库页要能查到这条
    listing = staging_api.list_library(fresh.library, page=1, page_size=50, db=db)
    assert listing["data"]["total"] >= 1
    assert any(i["id"] == fresh.id for i in listing["data"]["items"])


def test_library_promotion_never_downgrades(db, monkeypatch):
    """已在候选人库的简历被再次匹配判成 B 级时，不应被降级到人才库"""
    from app.api import matching as matching_api
    from app.services import task_service as task_service_mod

    _patch_embedding(monkeypatch)
    monkeypatch.setattr(bars_service, "current_settings",
                        lambda: {"engine": "rule", "confidence_min": 70, "llm_top_n": 0})
    monkeypatch.setattr(matching_api, "SessionLocal", lambda: db.Session())
    monkeypatch.setattr(task_service_mod, "SessionLocal", lambda: db.Session())

    jd = JD(user_id=1, title="财务经理",
            text="负责全面财务管理、成本控制、预算管理与会计核算。",
            min_education="大专", min_years=5,
            required_major="财务/会计/金融", required_certificates='["中级职称"]',
            target_industry="制造业", salary_range="8k-12k", work_location="苏州",
            tags='["财务管理","成本控制"]')
    db.add(jd)
    db.commit()

    r = _make_resume(db, "李四")
    r.library = "候选人库"
    db.commit()

    matching_api._promote_library(r, "人才库", None)
    assert r.library == "候选人库"
