"""BARS 行为锚定等级评价引擎（V2.6）

真实落地链路（不再只是页面文案）：
    事实抽取（结构化字段 / 语义相似度）
      → 行为锚点判档（五维度 × L0–L3，本模块核心）
      → 档位分 × 维度权重 → 适配分 → S/A/B/C 分级

三种判档引擎：
    rule   纯规则判档：可批量、确定性强、离线可用
    llm    按评分卡逐维判档并引用简历原文证据
    hybrid 规则先判 + 对高潜候选人调 LLM 复核（默认）

置信度 = 档位一致性 50% + 证据覆盖度 30% + 硬门槛确定性 20%
硬门槛一票否决：仅当「学历 / 工作年限」有明确值且不达标时生效，数据缺失不否决（避免误杀）
"""
import json
import re
from typing import Dict, List, Optional

from app.utils.text import to_json_array
from app.services import scoring_service
from app.services import match_primitives
from app.services.match_primitives import (
    _SKILL_ALIAS, _ZH_SKILL_DICT, _SOFT_TERMS, _GENERIC_TERMS,
    _EN_STOPWORDS, _EN_COMPOUNDS, _TERM_SYNONYMS,
    _norm_skill, _alias_key, _term_hit,
    jd_requirements, skill_coverage,
    _MAJOR_GROUPS, major_group, major_matches,
    cert_matches_any,
)
from app.core.config import GRADE_S_SCORE, GRADE_A_SCORE, GRADE_B_SCORE

CARD_VERSION = "bars-v1"

# 档位分：档位分只由档位决定，不由连续分决定（这是 BARS 与"打分后贴标签"的本质区别）
LEVELS = ("L3", "L2", "L1", "L0")
LEVEL_SCORES = {"L3": 100.0, "L2": 80.0, "L1": 60.0, "L0": 35.0}
# 未判档（简历无相关证据）：按中性分计入，不奖不罚，但会拉低置信度并标记待复核
MISSING_SCORE = 70.0
NEUTRAL_LEVEL = "NA"

DIMENSIONS = ("hard", "skill", "industry", "stability", "salary_location")

# ---------------------------------------------------------------------------
# 评分卡：五维度 × L0–L3 行为锚点
# ---------------------------------------------------------------------------
ANCHORS = {
    "hard": {
        "label": "硬性条件",
        "question": "学历、年限、专业、证书是否满足岗位硬门槛",
        "levels": {
            "L3": "学历与年限双达标，专业对口，要求的证书齐全",
            "L2": "学历与年限双达标，专业或证书有一项不满足",
            "L1": "学历与年限仅一项达标，或另一项无法确认",
            "L0": "学历与年限均明确不达标",
        },
        "evidence_rule": "毕业证/学位、入职离职时间、专业名称、证书名称",
    },
    "skill": {
        "label": "技能匹配",
        "question": "岗位要求的核心技能，候选人是否有实操证据",
        "levels": {
            "L3": "核心技能覆盖≥60%（含同义/包含匹配），语义相似度≥0.55，有对应项目或工作产出",
            "L2": "核心技能覆盖 35%–60%，或语义相似度 0.42–0.55，可短期上手",
            "L1": "核心技能覆盖<35% 且语义<0.42，但有相邻技能可迁移",
            "L0": "无任何相关技能证据，语义相似度<0.30",
        },
        "evidence_rule": "技能清单、项目描述、工具/系统名称（ERP、SQL、U8 等）",
    },
    "industry": {
        "label": "行业经验",
        "question": "过往行业与岗位目标行业是否一致，职能是否可迁移",
        "levels": {
            "L3": "目标行业直接对口，且有 2 年以上同行业经历",
            "L2": "行业相近（上下游/相邻业态），职能一致",
            "L1": "跨行业，但岗位职能可迁移，需面试验证",
            "L0": "行业与职能均不相关",
        },
        "evidence_rule": "公司名称、所属行业、岗位职能描述",
    },
    "stability": {
        "label": "工作稳定性",
        "question": "任职时长与跳槽频率是否健康",
        "levels": {
            "L3": "平均单段任职≥3 年，无频繁跳槽",
            "L2": "平均单段任职 2–3 年",
            "L1": "平均单段任职 1–2 年，或 5 段以上经历",
            "L0": "平均单段任职<1 年，明显不稳定",
        },
        "evidence_rule": "各段工作起止时间、任职时长",
    },
    "salary_location": {
        "label": "薪资地点",
        "question": "薪资预期与工作地点是否可达成",
        "levels": {
            "L3": "薪资落在岗位区间内，且地点同城",
            "L2": "薪资或地点其一略有偏差，可谈",
            "L1": "薪资明显高于预算，或地点跨市",
            "L0": "薪资远超预算且地点异地",
        },
        "evidence_rule": "期望薪资、期望工作地点、现居地",
    },
}

# 技能同义词归一、岗位要求抽取、技能覆盖率、专业匹配等判定原语已下沉到
# app/services/match_primitives.py，供旧连续分算法共用同一套口径（V2.11.6）


def effective_years(resume) -> tuple:
    """工作年限：优先用结构化字段；字段为 0/缺失时用履历合计推算

    返回 (年限, 是否确定)。推算值不参与硬门槛一票否决，避免解析偏差造成误杀。
    """
    y = scoring_service.parse_years(getattr(resume, "experience_years", None))
    hist = 0.0
    for item in to_json_array(getattr(resume, "company_history", None)):
        raw = (item.get("years") or item.get("duration")) if isinstance(item, dict) else item
        yy = scoring_service.parse_years(raw)
        if yy and yy > 0:
            hist += yy
    if y and y > 0:
        return float(y), True
    if hist > 0:
        return round(hist, 1), False
    return (y if y >= 0 else -1.0), False

