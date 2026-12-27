"""月度招聘报告单测（V2.9）

覆盖：月份解析与边界、漏斗口径、分级统计、岗位缺口、渠道汇总、面试统计、
模型正文分节解析、喂模型的事实清单。
全部走纯函数，不连数据库、不调模型。
"""
import json
from types import SimpleNamespace

from app.services import report_service as rs


def _r(**kw):
    base = dict(
        id=1, name="张三", library="候选人库", grade="A", match_score=80,
        parse_status="success", jd_id=1, source_channel="批量导入",
        bars_confidence=80, bars_veto=0, created_at=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _jd(**kw):
    base = dict(id=1, title="ERP运维工程师", headcount=1, created_at=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _iv(**kw):
    base = dict(id=1, resume_id=1, jd_id=1, round="初试", status="已安排",
                result=None, scheduled_at=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# 时间口径
# ---------------------------------------------------------------------------
def test_parse_month_valid_and_fallback():
    assert rs.parse_month("2026-12") == (2026, 12)
    assert rs.parse_month("2026-03") == (2026, 3)
    # 非法值退回本月，不抛异常
    y, m = rs.parse_month("bad")
    assert 1 <= m <= 12
    y, m = rs.parse_month(None)
    assert 1 <= m <= 12


def test_month_bounds_rolls_over_year():
    s, e = rs.month_bounds(2026, 12)
    assert (s.year, s.month, s.day) == (2026, 12, 1)
    assert (e.year, e.month, e.day) == (2027, 1, 1)
    s, e = rs.month_bounds(2026, 6)
    assert (e.month, e.day) == (7, 1)


def test_prev_month_wraps_january():
    assert rs.prev_month(2026, 1) == (2025, 12)
    assert rs.prev_month(2026, 12) == (2026, 11)


# ---------------------------------------------------------------------------
# 漏斗 / 分级
# ---------------------------------------------------------------------------
def test_funnel_excludes_duplicates_and_counts_invited():
    rows = [
        _r(id=1, grade="S", library="候选人库"),
        _r(id=2, grade="A", library="候选人库"),
        _r(id=3, grade="B", library="人才库"),
        _r(id=4, grade="C", library="重复丢弃"),
        _r(id=5, grade=None, library="人才库", match_score=None),
    ]
    f = rs._funnel(rows, {2})
    got = {x["stage"]: x["count"] for x in f}
    assert got["新增简历"] == 5
    assert got["去重后有效"] == 4          # 去掉重复丢弃
    assert got["已判档"] == 3              # 未判档的 5 不算
    assert got["进入候选人库"] == 2
    assert got["已安排面试"] == 1          # 只有 id=2
    assert f[0]["convert"] == 100.0


def test_grades_distribution_and_confidence():
    rows = [
        _r(grade="S", match_score=92, bars_confidence=90),
        _r(grade="A", match_score=80, bars_confidence=80),
        _r(grade="B", match_score=70, bars_confidence=70),
        _r(grade="C", match_score=50, bars_confidence=60),
    ]
    g = rs._grades(rows)
    assert g["graded"] == 4
    assert g["s_plus_a"] == 2
    assert {d["grade"]: d["count"] for d in g["dist"]} == {"S": 1, "A": 1, "B": 1, "C": 1}
    assert g["avg_score"] == 73.0
    assert g["median_score"] == 75.0
    assert g["best_score"] == 92
    assert g["a_ratio"] == 50.0
    assert g["c_ratio"] == 25.0


def test_grades_skip_duplicates():
    rows = [_r(id=1, grade="C", library="重复丢弃"), _r(id=2, grade="A")]
    g = rs._grades(rows)
    assert g["graded"] == 1


# ---------------------------------------------------------------------------
# 岗位缺口
# ---------------------------------------------------------------------------
def test_position_gap_uses_a_plus_only():
    jds = [_jd(id=1, title="ERP运维工程师", headcount=2)]
    rows = [
        _r(id=1, jd_id=1, grade="S"),
        _r(id=2, jd_id=1, grade="B"),
        _r(id=3, jd_id=1, grade="B"),
    ]
    p = rs._positions(jds, rows, [])[0]
    assert p["resumes"] == 3
    assert p["a_plus"] == 1
    assert p["gap"] == 1                 # B 级不计入满足度
    assert p["status"] == "缺口"


def test_position_zero_resume_marks_status():
    p = rs._positions([_jd(headcount=1)], [], [])[0]
    assert p["resumes"] == 0
    assert p["status"] == "无候选"
    assert p["gap"] == 1


def test_position_satisfied_when_a_plus_meets_headcount():
    p = rs._positions([_jd(headcount=1)], [_r(grade="A")], [])[0]
    assert p["gap"] == 0
    assert p["status"] == "已满足"


# ---------------------------------------------------------------------------
# 渠道 / 面试
# ---------------------------------------------------------------------------
def test_channels_grouped_with_unknown_bucket():
    rows = [
        _r(id=1, source_channel="批量导入", grade="A", match_score=80),
        _r(id=2, source_channel=None, grade="B", match_score=70),
        _r(id=3, source_channel="  ", grade="B", match_score=60),
    ]
    ch = rs._channels(rows)
    names = {c["channel"]: c for c in ch}
    assert "未标注" in names
    assert names["未标注"]["count"] == 2
    assert names["批量导入"]["a_plus"] == 1
    assert names["批量导入"]["share"] == 33.3


def test_interviews_round_status_and_pass_rate():
    ivs = [
        _iv(id=1, round="初试", status="已完成", result="通过"),
        _iv(id=2, round="初试", status="已完成", result="不通过"),
        _iv(id=3, round="复试", status="已安排", result=None),
    ]
    s = rs._interviews(ivs)
    assert s["total"] == 3
    assert {b["name"]: b["count"] for b in s["by_round"]} == {"初试": 2, "复试": 1}
    assert s["results"]["通过"] == 1
    assert s["pass_rate"] == 50.0


def test_interviews_empty_pass_rate_none():
    s = rs._interviews([])
    assert s["total"] == 0
    assert s["pass_rate"] is None


# ---------------------------------------------------------------------------
# 模型正文解析
# ---------------------------------------------------------------------------
def test_split_sections_by_heading():
    text = "## 本月概览\n这是概览。\n\n## 风险与问题\n有 2 个风险。"
    secs = rs.split_sections(text)
    assert [s["title"] for s in secs] == ["本月概览", "风险与问题"]
    assert secs[1]["body"] == "有 2 个风险。"


def test_split_sections_reorders_and_normalizes_titles():
    # 模型偶尔调换顺序或给节名加料
    text = "## 下月行动建议\n先约面。\n\n## 一、本月概览\n本月 17 份。"
    secs = rs.split_sections(text)
    assert [s["title"] for s in secs] == ["本月概览", "下月行动建议"]


def test_split_sections_strips_code_fence():
    text = "```markdown\n## 本月概览\n内容。\n```"
    secs = rs.split_sections(text)
    assert len(secs) == 1
    assert "```" not in secs[0]["body"]


def test_split_sections_falls_back_when_no_heading():
    secs = rs.split_sections("模型直接给了一段话，没有分节。")
    assert len(secs) == 1
    assert secs[0]["title"] == rs.SECTION_TITLES[0]


def test_split_sections_empty():
    assert rs.split_sections("") == []


# ---------------------------------------------------------------------------
# 事实清单（喂模型）
# ---------------------------------------------------------------------------
def _sample_report():
    rows = [_r(id=1, grade="S", match_score=92), _r(id=2, grade="B", match_score=70)]
    jds = [_jd(id=1, title="ERP运维工程师", headcount=1)]
    grades = rs._grades(rows)
    return {
        "period": {"year": 2026, "month": 12, "label": "2026年12月", "value": "2026-12"},
        "kpi": {"resumes_new": 2, "resumes_valid": 2, "duplicates": 0, "dup_rate": 0.0,
                "parse_failed": 0, "graded": 2, "s_plus_a": 1, "s_plus_a_not_invited": 1,
                "to_candidate_lib": 2, "to_talent_lib": 0, "positions_active": 1,
                "positions_new": 1, "headcount_total": 1, "interviews": 0},
        "funnel": rs._funnel(rows, set()),
        "grades": grades,
        "positions": rs._positions(jds, rows, []),
        "channels": rs._channels(rows),
        "interviews": rs._interviews([]),
        "mom": {"month": "2026-11", "has_data": False,
                "resumes_new": {"cur": 2, "prev": 0, "delta": None},
                "resumes_valid": {"cur": 2, "prev": 0, "delta": None},
                "s_plus_a": {"cur": 1, "prev": 0, "delta": None},
                "interviews": {"cur": 0, "prev": 0, "delta": None}},
        "findings": [{"level": "risk", "title": "1 名 S/A 级候选人本月未安排面试",
                      "detail": "放着不约会流失", "suggestion": "本周排面"}],
    }


def test_facts_digest_carries_numbers_and_no_raw_resume():
    d = rs.facts_digest(_sample_report())
    assert "2026年12月" in d
    assert "新增简历 2 份" in d
    assert "ERP运维工程师" in d
    assert "上月无数据" in d
    # 事实清单只放统计，不放简历原文
    assert "raw_text" not in d


def test_prompt_contains_section_contract_and_totals():
    p = rs.build_prompt(_sample_report())
    for t in rs.SECTION_TITLES:
        assert f"## {t}" in p
    assert "合计" in p
    assert "禁止编造" in p
