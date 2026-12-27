"""V2.0 五维加权打分器单元测试"""
import pytest
from app.services import scoring_service as s


class FakeResume:
    def __init__(self, **kw):
        defaults = dict(
            education="本科", experience_years=3, major="计算机",
            certificates='["PMP"]', skills='["Python","Django"]',
            industry="互联网", expected_salary="15-20K", expected_location="北京",
            company_history='[{"company":"A","years":"4年"}]',
            age=28, gender="男",
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


class FakeJD:
    def __init__(self, **kw):
        defaults = dict(
            min_education="本科", min_years=2, required_major="计算机",
            required_certificates='["PMP"]', target_industry="互联网",
            salary_range="15-25K", work_location="北京",
            weight_hard=20, weight_skill=35, weight_industry=15,
            weight_stability=10, weight_salary_location=20,
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


def test_perfect_match_scores_high():
    """完全匹配应得高分"""
    r = FakeResume()
    j = FakeJD()
    result = s.score_resume("Python Django 后端", r, j, semantic=0.9)
    assert result["score"] >= 90
    assert set(result["dimensions"].keys()) == {
        "hard", "skill", "industry", "stability", "salary_location"
    }
    assert all(d["label"] for d in result["dimensions"].values())


def test_missing_dimensions_use_neutral_score():
    """缺失维度应给60分中性值并标记missing"""
    r = FakeResume(industry=None, expected_salary=None,
                   expected_location=None, company_history=None, skills="[]")
    j = FakeJD()
    result = s.score_resume("Python", r, j, semantic=0.5)
    dims = result["dimensions"]
    assert dims["industry"]["score"] == 60.0 and dims["industry"]["missing"]
    assert dims["stability"]["score"] == 60.0 and dims["stability"]["missing"]
    assert dims["skill"]["missing"] is True


def test_weights_normalized():
    """权重应归一化到合计100"""
    j = FakeJD(weight_hard=50, weight_skill=50, weight_industry=0,
               weight_stability=0, weight_salary_location=0)
    w = s.get_weights(j)
    assert abs(sum(w.values()) - 100) < 0.1
    assert w["hard"] == 50.0 and w["skill"] == 50.0
    assert w["industry"] == 0.0


def test_low_education_penalized():
    """学历不足应扣分"""
    r = FakeResume(education="大专")
    j = FakeJD(min_education="硕士")
    hard = s.score_hard(r, j)
    assert hard["score"] < 100
    assert "学历不足" in hard["reason"]


def test_age_gender_not_in_scoring():
    """年龄性别不得出现在打分理由中（合规红线）"""
    r = FakeResume(age=45, gender="女")
    j = FakeJD()
    result = s.score_resume("Python", r, j, semantic=0.8)
    all_reasons = " ".join(d["reason"] for d in result["dimensions"].values())
    assert "年龄" not in all_reasons
    assert "性别" not in all_reasons


def test_salary_mismatch_detected():
    """薪资期望明显偏高应识别"""
    r = FakeResume(expected_salary="40-50K")
    j = FakeJD(salary_range="15-20K")
    dim = s.score_salary_location(r, j)
    assert "期望偏高" in dim["reason"]


def test_parse_years_various_formats():
    """年数解析支持多种格式"""
    assert s.parse_years("3年") == 3.0
    assert s.parse_years("18个月") == 1.5
    assert s.parse_years(5) == 5.0
    assert s.parse_years(None) == -1.0


def test_parse_salary_range():
    """薪资区间解析"""
    assert s.parse_salary_range("15-20K") == (15.0, 20.0)
    assert s.parse_salary_range("1.5-2万") == (15.0, 20.0)
    assert s.parse_salary_range(None) is None
