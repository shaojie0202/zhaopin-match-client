"""扣分项与正文哈希单测（V2.11）

两条底线：
1) 扣分项必须是「分数损失的反推」，不能另造一套数字——各维度失分之和要能和总分对上；
2) 正文哈希要抓「同一份简历换站重下」（页眉不同、正文一样），又不能误伤真不同的简历。
"""
import json
from types import SimpleNamespace

from app.services import bars_service, dedupe_service
from app.utils.text import content_hash

RESUME_TEXT = """个人简历
姓名：张三
电话：138 0013 8000
工作经历
2019.07 - 2021.06  某某制造有限公司  ERP运维工程师
负责用友 U8 财务系统日常运维，处理用户权限与单据异常。
"""


def _resume(**kw):
    base = dict(
        id=1, file_name="a.pdf", name="张三", raw_text="", skills=json.dumps(["ERP"]),
        education="本科", experience_years=2, major="计算机", industry="制造业",
        expected_salary="9-11K", expected_location="南阳",
        company_history=json.dumps([{"company": "A", "title": "运维", "years": "2年"}]),
        certificates=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _jd(**kw):
    base = dict(
        id=1, title="ERP运维工程师",
        text="任职要求：本科及以上学历，2年以上ERP运维经验，精通Oracle、SQL Server等数据库。",
        tags=json.dumps(["ERP", "SQL Server"]),
        min_education="本科", min_years=2, required_major="计算机",
        required_certificates=None, target_industry="制造业",
        salary_range="8-12K", work_location="南阳",
        weight_hard=20, weight_skill=35, weight_industry=15,
        weight_stability=10, weight_salary_location=20,
    )
    base.update(kw)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# 扣分项
# ---------------------------------------------------------------------------
def test_deductions_exist_and_explain_loss():
    r = bars_service.compute(_jd(), _resume(raw_text=RESUME_TEXT), semantic=0.4)
    ded = r["deductions"]
    assert ded["count"] >= 1
    for item in ded["items"]:
        assert item["reason"], "每条扣分项都必须说清为什么扣"
        assert item["kind"] in ("dim", "cap")


def test_deductions_sum_matches_score():
    """各维度失分之和 + 实际得分 = 100，说明扣分项是反推出来的，不是另算一套"""
    r = bars_service.compute(_jd(), _resume(raw_text=RESUME_TEXT), semantic=0.4)
    ded = r["deductions"]
    assert abs((ded["dim_lost_total"] + ded["score"]) - 100.0) <= 1.0


def test_each_deduction_points_at_real_dimension():
    r = bars_service.compute(_jd(), _resume(raw_text=RESUME_TEXT), semantic=0.4)
    dims = r["dimensions"]
    for item in r["deductions"]["items"]:
        if item["kind"] != "dim":
            continue
        d = dims[item["dimension"]]
        expect = round((100 - d["score"]) * d["weight"] / 100, 1)
        assert abs(item["lost_points"] - expect) <= 0.1


def test_hard_gate_veto_adds_cap_row():
    """学历不达标：既要看到硬门槛封顶说明，也要看到对应维度的失分"""
    r = bars_service.compute(
        _jd(min_education="硕士"), _resume(education="大专", raw_text=RESUME_TEXT), semantic=0.5
    )
    assert r["hard_gate"]["veto"] is True
    codes = {i["code"] for i in r["deductions"]["items"]}
    assert "gate_veto" in codes
    cap = next(i for i in r["deductions"]["items"] if i["code"] == "gate_veto")
    assert cap["kind"] == "cap" and cap["lost_points"] == 0
    assert "学历" in cap["reason"]


def test_no_deduction_when_dimension_at_full_marks():
    """满分维度不该出现在扣分项里（否则等于把所有维度都列一遍）"""
    r = bars_service.compute(_jd(), _resume(raw_text=RESUME_TEXT), semantic=1.0)
    for item in r["deductions"]["items"]:
        if item["kind"] == "dim":
            assert item["lost_points"] >= bars_service.DEDUCTION_MIN_SHOW


# ---------------------------------------------------------------------------
# 正文哈希
# ---------------------------------------------------------------------------
ZHAOPIN_HEAD = "扫码获取最新联系方式\n支持: 微信 智联App\n简历下载于：2026年09月13日\n点击此处在电脑端查看简历\n"
BOSS_HEAD = "本简历由BOSS直聘提供\n简历编号：abc123\n打印时间：2026-09-14\n"


def test_same_resume_different_site_same_hash():
    """同一个人从智联和 BOSS 各下一份：页眉不同、正文相同 → 必须认成同一份"""
    a = content_hash(ZHAOPIN_HEAD + RESUME_TEXT)
    b = content_hash(BOSS_HEAD + RESUME_TEXT.replace("\n", "\r\n"))
    assert a and a == b


def test_double_char_defect_normalized():
    """智联部分 PDF 有双字重复缺陷（整段每个字都渲染成两遍），还原后哈希应与正常文本一致

    注意 undo_double_char 是保守的：只有成对重复占比明显偏高才启用，
    所以这里按真实缺陷的样子把正文整段翻倍，而不是只改一个姓名。
    """
    def dupe(s):
        return "".join(c * 2 for c in s)

    broken = ZHAOPIN_HEAD + dupe(RESUME_TEXT)
    assert content_hash(broken) == content_hash(ZHAOPIN_HEAD + RESUME_TEXT)


def test_normal_text_not_mangled_by_double_char_repair():
    """正常文本里偶发的叠字（「欧阳娜娜」）不能被当成缺陷还原掉"""
    text = RESUME_TEXT + "\n姓名：欧阳娜娜\n"
    assert content_hash(text) != content_hash(text.replace("欧阳娜娜", "欧阳娜"))


def test_different_resume_different_hash():
    other = RESUME_TEXT.replace("ERP运维工程师", "财务主管").replace("2年", "6年")
    assert content_hash(ZHAOPIN_HEAD + RESUME_TEXT) != content_hash(ZHAOPIN_HEAD + other)


def test_empty_text_has_no_hash():
    assert content_hash("") == ""
    assert content_hash("   \n  ") == ""


# ---------------------------------------------------------------------------
# 去重接入
# ---------------------------------------------------------------------------
def test_exact_by_content_hash_even_when_file_hash_differs():
    h = content_hash(ZHAOPIN_HEAD + RESUME_TEXT)
    a = _resume(id=1, file_hash="file-a", content_hash=h, raw_text=RESUME_TEXT)
    b = _resume(id=2, file_hash="file-b", content_hash=h, raw_text=RESUME_TEXT)
    assert dedupe_service._is_exact(a, b) is True


def test_import_dedupe_catches_content_match_without_identity():
    """身份证号/姓名写法不同但正文一致：也要拦下来，match_field 标「正文一致」"""
    h = content_hash(RESUME_TEXT)
    new = _resume(id=9, name="张 三", phone=None, email=None,
                  content_hash=h, raw_text=RESUME_TEXT)
    old = _resume(id=3, name="张三丰", phone="13900000000", email="a@b.com",
                  content_hash=h, raw_text=RESUME_TEXT)
    hits = dedupe_service.match_against_library(new, [old])
    assert len(hits) == 1
    assert "正文一致" in hits[0]["matched_fields"]
    assert hits[0]["same_content"] is True


def test_analyze_group_reports_same_content():
    h = content_hash(RESUME_TEXT)
    a = _resume(id=1, content_hash=h, raw_text=RESUME_TEXT)
    b = _resume(id=2, content_hash=h, raw_text=RESUME_TEXT)
    analysis = dedupe_service.analyze_group([a, b])
    assert analysis["comparisons"][0]["same_content"] is True
    assert analysis["items"][0]["content_fp"]  # 指纹前 8 位给前端展示