# 技能归一、岗位要求抽取、技能覆盖率、专业匹配等判定原语已下沉到
# app/services/match_primitives.py；此处沿用原模块名导出，旧连续分算法共用同一套口径。
# （_norm_skill / _alias_key / jd_requirements / _term_hit / skill_coverage /
#   major_group / major_matches 均由文件顶部 import 直接提供）


# ---------------------------------------------------------------------------
# 判档结果构造
# ---------------------------------------------------------------------------
def _dim(level: Optional[str], weight: float, evidence: List[str], rationale: str,
         certain: bool = True, source: str = "rule", missing: bool = False) -> Dict:
    """单维度判档结果。level 为 None 表示未判档（无证据）。"""
    key = level or NEUTRAL_LEVEL
    score = LEVEL_SCORES.get(key, MISSING_SCORE)
    return {
        "level": key,
        "score": round(score, 1),
        "weight": round(weight, 1),
        "evidence": [e for e in (evidence or []) if e][:4],
        "rationale": rationale or "",
        "certain": bool(certain),
        "missing": bool(missing or level is None),
        "source": source,
        "anchor": "",
        "level_rule": key,
        "diverged": False,
    }


# ---------------------------------------------------------------------------
# 规则判档（事实 → 档位）
# ---------------------------------------------------------------------------
def _judge_hard(resume, jd, weight: float) -> Dict:
    req_edu = scoring_service.edu_level(getattr(jd, "min_education", None))
    got_edu = scoring_service.edu_level(getattr(resume, "education", None))
    req_years = getattr(jd, "min_years", None)
    got_years, years_certain = effective_years(resume)

    edu_ok = None if (req_edu < 0 or got_edu < 0) else got_edu >= req_edu
    if req_years is None:
        years_ok = None
    elif got_years < 0:
        years_ok = None
    else:
        years_ok = got_years >= float(req_years)

    evidence = []
    if req_edu >= 0:
        evidence.append(
            f"学历：{getattr(resume, 'education', None) or '未写明'}"
            f"（岗位要求 {jd.min_education}）"
        )
    if req_years is not None:
        evidence.append(
            f"工作年限：{('%g 年' % got_years) if got_years >= 0 else '未写明'}"
            f"（岗位要求 {req_years} 年）"
            + ("" if years_certain else "，由履历推算")
        )

    # 专业 / 证书
    req_major = (getattr(jd, "required_major", None) or "").strip()
    got_major = (getattr(resume, "major", None) or "").strip()
    req_certs = to_json_array(getattr(jd, "required_certificates", None))
    got_certs = to_json_array(getattr(resume, "certificates", None))
    major_ok = None
    if req_major:
        major_ok = major_matches(req_major, got_major)
        evidence.append(f"专业：{got_major or '未写明'}（要求 {req_major}）")
    cert_ok = None
    if req_certs:
        if got_certs:
            hit = [c for c in req_certs if cert_matches_any(c, got_certs)]
            cert_ok = len(hit) == len(req_certs)
            evidence.append(f"证书：命中 {len(hit)}/{len(req_certs)}（{'、'.join(hit) or '无'}）")
        else:
            evidence.append(f"证书：未写明（要求 {'、'.join(map(str, req_certs))}）")

    certain = (edu_ok is not None) or (years_ok is not None and years_certain)
    if edu_ok is None and (years_ok is None or not years_certain):
        return _dim(None, weight, evidence, "学历与年限均无明确数据，无法判档", certain=False, missing=True)

    checks = [x for x in (edu_ok, years_ok) if x is not None]
    met = sum(1 for x in checks if x)
    extra_ok = all(x for x in (major_ok, cert_ok) if x is not None)

    if len(checks) == 2 and met == 2 and extra_ok:
        level, why = "L3", "学历、年限、专业/证书全部达标"
    elif len(checks) == 2 and met == 2:
        level, why = "L2", "学历与年限达标，专业或证书有缺口"
    elif met >= 1:
        level, why = "L1", "学历与年限仅一项达标"
    else:
        level, why = "L0", "学历与年限均不达标"
    return _dim(level, weight, evidence, why, certain=certain)


def _judge_skill(resume, jd, weight: float, semantic: float) -> Dict:
    cov = skill_coverage(jd.text or "", to_json_array(getattr(resume, "skills", None)),
                         getattr(resume, "raw_text", "") or "", getattr(jd, "tags", None))
    coverage = cov["coverage"]
    evidence = []
    if coverage is None:
        evidence.append("简历未抽取到技能，岗位要求也无法比对")
        return _dim(None, weight, evidence, "无技能与岗位要求数据，未判档",
                    certain=False, missing=True)

    if cov["req_hits"]:
        evidence.append(f"岗位要求命中 {len(cov['req_hits'])}/{cov['req_total']}："
                        f"{'、'.join(map(str, cov['req_hits'][:6]))}")
    elif cov["req_total"]:
        evidence.append(f"岗位要求命中 0/{cov['req_total']}")
    if cov["strong"]:
        evidence.append(f"简历技能被岗位提及：{'、'.join(map(str, cov['strong'][:6]))}")
    if cov["weak"]:
        evidence.append(f"子词部分命中：{'、'.join(map(str, cov['weak'][:4]))}")
    evidence.append(
        f"覆盖 {coverage:.0%}（简历侧 {(cov['skill_side'] or 0):.0%}"
        + (f"／岗位侧 {cov['req_side']:.0%}" if cov["req_side"] is not None else "")
        + f"），语义相似度 {semantic:.2f}"
    )

    if coverage >= 0.60 and semantic >= 0.55:
        level, why = "L3", "核心技能大面积命中且有语义佐证"
    elif coverage >= 0.35 and semantic >= 0.42:
        level, why = "L2", "核心技能部分命中，可短期上手"
    elif coverage > 0 or semantic >= 0.30:
        level, why = "L1", "技能重叠有限，需评估可迁移性"
    else:
        level, why = "L0", "无相关技能证据"
    certain = coverage > 0 or semantic >= 0.30
    return _dim(level, weight, evidence, why, certain=certain)


