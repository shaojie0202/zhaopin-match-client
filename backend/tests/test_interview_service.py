"""复试提纲单测（V2.7）

覆盖：疑点派生、阻断项识别、问题与验证项的生成、空数据兜底、编号连续。
直接复用 bars_service.compute 产出的真实判档结果，不依赖数据库与外部模型。
"""
import json
from types import SimpleNamespace

from app.services import bars_service, interview_service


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
        text="任职要求：本科及以上学历，3年以上ERP运维经验，精通Oracle、SQL Server等数据库，熟悉ERP系统原理。",
        tags=json.dumps(["ERP系统", "数据库管理"], ensure_ascii=False),
        min_education="本科", min_years=3, required_major=None,
        required_certificates=None, target_industry="制造业",
        salary_range="8-12K", work_location="南阳",
        weight_hard=20, weight_skill=35, weight_industry=15,
        weight_stability=10, weight_salary_location=20,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _guide(resume, jd, semantic=0.4):
    bars = bars_service.compute(jd, resume, semantic=semantic, engine="rule")
    return bars, interview_service.build_guide(resume, jd, bars)


def _titles(doubts):
    return " | ".join(d["title"] for d in doubts)


def test_hard_gate_failure_produces_blocking_verification():
    resume = _resume(education="大专", experience_years="1年", skills=json.dumps(["Office"]))
    jd = _jd()
    guide = _guide(resume, jd)[1]

    assert guide["counts"]["blocking"] >= 1
    assert guide["tone"] == "blocked"
    assert any(v["blocking"] for v in guide["verifications"])
    assert any("学历" in d["title"] for d in guide["doubts"])
    assert any(d["severity"] == "high" for d in guide["doubts"])


def test_missing_skills_yields_question_and_verification():
    resume = _resume(education="本科", experience_years="5年", skills=None, raw_text="")
    jd = _jd()
    guide = _guide(resume, jd)[1]

    assert any("未抽取到技能清单" in d["title"] for d in guide["doubts"])
    assert any("技能清单补全" == v["item"] for v in guide["verifications"])
    # 每个技能疑点都应至少带一问
    skill_d = [d for d in guide["doubts"] if d["dimension"] == "skill"]
    assert skill_d and any(skill_d[0]["id"] in q["doubts"] for q in guide["questions"])


def test_short_tenure_flags_stability():
    hist = json.dumps([
        {"company": "A", "years": "3个月"},
        {"company": "B", "years": "4个月"},
        {"company": "C", "years": "5个月"},
    ], ensure_ascii=False)
    resume = _resume(education="本科", experience_years="1年", company_history=hist,
                     skills=json.dumps(["ERP系统"]))
    guide = _guide(resume, _jd())[1]

    stab = [d for d in guide["doubts"] if d["dimension"] == "stability"]
    assert stab
    assert stab[0]["severity"] in ("high", "mid")
    assert "实习" in stab[0]["detail"] or "偏短" in stab[0]["title"]


def test_long_tenure_is_not_labelled_short():
    # 平均 2.5 年不应被说成"任职偏短"（此前按段数粗暴判定会误报）
    hist = json.dumps([{"company": c, "years": "2.5年"} for c in "ABCD"], ensure_ascii=False)
    resume = _resume(education="本科", experience_years="10年", company_history=hist,
                     skills=json.dumps(["ERP系统"]))
    guide = _guide(resume, _jd())[1]
    stab = [d for d in guide["doubts"] if d["dimension"] == "stability"]
    assert not stab or all("偏短" not in d["title"] for d in stab)


def test_salary_far_above_budget_is_high():
    resume = _resume(education="本科", experience_years="5年",
                     expected_salary="20-25K", skills=json.dumps(["ERP系统"]))
    guide = _guide(resume, _jd())[1]
    sal = [d for d in guide["doubts"] if d["dimension"] == "salary"]
    assert sal and sal[0]["severity"] == "high"
    assert any("调整空间" in q["question"] for q in guide["questions"])


def test_major_in_same_category_is_not_mismatch():
    # 软件工程 与 计算机/信息管理 同属计算机类，不应判成专业不对口
    assert bars_service.major_matches("计算机/信息管理", "软件工程") is True
    assert bars_service.major_matches("财务/会计/金融", "汉语言文字学") is False


def test_ids_are_sequential_and_linked():
    resume = _resume(education="大专", experience_years="1年",
                     expected_salary="20-25K", expected_location="北京",
                     company_history=json.dumps([{"company": "A", "years": "2个月"}],
                                                ensure_ascii=False),
                     skills=json.dumps(["Office"]))
    guide = _guide(resume, _jd())[1]

    assert [d["id"] for d in guide["doubts"]] == [f"D{i + 1}" for i in range(len(guide["doubts"]))]
    assert [q["id"] for q in guide["questions"]] == [f"Q{i + 1}" for i in range(len(guide["questions"]))]
    assert [v["id"] for v in guide["verifications"]] == [f"V{i + 1}" for i in range(len(guide["verifications"]))]
    doubt_ids = {d["id"] for d in guide["doubts"]}
    for q in guide["questions"]:
        assert set(q["doubts"]).issubset(doubt_ids)
    # 阻断项排在验证项最前
    if any(v["blocking"] for v in guide["verifications"]):
        assert guide["verifications"][0]["blocking"] is True


