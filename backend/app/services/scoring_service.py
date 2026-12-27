"""V2.0 五维加权打分器

五个维度：硬性条件 / 技能匹配 / 行业经验 / 工作稳定性 / 薪资地点
- 每个维度返回 0-100 分 + 说明
- 数据缺失维度返回 60 分中性值，并标记 missing=True
- 总分按 JD 各维权重加权平均
- 年龄/性别仅展示，不参与打分（规避就业歧视合规风险）
"""
import re
from typing import Dict, List, Optional

from app.utils.text import to_json_array
from app.services.match_primitives import (
    major_matches, cert_matches_any, skill_coverage, is_placeholder_industry,
)

NEUTRAL_SCORE = 60.0

# 学历等级映射（数字越大越高）
_EDU_LEVEL = {
    "博士": 5, "硕士": 4, "研究生": 4, "本科": 3, "学士": 3,
    "大专": 2, "专科": 2, "高中": 1, "中专": 1, "初中": 0,
}

DIMENSION_LABELS = {
    "hard": "硬性条件",
    "skill": "技能匹配",
    "industry": "行业经验",
    "stability": "工作稳定性",
    "salary_location": "薪资地点",
}


def _dim(score: float, reason: str, missing: bool = False) -> Dict:
    """构造单维度结果（label 在 score_resume 汇总时按维度 key 填充）"""
    return {
        "score": round(max(0.0, min(100.0, score)), 1),
        "reason": reason,
        "missing": missing,
    }


def edu_level(text: Optional[str]) -> int:
    """学历文本转等级数字"""
    if not text:
        return -1
    for key, level in _EDU_LEVEL.items():
        if key in text:
            return level
    return -1


def parse_years(value) -> float:
    """从 '3年' / '2年1个月' / '18个月' / '2.5' 中解析年数"""
    if value is None:
        return -1.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value)
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return -1.0
    num = float(m.group(1))
    if "年" in s:
        # 修复：'2年1个月' 曾被当成纯月数除以 12，导致任职时长被严重低估
        total = num
        m2 = re.search(r"年\s*(\d+)\s*(?:个)?月", s)
        if m2:
            total += int(m2.group(1)) / 12
        return round(total, 2)
    if "月" in s:
        return round(num / 12, 2)
    return num


def parse_salary_range(text: Optional[str]) -> Optional[tuple]:
    """解析薪资区间，返回 (min, max) 单位K。支持 '15-20K'/'20K'/'1.5-2万'"""
    if not text:
        return None
    s = str(text).lower().replace(",", "")
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]
    if not nums:
        return None
    unit = 1.0
    if "万" in s:
        unit = 10.0  # 万/月 -> K
    nums = [n * unit for n in nums]
    if len(nums) >= 2:
        return (min(nums), max(nums))
    return (nums[0], nums[0])


def score_hard(resume, jd) -> Dict:
    """硬性条件：学历 + 工作年限 + 专业/证书（不含年龄性别）"""
    checks = []

    # 学历
    req_edu = edu_level(getattr(jd, "min_education", None))
    got_edu = edu_level(getattr(resume, "education", None))
    if req_edu < 0:
        checks.append((NEUTRAL_SCORE, "JD未设学历要求"))
    elif got_edu < 0:
        checks.append((NEUTRAL_SCORE, "简历学历未知"))
    elif got_edu >= req_edu:
        checks.append((100.0, f"学历达标（{resume.education}）"))
    else:
        gap = req_edu - got_edu
        checks.append((max(0.0, 100 - gap * 30), f"学历不足（{resume.education} < {jd.min_education}）"))

    # 工作年限
    req_years = getattr(jd, "min_years", None)
    got_years = parse_years(getattr(resume, "experience_years", None))
    if req_years is None:
        checks.append((NEUTRAL_SCORE, "JD未设年限要求"))
    elif got_years < 0:
        checks.append((NEUTRAL_SCORE, "简历年限未知"))
    else:
        req_years = float(req_years)
        if got_years >= req_years:
            checks.append((100.0, f"年限达标（{got_years:g}年）"))
        else:
            ratio = got_years / req_years if req_years > 0 else 0
            checks.append((round(ratio * 100, 1), f"年限不足（{got_years:g}年 < {req_years:g}年）"))

    # 专业/证书
    # V2.11.6：专业要求常写成「财务/会计/金融」多选，旧实现拿整串做包含判断，
    # 于是「会计学」「财务学」全被判专业不符；证书同理，
    # 岗位写「中级职称」而简历写「中级会计师」时被判缺证。
    # 现在统一走 match_primitives 的判定原语，与 BARS 引擎同一套口径。
    req_major = (getattr(jd, "required_major", None) or "").strip()
    req_certs = to_json_array(getattr(jd, "required_certificates", None))
    got_major = (getattr(resume, "major", None) or "").strip()
    got_certs = to_json_array(getattr(resume, "certificates", None))
    if req_major or req_certs:
        hits = 0
        total = 0
        details = []
        if req_major:
            total += 1
            if major_matches(req_major, got_major):
                hits += 1
                details.append(f"专业匹配（{got_major}）")
            else:
                details.append(f"专业不符（要求{req_major} / 简历{got_major or '未写明'}）")
        for cert in req_certs:
            total += 1
            if cert_matches_any(cert, got_certs):
                hits += 1
                details.append(f"证书命中（{cert}）")
            else:
                details.append(f"缺证书（{cert}）")
        checks.append((round(hits / total * 100, 1) if total else NEUTRAL_SCORE, "；".join(details)))
    else:
        checks.append((NEUTRAL_SCORE, "JD未设专业/证书要求"))

    total = sum(c[0] for c in checks) / len(checks)
    reason = "；".join(c[1] for c in checks)
    return _dim(total, f"硬性条件：{reason}")