def _judge_industry(resume, jd, weight: float) -> Dict:
    target = (getattr(jd, "target_industry", None) or "").strip()
    actual = (getattr(resume, "industry", None) or "").strip()
    if not target:
        return _dim(None, weight, ["岗位未设目标行业"], "岗位未设目标行业，本维度未判档",
                    certain=False, missing=True)
    if match_primitives.is_placeholder_industry(actual):
        return _dim(None, weight, [f"岗位目标行业：{target}",
                                   f"简历行业：{actual or '未写明'}" if actual else "简历未写明行业"],
                    "简历行业数据缺失（不可判定），未判档", certain=False, missing=True)

    evidence = [f"岗位目标行业：{target}", f"简历行业：{actual}"]
    if target == actual or target in actual or actual in target:
        level, why = "L3", "行业直接对口"
    elif len(set(target) & set(actual)) >= 2:
        level, why = "L2", "行业相近，共享业态关键词"
    else:
        level, why = "L1", "跨行业，职能需验证"
    return _dim(level, weight, evidence, why)


def _judge_stability(resume, weight: float) -> Dict:
    history = to_json_array(getattr(resume, "company_history", None))
    years_list = []
    for item in history:
        if isinstance(item, dict):
            y = scoring_service.parse_years(item.get("years") or item.get("duration"))
        else:
            y = scoring_service.parse_years(item)
        if y >= 0:
            years_list.append(y)
    if not years_list:
        total = scoring_service.parse_years(getattr(resume, "experience_years", None))
        note = f"仅有总年限 {total:g} 年，无分段履历" if total >= 0 else "无工作履历数据"
        return _dim(None, weight, [note], "履历明细缺失，未判档", certain=False, missing=True)

    avg = sum(years_list) / len(years_list)
    count = len(years_list)
    evidence = [f"共 {count} 段经历，平均单段 {avg:.1f} 年"]
    if avg >= 3:
        level, why = "L3", "任职稳定"
    elif avg >= 2:
        level, why = "L2", "任职较稳定"
    elif avg >= 1:
        level, why = "L1", "单段任职偏短"
    else:
        level, why = "L0", "频繁更换工作"
    if count >= 5:
        # 跳槽频繁只降一档，最低落到 L1：L0 仅用于「平均任职<1 年」这种明确不稳定的情形
        level = LEVELS[min(LEVELS.index(level) + 1, 2)]
        evidence.append(f"{count} 段经历偏多，档位下调")
        why += "，且跳槽频繁"
    return _dim(level, weight, evidence, why)


_SALARY_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*([kK千万元])\s*[-~至到]\s*(\d+(?:\.\d+)?)\s*([kK千万元])"
)


def _salary_from_text(text: str):
    """从简历原文兜底抽取薪资区间（返回 ((最低K, 最高K), 原文片段)）"""
    m = _SALARY_RE.search(text or "")
    if not m:
        return None

    def to_k(v, unit):
        v = float(v)
        if unit == "万":
            return v * 10
        return v

    lo = to_k(m.group(1), m.group(2))
    hi = to_k(m.group(3), m.group(4))
    if lo > hi:
        lo, hi = hi, lo
    if not (1 <= lo <= 200 and 1 <= hi <= 200):
        return None
    return (lo, hi), m.group(0)


def _judge_salary_location(resume, jd, weight: float) -> Dict:
    jd_salary = scoring_service.parse_salary_range(getattr(jd, "salary_range", None))
    exp_salary = getattr(resume, "expected_salary", None)
    res_salary = scoring_service.parse_salary_range(exp_salary)
    salary_from_text = False
    if not res_salary:
        # 结构化字段没抽到时，从简历原文兜底抽取（如「5千-9千/月」）
        fallback = _salary_from_text(getattr(resume, "raw_text", "") or "")
        if fallback:
            res_salary, snippet = fallback
            exp_salary = snippet
            salary_from_text = True
    jd_loc = (getattr(jd, "work_location", None) or "").strip()
    res_loc = (getattr(resume, "expected_location", None) or "").strip()
    if not res_loc:
        m = re.search(r"现居住地[：:]\s*([^\s｜|，,、]+)", getattr(resume, "raw_text", "") or "")
        if m:
            res_loc = m.group(1)

    evidence = []
    salary_state = None   # overlap / high / low / unknown
    if jd_salary and res_salary:
        jmin, jmax = jd_salary
        rmin, rmax = res_salary
        evidence.append(f"期望薪资 {exp_salary} / 岗位 {jd.salary_range}"
                        + ("（原文抽取）" if salary_from_text else ""))
        if rmin <= jmax and rmax >= jmin:
            salary_state = "overlap"
        elif rmin > jmax * 1.3:
            salary_state = "high"
        elif rmin > jmax:
            salary_state = "slightly_high"
        else:
            salary_state = "low"
    else:
        evidence.append("薪资数据缺失，无法比对")

    loc_state = None
    if jd_loc and res_loc:
        evidence.append(f"期望地点 {res_loc} / 工作地点 {jd_loc}")
        loc_state = "same" if (jd_loc in res_loc or res_loc in jd_loc) else "diff"
    else:
        evidence.append("地点数据缺失，无法比对")

    if salary_state is None and loc_state is None:
        return _dim(None, weight, evidence, "薪资与地点均缺失，未判档", certain=False, missing=True)

    # 无偏差项视为可谈（L2），有明确冲突则降档
    conflict = 0
    if salary_state in ("high",):
        conflict += 2
    elif salary_state in ("slightly_high", "low"):
        conflict += 1
    if loc_state == "diff":
        conflict += 1

    if conflict == 0:
        level = "L3" if (salary_state == "overlap" and loc_state == "same") else "L2"
        why = "薪资与地点均可达成" if level == "L3" else "薪资或地点未完全对齐，但可谈"
    elif conflict == 1:
        level, why = "L2", "一处偏差，可谈"
    elif conflict == 2:
        level, why = "L1", "薪资明显高于预算或地点跨市"
    else:
        level, why = "L0", "薪资远超预算且地点异地"
    return _dim(level, weight, evidence, why)