def test_empty_bars_returns_safe_shell():
    guide = interview_service.build_guide(_resume(), _jd(), None)
    assert guide["doubts"] == [] and guide["questions"] == []
    assert guide["counts"]["doubts"] == 0


def test_clean_candidate_reports_no_doubts():
    resume = _resume(
        education="本科", experience_years="6年", major="计算机科学与技术",
        industry="制造业", expected_salary="10-12K", expected_location="南阳",
        skills=json.dumps(["ERP系统", "SQL Server", "Oracle"], ensure_ascii=False),
        raw_text="6年制造业ERP运维经验，精通Oracle、SQL Server，负责过用友U8系统上线与月结。",
        company_history=json.dumps([{"company": "A", "years": "6年"}], ensure_ascii=False),
    )
    guide = _guide(resume, _jd(), semantic=0.62)[1]
    assert guide["tone"] in ("clear", "normal")
    assert guide["counts"]["blocking"] == 0


# ---------------------------------------------------------------------------
# 关键面试点（V2.7）：岗位 JD × 简历原文 交叉提取
# ---------------------------------------------------------------------------
def _kp_resume(**kw):
    base = dict(
        education="本科", experience_years="6年", major="计算机科学与技术",
        industry="制造业", expected_salary="10-12K", expected_location="南阳",
        skills=json.dumps(["ERP系统", "SQL Server", "Oracle"], ensure_ascii=False),
        raw_text=(
            "工作经历\n华润医药 系统运维工程师\n2021.07 - 2026.04\n"
            "负责ERP、LMIS系统故障处理与权限管理，完成MySQL数据备份与账号授权。\n"
            "项目经历\n药品零售ERP系统\n2025.01 - 2025.06\n"
            "项目描述：独立完成采购与库存模块上线，覆盖80家门店，月结时间缩短30%。\n"
            "自我评价\n沟通配合意识强，长期对接业务部门推进系统上线。"
        ),
        company_history=json.dumps([{"company": "华润医药", "years": "4年9个月"}],
                                   ensure_ascii=False),
    )
    base.update(kw)
    return _resume(**base)


def test_keypoints_cross_reference_jd_and_resume():
    g = _guide(_kp_resume(), _jd())[1]
    kps = g["keypoints"]
    assert kps, "岗位与简历都有内容时应提取出关键面试点"
    raw = _kp_resume().raw_text.replace("\n", "")
    for k in kps:
        assert k["id"].startswith("K")
        assert k["title"] and k["ask"] and k["good"] and k["risk"]
        assert k["kind"] in ("core", "gap", "achievement", "project", "soft", "bonus")
        assert 1 <= len(k["probe"]) <= 3
        if k["resume_basis"]:
            # 引用必须是简历原文真实存在的片段，杜绝编造
            assert k["resume_basis"].rstrip("…")[:40] in raw, k["resume_basis"]


def test_keypoint_ids_seq_and_priority_sorted():
    g = _guide(_kp_resume(), _jd())[1]
    kps = g["keypoints"]
    assert [k["id"] for k in kps] == [f"K{i + 1}" for i in range(len(kps))]
    assert [k["priority"] for k in kps] == sorted(k["priority"] for k in kps)
    assert g["counts"]["keypoints"] == len(kps)


def test_requirement_gap_when_resume_never_mentions_it():
    # 简历只做办公行政，JD 却要数据库：应出「要求空白」点，而不是硬凑证据
    resume = _resume(education="本科", experience_years="6年", skills=json.dumps(["Office"]),
                     raw_text="工作经历\n某公司 行政专员\n2020.01 - 2025.01\n"
                              "负责会议安排、办公用品采购与来访接待。")
    g = _guide(resume, _jd())[1]
    gaps = [k for k in g["keypoints"] if k["gap"]]
    assert gaps, "简历无对应经历时应标记要求空白"
    assert all(not k["resume_basis"] for k in gaps)
    assert any(k["kind"] == "gap" for k in gaps)


def test_keypoints_empty_without_jd():
    resume = _kp_resume()
    bars = bars_service.compute(_jd(), resume, semantic=0.5, engine="rule")
    g = interview_service.build_guide(resume, None, bars)
    assert g["keypoints"] == []
    assert g["counts"]["keypoints"] == 0


def test_keypoints_never_exceed_reasonable_count():
    # 面试提纲要能当场用完，条目数应收敛
    g = _guide(_kp_resume(), _jd())[1]
    assert len(g["keypoints"]) <= 8