def score_skill(jd_text: str, semantic: float, resume_skills: List[str],
                resume_text: str = "", jd_tags=None) -> Dict:
    """技能匹配：双向覆盖率 + 语义相似度

    V2.11.6：旧口径的分母是「简历技能总条数」，而简历通常写十几项技能、
    岗位只提三五项，覆盖率天然只有 20% 上下，再乘 35% 的维度权重直接把总分压垮；
    中文一改写（「成本核算」vs「成本控制」）更是直接判 0 命中。
    现改为与 BARS 一致的双向口径：
      简历侧 = 简历技能被岗位提及的比例；岗位侧 = 岗位要求被简历满足的比例。
    """
    cov = skill_coverage(jd_text, resume_skills, resume_text, jd_tags)
    coverage = cov["coverage"]
    if coverage is None:
        score = semantic * 100
        reason = "简历技能数据缺失"
    else:
        # 覆盖率作为主（60%），语义相似度作为补充（40%）
        score = coverage * 60 + semantic * 40
        req_hit = (f"，岗位要求命中 {len(cov['req_hits'])}/{cov['req_total']}"
                   if cov["req_total"] else "")
        reason = (f"技能覆盖 {coverage:.0%}"
                  f"（简历侧 {(cov['skill_side'] or 0):.0%}"
                  + (f"／岗位侧 {cov['req_side']:.0%}" if cov["req_side"] is not None else "")
                  + f"{req_hit}）")
    reason += f"；语义相似度{semantic:.0%}"
    return _dim(score, reason, missing=coverage is None)


def score_industry(resume, jd) -> Dict:
    """行业经验：目标行业 vs 简历行业"""
    target = (getattr(jd, "target_industry", None) or "").strip()
    actual = (getattr(resume, "industry", None) or "").strip()
    if not target:
        return _dim(NEUTRAL_SCORE, "JD未设目标行业", missing=True)
    if is_placeholder_industry(actual):
        # 「不限行业」是求职偏好不是过往行业，按无数据处理
        return _dim(NEUTRAL_SCORE, "简历行业数据缺失", missing=True)
    if target == actual or target in actual or actual in target:
        return _dim(100.0, f"行业匹配（{actual}）")
    # 粗略相关性：共享关键字
    common = set(target) & set(actual)
    if len(common) >= 2:
        return _dim(80.0, f"行业相近（目标{target} / 简历{actual}）")
    return _dim(40.0, f"行业不符（目标{target} / 简历{actual}）")