def _rule_judge(resume, jd, semantic: float) -> Dict[str, Dict]:
    weights = scoring_service.get_weights(jd)
    dims = {}
    for key, fn in (
        ("hard", lambda w: _judge_hard(resume, jd, w)),
        ("skill", lambda w: _judge_skill(resume, jd, w, semantic)),
        ("industry", lambda w: _judge_industry(resume, jd, w)),
        ("stability", lambda w: _judge_stability(resume, w)),
        ("salary_location", lambda w: _judge_salary_location(resume, jd, w)),
    ):
        dims[key] = fn(weights[key])
        dims[key]["label"] = scoring_service.DIMENSION_LABELS[key]
        dims[key]["anchor"] = ANCHORS[key]["levels"].get(dims[key]["level"], "")
    return dims


# ---------------------------------------------------------------------------
# 硬门槛一票否决
# ---------------------------------------------------------------------------
def hard_gate(resume, jd) -> Dict:
    """硬门槛检查。只有学历 / 年限「明确不达标」才否决；专业与证书只降档不否决。"""
    checks = []

    req_edu = scoring_service.edu_level(getattr(jd, "min_education", None))
    if req_edu >= 0:
        got = scoring_service.edu_level(getattr(resume, "education", None))
        checks.append({
            "item": "学历",
            "required": jd.min_education,
            "actual": getattr(resume, "education", None) or "未写明",
            "ok": (None if got < 0 else got >= req_edu),
            "certain": got >= 0,
            "vetoable": True,
        })

    if getattr(jd, "min_years", None) is not None:
        got_y, certain_y = effective_years(resume)
        checks.append({
            "item": "工作年限",
            "required": f"{float(jd.min_years):g} 年",
            "actual": ("未写明" if got_y < 0 else f"{got_y:g} 年"
                       + ("" if certain_y else "（履历推算）")),
            "ok": (None if got_y < 0 else got_y >= float(jd.min_years)),
            # 推算值不确定，不参与一票否决
            "certain": bool(certain_y),
            "vetoable": True,
        })

    req_major = (getattr(jd, "required_major", None) or "").strip()
    if req_major:
        got_major = (getattr(resume, "major", None) or "").strip()
        checks.append({
            "item": "专业",
            "required": req_major,
            "actual": got_major or "未写明",
            "ok": (None if not got_major else major_matches(req_major, got_major)),
            "certain": bool(got_major),
            "vetoable": False,
        })

    for cert in to_json_array(getattr(jd, "required_certificates", None)):
        got_certs = to_json_array(getattr(resume, "certificates", None))
        ok = None if not got_certs else cert_matches_any(cert, got_certs)
        checks.append({
            "item": f"证书·{cert}",
            "required": cert,
            "actual": "已具备" if ok else ("未写明" if ok is None else "缺失"),
            "ok": ok,
            "certain": ok is not None,
            "vetoable": False,
        })

    misses = [c for c in checks if c["ok"] is False and c["vetoable"] and c["certain"]]
    unknown = [c for c in checks if c["ok"] is None]
    passed = not any(c["ok"] is False for c in checks)
    certain = all(c["certain"] for c in checks) if checks else True
    reasons = [f"{c['item']}不达标（要求 {c['required']}，实际 {c['actual']}）" for c in misses]
    return {
        "passed": passed,
        "veto": bool(misses),
        "certain": certain,
        "checks": checks,
        "misses": reasons,
        "unknown": [c["item"] for c in unknown],
        "required_none": not checks,
    }


# ---------------------------------------------------------------------------
# LLM 判档
# ---------------------------------------------------------------------------
def _anchor_prompt() -> str:
    lines = []
    for key in DIMENSIONS:
        a = ANCHORS[key]
        levels = "\n".join(f"      {lv}：{a['levels'][lv]}" for lv in LEVELS)
        lines.append(f"  【{a['label']}】{a['question']}\n{levels}\n      证据要求：{a['evidence_rule']}")
    return "\n".join(lines)


LLM_PROMPT = """你是资深招聘评估专家，现在用 BARS（行为锚定等级评价法）对候选人逐维度判档。

岗位：{title}
岗位要求：
{jd_text}

候选人简历原文：
{resume_text}

已从简历解析出的结构化事实（判档必须与之自洽，不得矛盾）：
{facts}

评分卡（每个维度只能判 L3 / L2 / L1 / L0 / NA 之一）：
{anchors}

判档规则：
1. 逐维度只判一档，必须落在 L3/L2/L1/L0；简历里找不到任何相关证据时填 NA，不要猜测、不要给面子分。
2. evidence 必须逐字来自「候选人简历」原文（照抄，可截断，不要改写、不要编造），绝对不能引用岗位要求里的句子；每条不超过 40 字，1-3 条。
3. rationale 用 30 字以内说明为什么判这一档。
4. 硬门槛（学历/年限/专业/证书）不达标时，必须在 hard.evidence 里写出简历中的原文依据。

只输出 JSON，不要任何解释文字、不要 markdown 代码块：
{{"dimensions":{{
  "hard":{{"level":"L2","evidence":["..."],"rationale":"..."}},
  "skill":{{"level":"L2","evidence":["..."],"rationale":"..."}},
  "industry":{{"level":"NA","evidence":[],"rationale":"..."}},
  "stability":{{"level":"L3","evidence":["..."],"rationale":"..."}},
  "salary_location":{{"level":"L1","evidence":["..."],"rationale":"..."}}
}},"note":"总体判断，40字以内"}}"""


