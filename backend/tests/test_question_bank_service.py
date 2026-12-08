"""岗位面试题库单测（V2.11）

重点不是「能生成」，而是三件事：
1) 没有模型也必须要有一套能用的题（规则骨架必须自洽）；
2) 模型输出的两种坏格式（裸数组 / 代码块）都要能解析，解析不了也不能崩；
3) 题量不够时通用题（动机、情景）不能被 JD 专项题挤掉。
"""
import json
from types import SimpleNamespace

from app.services import question_bank_service as qbs

JD_TEXT = """岗位职责：
1. 负责用友 U8 财务系统日常运维；
2. 负责 SQL Server 数据库备份、还原、查询、权限管理；
3. 检查接口同步，提取业务报表。

任职要求：
1. 1 年以上 ERP 运维经验，优秀应届可放宽；
2. 熟悉 SQL Server，能写多表查询、备份还原；
3. 了解用友 U8 供应链/财务模块优先。
"""


def _jd(**kw):
    base = dict(
        id=7, title="ERP运维工程师", text=JD_TEXT,
        tags=json.dumps(["ERP", "SQL Server"], ensure_ascii=False),
        target_industry="制造业", work_location="南阳", salary_range="8-12K",
        min_education="本科", min_years=1, required_major=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_plan_produces_structured_skeleton():
    sk = qbs.plan(_jd())
    assert len(sk) >= 4
    for s in sk:
        assert s["category"] in qbs.CATEGORIES
        assert s["question"] and len(s["question"]) > 12
        assert s["jd_basis"]


def test_plan_keeps_motivation_and_scenario():
    """通用两题必须存在且标记 generic，供题量分配时保留"""
    sk = qbs.plan(_jd())
    generic = [s for s in sk if s.get("generic")]
    assert {s["category"] for s in generic} == {"动机稳定", "情景应变"}


def test_plan_strips_leading_verb_in_quoted_clause():
    """引 JD 原文时不能出现「负责负责…」，开头动作词要去掉"""
    sk = qbs.plan(_jd())
    text = " ".join(s["question"] for s in sk)
    assert "负责负责" not in text
    assert "「用友 U8 财务系统日常运维」" in text


def test_rule_generate_without_llm():
    items, engine, note = qbs.generate(_jd(), use_llm=False, count=6)
    assert engine == "rule" and note is None
    assert len(items) == 6
    for it in items:
        assert it["ref_answer"]["key_points"]
        assert len(it["rubric"]) == 3
        assert [r["score"] for r in it["rubric"]] == [5, 3, 1]


def test_count_reserves_generic_questions():
    """题量 ≥6 时保留动机与情景题；题量 4 时全部给 JD 专项题"""
    items, _, _ = qbs.generate(_jd(), use_llm=False, count=6)
    cats = {it["category"] for it in items}
    assert "动机稳定" in cats and "情景应变" in cats

    small, _, _ = qbs.generate(_jd(), use_llm=False, count=4)
    assert {it["category"] for it in small} <= {"职责落地", "专业深度", "加分项"}


def test_parse_accepts_bare_array():
    """7B 模型经常只给一个裸数组，不包 {"questions": [...]}"""
    raw = json.dumps([{
        "category": "专业深度", "difficulty": "进阶", "question": "请讲一次您独立处理数据库故障的经历？",
        "focus": "故障定位", "jd_basis": "熟悉 SQL Server",
        "ref_answer": {"key_points": ["能说出定位顺序"], "sample": "先看日志再复现"},
        "rubric": [{"level": "优秀", "score": 5, "desc": "讲清定位顺序"},
                   {"level": "合格", "score": 3, "desc": "大致描述"}],
        "probe": ["是您本人处理的吗"],
    }], ensure_ascii=False)
    items = qbs._parse_questions(raw)
    assert len(items) == 1
    assert items[0]["category"] == "专业深度"
    # 模型只给了两档，缺的「不合格」用默认行为锚点补齐
    assert [r["level"] for r in items[0]["rubric"]] == ["优秀", "合格", "不合格"]


def test_parse_accepts_fenced_json_and_falls_back():
    wrapped = "```json\n{\"questions\": [{\"question\": \"请说明您在权限管理上的具体做法与一次失误\", \"category\": \"专业深度\"}]}\n```"
    assert len(qbs._parse_questions(wrapped)) == 1
    assert qbs._parse_questions("模型胡言乱语，没有 JSON") == []


def test_parse_drops_too_short_question():
    assert qbs._parse_questions('{"questions":[{"question":"问？"}]}') == []


def test_fallback_item_never_empty_answer():
    sk = qbs.plan(_jd())[0]
    it = qbs._fallback_item(sk, _jd())
    assert it["ref_answer"]["key_points"]
    assert all(r["desc"] for r in it["rubric"])


class _FakeLLM:
    """模拟模型：第一批返回裸数组，第二批直接抛错——验证「单批失败不拖垮整份题库」"""

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, timeout=180):
        self.calls += 1
        if self.calls == 1:
            return json.dumps([{
                "category": "职责落地", "difficulty": "进阶",
                "question": "请讲一次您主导 ERP 上线支持的完整经历：先做什么、卡在哪、怎么收尾？",
                "focus": "上线支持", "jd_basis": "负责用友 U8 财务系统日常运维",
                "ref_answer": {"key_points": ["上线前检查", "上线中处理"], "sample": ""},
                "rubric": [{"level": "优秀", "score": 5, "desc": "能讲清卡点与处置"},
                           {"level": "合格", "score": 3, "desc": "能讲清流程"},
                           {"level": "不合格", "score": 1, "desc": "只说参与"}],
                "probe": ["哪一步是您独立做的"],
            }], ensure_ascii=False)
        raise RuntimeError("模型超时")


