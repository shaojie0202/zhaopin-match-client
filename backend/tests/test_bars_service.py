"""BARS 判档引擎单测（V2.6）

覆盖：行为锚点判档、年限解析修复、技能双向覆盖、硬门槛一票否决边界、置信度信号。
不依赖数据库与外部模型。
"""
import json
from types import SimpleNamespace

from app.services import bars_service, scoring_service


def _resume(**kw):
    base = dict(
        id=1, file_name="a.pdf", name="测试", raw_text="", skills=None,
        education=None, experience_years=None, major=None, industry=None,
        expected_salary=None, expected_location=None, company_history=None,
        certificates=None, match_score=None, grade=None, score_jd_id=None, jd_id=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _jd(**kw):
    base = dict(
        id=1, title="ERP运维工程师",
        text="任职要求：本科及以上学历，2年以上ERP运维经验，精通Oracle、SQL Server等数据库，熟悉ERP系统原理。",
        tags=json.dumps(["ERP系统", "数据库管理", "运维经验"], ensure_ascii=False),
        min_education="本科", min_years=2, required_major=None,
        required_certificates=None, target_industry="制造业",
        salary_range="8-12K", work_location="南阳",
        weight_hard=20, weight_skill=35, weight_industry=15,
        weight_stability=10, weight_salary_location=20,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_parse_years_handles_year_plus_month():
    # 修复前 "2年1个月" 被当成 1/12 年，稳定性维度整体误判
    assert scoring_service.parse_years("2年1个月") == 2.08
    assert scoring_service.parse_years("1年7个月") == 1.58
    assert scoring_service.parse_years("4个月") == 0.33
    assert scoring_service.parse_years("15年") == 15


def test_skill_coverage_is_two_sided():
    jd = _jd()
    cov = bars_service.skill_coverage(
        jd.text, ["sqlserver数据库", ".NET"], "熟悉 SQL Server 部署与运维", jd.tags
    )
    # 简历侧原样字符串命中率低，但岗位侧要求应被满足
    assert cov["req_side"] is not None and cov["req_side"] > 0
    assert cov["coverage"] > 0


def test_bars_compute_produces_levels_and_confidence():
    resume = _resume(
        education="本科", experience_years=6, major="计算机科学与技术",
        industry="制造业", skills=json.dumps(["ERP实施", "SQL Server", "系统运维"]),
        expected_salary="8-12K", expected_location="南阳",
        company_history=json.dumps([{"company": "A", "title": "运维", "years": "3年"},
                                    {"company": "B", "title": "运维", "years": "3年"}]),
    )
    result = bars_service.compute(_jd(), resume, semantic=0.7, engine="rule")
    assert result["grade"] in ("S", "A", "B", "C")
    assert len(result["dimensions"]) == 5
    assert set(result["dimensions"]).issubset(set(bars_service.DIMENSIONS))
    for d in result["dimensions"].values():
        assert d["level"] in ("L3", "L2", "L1", "L0", "NA")
        assert d["score"] in (100.0, 80.0, 60.0, 35.0, 70.0)
    assert 0 <= result["confidence"] <= 100
    assert result["level_summary"].count("/") == 4
    assert result["score"] == round(
        sum(d["score"] * d["weight"] / 100 for d in result["dimensions"].values()), 1
    )


def test_hard_gate_veto_only_on_certain_failure():
    # 学历明确不达标 → 否决
    vetoed = bars_service.hard_gate(_resume(education="大专", experience_years=5), _jd())
    assert vetoed["veto"] is True
    assert "学历" in vetoed["misses"][0]

    # 学历未写明 → 不否决，只记不确定
    unknown = bars_service.hard_gate(_resume(education=None, experience_years=5), _jd())
    assert unknown["veto"] is False
    assert unknown["certain"] is False

    # 年限由履历推算且不足 → 不否决（避免解析偏差误杀）
    inferred = bars_service.hard_gate(_resume(
        education="本科",
        company_history=json.dumps([{"company": "A", "years": "5个月"}]),
    ), _jd())
    assert inferred["veto"] is False


def test_veto_caps_grade_below_b():
    resume = _resume(
        education="大专", experience_years=10, major="计算机",
        industry="制造业", skills=json.dumps(["ERP实施", "SQL Server"]),
        expected_salary="8-12K", expected_location="南阳",
        company_history=json.dumps([{"company": "A", "years": "5年"}]),
    )
    result = bars_service.compute(_jd(), resume, semantic=0.8, engine="rule")
    assert result["hard_gate"]["veto"] is True
    assert result["grade"] == "C"
    assert result["score"] < 60
    assert result["needs_review"] is True


def test_grade_capped_by_level_matrix():
    # 行业 L3 拉高总分，但只有一个 L3 → 不能判 S
    resume = _resume(
        education="大专", experience_years=17, industry="互联网/制造业",
        skills=json.dumps(["ERP实施", "系统运维"]), expected_salary="5-9K",
        company_history=json.dumps([{"company": "A", "years": "3年"}]),
    )
    result = bars_service.compute(_jd(min_education="大专", min_years=1), resume,
                                 semantic=0.62, engine="rule")
    l3 = sum(1 for d in result["dimensions"].values() if d["level"] == "L3")
    if l3 < 2:
        assert result["grade"] != "S"


def test_missing_dimensions_force_low_grade():
    result = bars_service.compute(_jd(), _resume(), semantic=0.5, engine="rule")
    assert len(result["missing_dims"]) >= 3
    assert result["grade"] == "C"
    assert result["needs_review"] is True


def test_anchor_card_shape():
    card = bars_service.anchor_card()
    assert card["card_version"] == bars_service.CARD_VERSION
    assert len(card["dimensions"]) == 5
    for d in card["dimensions"]:
        assert [lv["level"] for lv in d["levels"]] == ["L3", "L2", "L1", "L0"]
    assert card["levels"][0]["score"] == 100.0