_LAST_LLM_ERROR: Dict[str, Optional[str]] = {"error": None}


def _grounded(evidence: List[str], resume_text: str) -> List[str]:
    """证据落地校验：只保留在简历原文里真实出现的片段（去掉空白标点后比对前缀）"""
    if not evidence:
        return []
    hay = re.sub(r"[\s\W_]+", "", (resume_text or ""))
    kept = []
    for e in evidence:
        key = re.sub(r"[\s\W_]+", "", str(e))[:10]
        if key and key in hay:
            kept.append(e)
    return kept


def _facts_block(resume) -> str:
    """把结构化事实喂给模型，避免它凭空编造学历/年限/薪资"""
    years, certain = effective_years(resume)
    salary = getattr(resume, "expected_salary", None) or "未写明"
    if salary == "未写明":
        fb = _salary_from_text(getattr(resume, "raw_text", "") or "")
        if fb:
            salary = f"{fb[1]}（原文抽取）"
    hist = to_json_array(getattr(resume, "company_history", None))
    lines = [
        f"学历：{getattr(resume, 'education', None) or '未写明'}",
        f"工作年限：{('%g 年' % years) if years >= 0 else '未写明'}"
        + ("" if certain else "（履历推算）"),
        f"专业：{getattr(resume, 'major', None) or '未写明'}",
        f"行业：{getattr(resume, 'industry', None) or '未写明'}",
        f"期望薪资：{salary}",
        f"期望地点：{getattr(resume, 'expected_location', None) or '未写明'}",
        f"证书：{'、'.join(map(str, to_json_array(getattr(resume, 'certificates', None)))) or '未写明'}",
        f"技能：{'、'.join(map(str, to_json_array(getattr(resume, 'skills', None)))) or '未写明'}",
        f"工作履历：{len(hist)} 段" if hist else "工作履历：未写明",
    ]
    return "；".join(lines)


def _llm_judge(resume, jd, llm) -> Optional[Dict]:
    """调用 LLM 按评分卡判档。任何异常都返回 None，由调用方回退规则结果。"""
    _LAST_LLM_ERROR["error"] = None
    if llm is False:
        return None
    from app.services.llm_service import llm_service as default_llm
    client = llm or default_llm

    raw_text = getattr(resume, "raw_text", None) or ""
    resume_text = raw_text[:3500]
    if not resume_text.strip():
        resume_text = "（简历无文本层，仅有结构化字段）\n技能：" + "、".join(
            map(str, to_json_array(getattr(resume, "skills", None)))
        )
    prompt = LLM_PROMPT.format(
        title=getattr(jd, "title", "") or "",
        jd_text=(getattr(jd, "text", None) or "")[:2200],
        resume_text=resume_text,
        facts=_facts_block(resume),
        anchors=_anchor_prompt(),
    )
    try:
        raw = client.generate(prompt, timeout=180)
    except Exception as e:  # noqa: BLE001 模型层任何异常都回退规则判档
        _LAST_LLM_ERROR["error"] = f"模型调用失败：{e}"
        return None

    try:
        data = client._parse_json(raw) if hasattr(client, "_parse_json") else json.loads(raw)
    except (ValueError, TypeError):
        data = {}
    if not data:
        _LAST_LLM_ERROR["error"] = "模型输出无法解析为 JSON"
        return None

    dims_raw = data.get("dimensions") or {}
    out = {}
    grounded_total = grounded_kept = 0
    for key in DIMENSIONS:
        item = dims_raw.get(key)
        if not isinstance(item, dict):
            continue
        level = str(item.get("level") or "").strip().upper()
        if level not in LEVELS and level != NEUTRAL_LEVEL:
            level = None
        evidence = [str(e).strip() for e in (item.get("evidence") or []) if str(e).strip()][:3]
        grounded_total += len(evidence)
        evidence = _grounded(evidence, raw_text) if raw_text else evidence
        grounded_kept += len(evidence)
        out[key] = {
            "level": level or NEUTRAL_LEVEL,
            "evidence": evidence,
            "rationale": str(item.get("rationale") or "").strip()[:80],
        }
    if not out:
        _LAST_LLM_ERROR["error"] = "模型未按评分卡返回有效档位"
        return None
    out["_note"] = str(data.get("note") or "").strip()[:120]
    out["_evidence_audit"] = {"cited": grounded_total, "grounded": grounded_kept}
    return out


# ---------------------------------------------------------------------------
# 汇总：档位分加权 → 适配分 → 分级；置信度三信号
# ---------------------------------------------------------------------------
def _grade_of(score: float) -> str:
    if score >= GRADE_S_SCORE:
        return "S"
    if score >= GRADE_A_SCORE:
        return "A"
    if score >= GRADE_B_SCORE:
        return "B"
    return "C"


def _confidence(dims: Dict, gate: Dict, agreement: Optional[float]) -> Dict:
    """置信度 = 档位一致性 50% + 证据覆盖度 30% + 硬门槛确定性 20%"""
    judged = [d for d in dims.values()]
    certain_ratio = sum(1 for d in judged if d["certain"] and not d["missing"]) / len(judged)
    consistency = certain_ratio if agreement is None else 0.5 * certain_ratio + 0.5 * agreement
    evidence_ratio = sum(1 for d in judged if d["evidence"]) / len(judged)
    hard_certain = 1.0 if gate.get("required_none") else (
        sum(1 for c in gate["checks"] if c["certain"]) / len(gate["checks"])
    )
    value = 0.5 * consistency + 0.3 * evidence_ratio + 0.2 * hard_certain
    return {
        "value": int(round(value * 100)),
        "consistency": int(round(consistency * 100)),
        "evidence": int(round(evidence_ratio * 100)),
        "hard_certainty": int(round(hard_certain * 100)),
        "agreement": (None if agreement is None else int(round(agreement * 100))),
    }