def score_stability(resume) -> Dict:
    """工作稳定性：从工作履历算平均任职时长 + 跳槽频率"""
    history = to_json_array(getattr(resume, "company_history", None))
    years_list = []
    for item in history:
        if isinstance(item, dict):
            y = parse_years(item.get("years") or item.get("duration"))
        else:
            y = parse_years(item)
        if y >= 0:
            years_list.append(y)
    if not years_list:
        # 履历缺失时退回总年限粗判
        total_years = parse_years(getattr(resume, "experience_years", None))
        if total_years < 0:
            return _dim(NEUTRAL_SCORE, "工作履历数据缺失", missing=True)
        return _dim(NEUTRAL_SCORE, f"仅有总年限{total_years:g}年，无履历明细", missing=True)

    avg = sum(years_list) / len(years_list)
    job_count = len(years_list)
    if avg >= 3:
        score = 100.0
    elif avg >= 2:
        score = 85.0
    elif avg >= 1:
        score = 70.0
    else:
        score = 50.0
    # 跳槽过频扣分
    if job_count >= 5:
        score -= (job_count - 4) * 10
    reason = f"平均任职{avg:.1f}年，{job_count}段经历"
    if job_count >= 5:
        reason += "（跳槽较频繁）"
    return _dim(score, reason)


def score_salary_location(resume, jd) -> Dict:
    """薪资地点：薪资区间重叠 + 地点一致性"""
    checks = []

    # 薪资
    jd_salary = parse_salary_range(getattr(jd, "salary_range", None))
    resume_salary = parse_salary_range(getattr(resume, "expected_salary", None))
    if jd_salary and resume_salary:
        jmin, jmax = jd_salary
        rmin, rmax = resume_salary
        # 区间是否重叠
        if rmin <= jmax and rmax >= jmin:
            checks.append((100.0, f"薪资匹配（期望{resume.expected_salary} / 岗位{jd.salary_range}）"))
        elif rmin > jmax:
            checks.append((50.0, f"期望偏高（期望{resume.expected_salary} / 岗位{jd.salary_range}）"))
        else:
            checks.append((70.0, f"期望低于岗位预算（期望{resume.expected_salary}）"))
    else:
        checks.append((NEUTRAL_SCORE, "薪资数据缺失"))

    # 地点
    jd_loc = (getattr(jd, "work_location", None) or "").strip()
    resume_loc = (getattr(resume, "expected_location", None) or "").strip()
    if jd_loc and resume_loc:
        if jd_loc in resume_loc or resume_loc in jd_loc:
            checks.append((100.0, f"地点匹配（{resume_loc}）"))
        else:
            checks.append((40.0, f"地点不符（期望{resume_loc} / 岗位{jd_loc}）"))
    else:
        checks.append((NEUTRAL_SCORE, "地点数据缺失"))

    total = sum(c[0] for c in checks) / len(checks)
    missing = all(c[0] == NEUTRAL_SCORE for c in checks)
    return _dim(total, "；".join(c[1] for c in checks), missing=missing)


def get_weights(jd) -> Dict[str, float]:
    """从 JD 读取五维权重，归一化到合计100"""
    raw = {
        "hard": getattr(jd, "weight_hard", 20),
        "skill": getattr(jd, "weight_skill", 35),
        "industry": getattr(jd, "weight_industry", 15),
        "stability": getattr(jd, "weight_stability", 10),
        "salary_location": getattr(jd, "weight_salary_location", 20),
    }
    total = sum(v for v in raw.values() if v and v > 0)
    if total <= 0:
        raw = {"hard": 20, "skill": 35, "industry": 15, "stability": 10, "salary_location": 20}
        total = 100
    return {k: (v / total * 100 if v and v > 0 else 0.0) for k, v in raw.items()}


def score_resume(jd_text: str, resume, jd, semantic: float = 0.5) -> Dict:
    """对单份简历做五维加权打分

    返回：
    {
      "score": 加权总分,
      "dimensions": {维度key: {label, score, reason, missing, weight}},
      "weights": {维度key: 权重百分比}
    }
    """
    skills = to_json_array(getattr(resume, "skills", None))
    dims = {
        "hard": score_hard(resume, jd),
        "skill": score_skill(jd_text, semantic, skills,
                             getattr(resume, "raw_text", "") or "",
                             getattr(jd, "tags", None)),
        "industry": score_industry(resume, jd),
        "stability": score_stability(resume),
        "salary_location": score_salary_location(resume, jd),
    }
    weights = get_weights(jd)
    total = sum(dims[k]["score"] * weights[k] / 100 for k in dims)
    for k in dims:
        dims[k]["weight"] = round(weights[k], 1)
        dims[k]["label"] = DIMENSION_LABELS[k]
    return {
        "score": round(total, 1),
        "dimensions": dims,
        "weights": {k: round(v, 1) for k, v in weights.items()},
    }