def test_partial_llm_failure_degrades_to_hybrid():
    fake = _FakeLLM()
    items, engine, note = qbs.generate(_jd(), use_llm=True, count=6, llm=fake)
    assert engine == "hybrid"
    assert len(items) == 6
    assert "批模型调用失败" in note
    # 模型给的那题保留下来，没退化成全规则
    assert any("主导 ERP 上线" in it["question"] for it in items)


def test_generate_with_dead_llm_falls_back_to_rule():
    class _Dead:
        def generate(self, prompt, timeout=180):
            raise RuntimeError("no model")

    items, engine, note = qbs.generate(_jd(), use_llm=True, count=6, llm=_Dead())
    assert engine == "rule"
    assert len(items) == 6
    assert "批模型调用失败" in note or "规则" in note


class _CountingLLM:
    """每次调用都返回一整批（4 题），用于验证批间进度回调与取消"""

    NAMES = ["盘点库存差异", "处理接口同步失败", "写多表查询报表", "做数据库备份演练",
             "梳理权限矩阵", "培训业务用户", "核对往来对账", "处理月结卡点"]

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, timeout=180):
        self.calls += 1
        base = (self.calls - 1) * 4
        items = []
        for i in range(4):
            q = self.NAMES[(base + i) % len(self.NAMES)] + f"（第{base + i + 1}题）"
            items.append({
                "category": "职责落地", "difficulty": "进阶",
                "question": f"请讲一次您{q}的完整经历：目标、动作、结果分别是什么？",
                "focus": q, "jd_basis": "负责用友 U8 财务系统日常运维",
                "ref_answer": {"key_points": ["明确目标", "本人动作", "结果验证"], "sample": ""},
                "rubric": [{"level": "优秀", "score": 5, "desc": "讲全目标动作结果"},
                           {"level": "合格", "score": 3, "desc": "能讲清动作"},
                           {"level": "不合格", "score": 1, "desc": "只说参与"}],
                "probe": ["哪一步是您独立做的"],
            })
        return json.dumps(items, ensure_ascii=False)
def test_generate_reports_progress_per_batch():
    seen = []
    items, engine, note = qbs.generate(
        _jd(), use_llm=True, count=8, llm=_CountingLLM(),
        on_progress=lambda done, total, msg: seen.append((done, total)),
    )
    assert len(items) == 8
    # 8 题按 4 题一批，应有两次进度回调，且 done 递增到最后一批
    assert seen == [(4, 8), (8, 8)]
    assert note is None or "规则" not in note


def test_cancel_stops_between_batches_and_keeps_partial():
    """取消发生在批间：已出的题保留，不再继续要后面的批次"""
    fake = _CountingLLM()
    items, engine, note = qbs.generate(
        _jd(), use_llm=True, count=8, llm=fake, should_stop=lambda: fake.calls >= 1,
    )
    assert len(items) == 4          # 只留下第一批
    assert len(items) < 8
    assert "已取消" in note
    assert fake.calls == 1          # 第二批根本没发出去


def test_cancel_after_last_batch_is_reported_honestly():
    """取消恰好落在最后一批执行期间：结果完整，措辞不能还写「保留已生成的 4 题」"""
    fake = _CountingLLM()
    items, engine, note = qbs.generate(
        _jd(), use_llm=True, count=4, llm=fake, should_stop=lambda: fake.calls >= 1,
    )
    assert len(items) == 4
    assert "均已保留" in note


def test_progress_callback_on_rule_engine():
    seen = []
    items, engine, note = qbs.generate(
        _jd(), use_llm=False, count=6,
        on_progress=lambda done, total, msg: seen.append((done, total)),
    )
    assert engine == "rule" and len(items) == 6
    assert seen and seen[0][0] == seen[0][1] == 6