DEDUCTION_MIN_SHOW = 3.0   # 损失不足 3 分的不单列，否则扣分项会变成一堆噪音


def _deduct_reason(key: str, d: Dict, resume, jd, gate: Dict) -> str:
    """扣分原因：优先用维度自带的判定依据，再补该维度的具体事实（让 HR 能核对）"""
    base = (d.get("rationale") or "").strip()
    extra = ""
    if key == "stability":
        hist = to_json_array(getattr(resume, "company_history", None))
        years, _ = effective_years(resume)
        n = len(hist)
        if n and years and years > 0:
            extra = f"履历 {n} 段，平均每段约 {years / n:.1f} 年"
    elif key == "salary_location":
        jd_sal = scoring_service.parse_salary_range(getattr(jd, "salary_range", None))
        res_sal = scoring_service.parse_salary_range(getattr(resume, "expected_salary", None))
        bits = []
        if jd_sal and res_sal:
            bits.append(f"期望 {getattr(resume, 'expected_salary', '') or '—'} / "
                        f"岗位 {getattr(jd, 'salary_range', '') or '—'}")
        jd_loc = (getattr(jd, "work_location", None) or "").strip()
        res_loc = (getattr(resume, "expected_location", None) or "").strip()
        if jd_loc and res_loc and jd_loc not in res_loc and res_loc not in jd_loc:
            bits.append(f"地点：岗位在{jd_loc}，期望{res_loc}")
        extra = "；".join(bits)
    elif key == "industry":
        t, c = getattr(jd, "target_industry", None), getattr(resume, "industry", None)
        if t:
            extra = f"岗位行业「{t}」，简历为「{c or '未写明'}」"
    elif key == "hard":
        checks = {str(c.get("item")): c for c in ((gate or {}).get("checks") or [])}
        fails = [f"{name}（要求 {c.get('required') or '—'}，实为 {c.get('actual') or '未写明'}）"
                 for name, c in checks.items() if c.get("ok") is False]
        extra = "；".join(fails)
    if base and extra and extra not in base:
        return f"{base}；{extra}"
    return base or extra or "该维度未达到岗位要求的最高档"


def _build_deductions(resume, jd, dims: Dict, gate: Dict, missing: List,
                      flags: List, score: float) -> Dict:
    """扣分项 = 分数损失明细（V2.11）

    做法是**反推**而不是另造一套评分：总分 = Σ(维度分 × 权重)，
    所以每个维度的失分正好是 (100 - 该维分数) × 权重，逐项列出来就是扣分项。
    这样每个扣分项都能对回具体维度与原文证据，不是凭印象加的。

    kind=dim 的是分数损失；kind=cap 的是硬约束（一票否决、数据不足、等级降档），
    它们不改权重，只压总分上限，所以 lost_points 记 0、用 cap_note 说明。
    """
    rows = []
    total_lost = 0.0
    for key, d in dims.items():
        level_score = float(d.get("score") or 0)
        weight = float(d.get("weight") or 0)
        lost = round((100 - level_score) * weight / 100, 1)
        # 合计按全部维度累计（能对上总分），列表只列有实质影响的项（避免刷出一堆 0.5 分）
        total_lost += lost
        if lost < DEDUCTION_MIN_SHOW:
            continue
        rows.append({
            "kind": "dim",
            "code": f"dim_{key}",
            "dimension": key,
            "label": d.get("label") or key,
            "level": d.get("level"),
            "lost_points": lost,
            "weight": round(weight, 1),
            "reason": _deduct_reason(key, d, resume, jd, gate),
            "basis": (d.get("evidence") or [])[:2],
            "severity": "high" if lost >= 12 else ("mid" if lost >= 6 else "low"),
            "cap_note": None,
        })

    caps = []
    if gate.get("veto"):
        caps.append({
            "kind": "cap", "code": "gate_veto", "dimension": "overall",
            "label": "硬门槛一票否决", "level": None, "lost_points": 0.0, "weight": None,
            "reason": "硬门槛未满足：" + "；".join(gate.get("misses") or []),
            "basis": [gate.get("misses") and "；".join(gate.get("misses") or []) or ""],
            "severity": "high",
            "cap_note": f"总分上限压至 {GRADE_B_SCORE - 1} 分（B 级线下）",
        })
    if len(missing) >= 3:
        caps.append({
            "kind": "cap", "code": "missing_dims", "dimension": "overall",
            "label": "关键维度数据不足", "level": None, "lost_points": 0.0, "weight": None,
            "reason": f"{len(missing)}/5 个维度在简历里找不到依据（"
                      + "、".join(missing) + "），按中性分计入",
            "basis": [], "severity": "mid",
            "cap_note": f"总分上限压至 {GRADE_B_SCORE - 1} 分，待补全后重判",
        })
    for f in flags or []:
        if str(f).startswith("等级按档位矩阵校正"):
            caps.append({
                "kind": "cap", "code": "grade_matrix", "dimension": "overall",
                "label": "等级按档位矩阵降档", "level": None, "lost_points": 0.0, "weight": None,
                "reason": str(f), "basis": [], "severity": "mid",
                "cap_note": "等级由档位分布决定，不看总分单独定档",
            })

    rows.sort(key=lambda x: -x["lost_points"])
    cap_sorted = sorted(caps, key=lambda x: 0 if x["severity"] == "high" else 1)
    all_rows = cap_sorted + rows
    return {
        "items": all_rows,
        "count": len(all_rows),
        "dim_lost_total": round(total_lost, 1),
        "score": round(float(score or 0), 1),
    }


def compute(jd, resume, semantic: float = 0.5, engine: str = "rule",
            llm=None, confidence_min: int = 70) -> Dict:
    """对单份简历执行 BARS 评价，返回完整可审计结果"""
    rule = _rule_judge(resume, jd, semantic)
    dims = dict(rule)
    used_engine = "rule"
    agreement = None
    llm_note = ""
    llm_error = None
    evidence_audit = None
    _LAST_LLM_ERROR["error"] = None

    if engine in ("llm", "hybrid") and llm is not False:
        llm_result = _llm_judge(resume, jd, llm)
        if llm_result:
            evidence_audit = llm_result.get("_evidence_audit")
            agree = 0
            compared = 0
            merged = {}
            rejected = []
            level_idx = {lv: i for i, lv in enumerate(LEVELS)}
            for key in DIMENSIONS:
                r = rule[key]
                l = llm_result.get(key) or {}
                level = l.get("level")
                evidence = l.get("evidence") or []
                label = scoring_service.DIMENSION_LABELS[key]
                gap = abs(level_idx.get(level, 0) - level_idx.get(r["level"], 0))
                if level in LEVELS and evidence and r["level"] in LEVELS and gap >= 2:
                    # 模型与规则相差 2 档及以上：单凭一句原文不足以推翻，交人工确认
                    rejected.append(f"{label}（模型判 {level}，与规则 {r['level']} 相差 {gap} 档）")
                    compared += 1
                    merged[key] = {**r, "level_rule": r["level"],
                                   "evidence_source": "rule",
                                   "llm_level_rejected": level,
                                   "diverged_big": True, "diverged": False}
                elif level in LEVELS and evidence:
                    compared += 1
                    if r["level"] == level:
                        agree += 1
                    merged[key] = {
                        **r,
                        "level": level,
                        "level_rule": r["level"],
                        "score": LEVEL_SCORES[level],
                        "evidence": evidence,
                        "evidence_source": "llm",
                        "rationale": l.get("rationale") or r["rationale"],
                        "certain": True,
                        "missing": False,
                        "source": "llm",
                        "anchor": ANCHORS[key]["levels"].get(level, ""),
                        "diverged": r["level"] != level,
                        "diverged_big": False,
                    }
                elif level in LEVELS:
                    # 模型给了档位却拿不出简历原文证据 → 不采纳，回退规则档位（可审计）
                    rejected.append(f"{label}（模型判 {level}，无原文证据）")
                    compared += 1
                    if r["level"] == level:
                        agree += 1
                    merged[key] = {**r, "level_rule": r["level"],
                                   "evidence_source": "rule",
                                   "llm_level_rejected": level, "diverged": False}
                else:
                    merged[key] = {**r, "level_rule": r["level"], "evidence_source": "rule"}
            agreement = (agree / compared) if compared else None
            dims = merged
            adopted = sum(1 for d in merged.values() if d.get("evidence_source") == "llm")
            if adopted:
                used_engine = "hybrid" if engine == "hybrid" else "llm"
                llm_note = llm_result.get("_note") or ""
            else:
                # 模型跑过了，但没有一个档位拿得出原文证据 → 结论实际来自规则，如实标注
                used_engine = "rule"
                llm_error = "模型判档均缺少原文证据，已全部回退规则档"
            if rejected:
                llm_note = (llm_note + "｜" if llm_note else "") + "已回退：" + "、".join(rejected)
        else:
            used_engine = "rule"
            llm_error = _LAST_LLM_ERROR.get("error") or "模型未返回有效判档"

    weights = scoring_service.get_weights(jd)
    for key, d in dims.items():
        d["label"] = scoring_service.DIMENSION_LABELS[key]
        d["anchor"] = ANCHORS[key]["levels"].get(d["level"], "")
        d["weight"] = round(weights[key], 1)
        d.setdefault("level_rule", d["level"])
        d.setdefault("diverged", False)

    total = sum(d["score"] * d["weight"] / 100 for d in dims.values())
    gate = hard_gate(resume, jd)
    missing = [k for k, d in dims.items() if d["missing"]]
    flags = []

    if gate["veto"]:
        total = min(total, GRADE_B_SCORE - 1)
        flags.append("硬门槛一票否决：" + "；".join(gate["misses"]))
    if len(missing) >= 3:
        total = min(total, GRADE_B_SCORE - 1)
        flags.append(f"关键维度数据不足（{len(missing)}/5），暂列 C 级待补全")

    conf = _confidence(dims, gate, agreement)
    needs_review = bool(
        conf["value"] < confidence_min
        or gate["veto"]
        or len(missing) >= 3
        or any(d.get("diverged") for d in dims.values())
        or any(d.get("diverged_big") for d in dims.values())
    )
    if conf["value"] < confidence_min:
        flags.append(f"置信度 {conf['value']} 低于阈值 {confidence_min}，建议人工复核")
    for key, d in dims.items():
        if d.get("diverged_big"):
            flags.append(
                f"{d['label']}：模型判 {d['llm_level_rejected']} 与规则判 {d['level_rule']}"
                f"相差 ≥2 档，已保留规则档，建议人工确认"
            )
        elif d.get("diverged"):
            flags.append(f"{d['label']}：规则判 {d['level_rule']} / 模型判 {d['level']}，存在分歧")

    score = round(total, 1)
    grade = _grade_of(score)

    # 档位矩阵与等级自洽校正：等级不能脱离档位单独存在（这正是 BARS 与「打分后贴标签」的区别）
    l3 = sum(1 for d in dims.values() if d["level"] == "L3")
    l1 = sum(1 for d in dims.values() if d["level"] == "L1")
    l0 = sum(1 for d in dims.values() if d["level"] == "L0")
    base_grade = grade
    if grade == "S" and (l3 < 2 or l1 or l0):
        grade = "A"
    if grade == "A" and (l0 or l1 >= 3):
        grade = "B"
    if grade != base_grade:
        flags.append(
            f"等级按档位矩阵校正：{base_grade} → {grade}"
            f"（L3 {l3} / L1 {l1} / L0 {l0}）"
        )
    # V2.11 扣分项：把总分损失逐维度摊开，便于人工核对分数是怎么扣下来的
    deductions = _build_deductions(resume, jd, dims, gate, missing, flags, score)
    return {
        "card_version": CARD_VERSION,
        "engine": used_engine,
        "score": score,
        "grade": grade,
        "dimensions": dims,
        "weights": {k: dims[k]["weight"] for k in DIMENSIONS},
        "confidence": conf["value"],
        "confidence_signals": conf,
        "hard_gate": gate,
        "missing_dims": missing,
        "needs_review": needs_review,
        "flags": flags,
        "deductions": deductions,
        "level_summary": "/".join(dims[k]["level"] for k in DIMENSIONS),
        "llm_note": llm_note,
        "llm_error": llm_error,
        "evidence_audit": evidence_audit,
        "confidence_min": confidence_min,
        "semantic": round(float(semantic or 0), 3),
    }


def current_settings() -> Dict:
    """从本地设置读 BARS 参数（热生效，无需重启）

    放在服务层而不是 API 层，是为了让「暂存库筛选」「职位匹配」
    「评审页重判」三条链路读到的是同一份配置。
    """
    from app.services import settings_service
    from app.core.config import (
        BARS_ENGINES, BARS_ENGINE_DEFAULT, BARS_CONFIDENCE_MIN, BARS_LLM_REVIEW_TOP_N,
    )

    raw = settings_service.get_all()
    engine = raw.get("bars_engine") or BARS_ENGINE_DEFAULT
    if engine not in BARS_ENGINES:
        engine = BARS_ENGINE_DEFAULT
    try:
        conf_min = int(raw.get("bars_confidence_min") or BARS_CONFIDENCE_MIN)
    except (TypeError, ValueError):
        conf_min = BARS_CONFIDENCE_MIN
    try:
        top_n = int(raw.get("bars_llm_top_n") or BARS_LLM_REVIEW_TOP_N)
    except (TypeError, ValueError):
        top_n = BARS_LLM_REVIEW_TOP_N
    return {"engine": engine, "confidence_min": conf_min, "llm_top_n": max(0, top_n)}


def evaluate_batch(jd, resumes, sems=None, engine: str = "rule", confidence_min: int = 70,
                   llm_top_n: int = 8, on_progress=None) -> List[Dict]:
    """批量 BARS 判档：规则先判，hybrid 引擎再对得分靠前的候选做模型复核

    与「暂存库 AI 筛选」共用同一实现，避免两条链路算出两个分数。
    返回按分数降序的列表：[{resume, semantic, result}, ...]
    """
    if not resumes:
        return []
    if sems is None:
        sems = [0.5] * len(resumes)

    prelim = []
    for r, sem in zip(resumes, sems):
        base = compute(jd, r, semantic=sem, engine="rule",
                       confidence_min=confidence_min)
        prelim.append({"resume": r, "semantic": sem, "result": base})
    prelim.sort(key=lambda x: -x["result"]["score"])

    if engine == "rule":
        return prelim

    quota = len(prelim) if engine == "llm" else max(0, llm_top_n)
    for idx, item in enumerate(prelim):
        if idx >= quota:
            break
        if on_progress:
            try:
                on_progress(idx + 1, quota, item["resume"])
            except Exception:
                pass
        item["result"] = compute(jd, item["resume"], semantic=item["semantic"],
                                  engine=engine, confidence_min=confidence_min)
    prelim.sort(key=lambda x: -x["result"]["score"])
    return prelim


def anchor_card() -> Dict:
    """对外暴露的评分卡定义（前端矩阵展示 / 审计用）"""
    return {
        "card_version": CARD_VERSION,
        "levels": [
            {"level": lv, "score": LEVEL_SCORES[lv]} for lv in LEVELS
        ],
        "missing": {"level": NEUTRAL_LEVEL, "score": MISSING_SCORE,
                    "desc": "简历无相关证据，未判档；按中性分计入并拉低置信度"},
        "dimensions": [
            {
                "key": key,
                "label": ANCHORS[key]["label"],
                "question": ANCHORS[key]["question"],
                "evidence_rule": ANCHORS[key]["evidence_rule"],
                "levels": [{"level": lv, "anchor": ANCHORS[key]["levels"][lv]} for lv in LEVELS],
            }
            for key in DIMENSIONS
        ],
        "grades": [
            {"grade": "S", "min": GRADE_S_SCORE}, {"grade": "A", "min": GRADE_A_SCORE},
            {"grade": "B", "min": GRADE_B_SCORE}, {"grade": "C", "min": 0},
        ],
        "confidence_formula": "档位一致性 50% + 证据覆盖度 30% + 硬门槛确定性 20%",
        "veto_rule": "仅学历 / 工作年限明确不达标才一票否决；数据缺失不否决，只降置信度",
    }


def persist(resume, result: Dict) -> None:
    """把 BARS 结果写回简历字段（供列表、评审、审计复用，不重复计算）"""
    resume.bars_detail = json.dumps(result, ensure_ascii=False)
    resume.bars_confidence = int(result.get("confidence") or 0)
    resume.bars_engine = result.get("engine")
    resume.bars_review = 1 if result.get("needs_review") else 0
    resume.bars_veto = 1 if (result.get("hard_gate") or {}).get("veto") else 0


def load_persisted(resume) -> Optional[Dict]:
    """读取已存的 BARS 结果；无则返回 None"""
    raw = getattr(resume, "bars_detail", None)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) and data.get("dimensions") else None
