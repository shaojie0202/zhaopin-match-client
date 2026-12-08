"""去重服务 - 筛重 + 比对分析

筛重口径（V2.4）：姓名、电话、邮箱任一项一致即判为疑似重复，全部拦下交人工。
完全重复（文件哈希一致 / 文本相似度≥0.98）单独归为 exact 组。
绝不自动删除、绝不自动归集——保留哪份由人工决定。
"""
import json
import re
from typing import List, Dict, Optional

from app.core.config import DEDUPE_EXACT_THRESHOLD, DEDUPE_SUSPECT_THRESHOLD
from app.services.embedding_service import embedding_service
from app.utils.text import normalize_text, mask_phone, mask_email, undo_double_char


def _undo_pairs(s: str) -> str:
    """把相邻成对字符还原为单个：齐齐利利华华 → 齐利华 / 1778866… → 1786…"""
    out = []
    i = 0
    while i < len(s):
        if i + 1 < len(s) and s[i] == s[i + 1]:
            out.append(s[i])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def _field_clean(value) -> str:
    """字段级清洗：还原智联 PDF 双字重复的姓名/电话短字段。

    两种脏数据模式：
      姓名「齐齐利利华华」—— 全部字符相邻成对；
      电话「17***********（已脱敏）」—— 首字符单独，其后每个字符成对。
    用精确成对判断，避免误伤「欧阳娜娜」这类正常姓名。
    """
    s = str(value or "")
    if not s:
        return ""
    s = re.sub(r"[\s()（）\-]", "", s)
    if s.startswith("+86"):
        s = s[3:]
    # 模式一：整串相邻成对（偶数长度，每对都相同）
    if len(s) >= 4 and len(s) % 2 == 0 and all(s[i] == s[i + 1] for i in range(0, len(s), 2)):
        return _undo_pairs(s)
    # 模式二：首字符单独，后面全部相邻成对（粘连电话，仅数字，避免误伤「李娜娜」这类正常姓名）
    if (s.isdigit() and len(s) >= 7 and (len(s) - 1) % 2 == 0
            and all(s[i] == s[i + 1] for i in range(1, len(s), 2))):
        return s[0] + _undo_pairs(s[1:])
    return s


def _text_similarity(a: str, b: str) -> float:
    """基于集合 Jaccard 的快速文本相似度（字符级）"""
    a_set, b_set = set(normalize_text(a)), set(normalize_text(b))
    if not a_set or not b_set:
        return 0.0
    return len(a_set & b_set) / len(a_set | b_set)


def _norm_phone(value) -> str:
    s = _field_clean(value)
    # 只接受合法 11 位手机号；粘连串经 _field_clean 还原后应为此长度
    if re.fullmatch(r"1[3-9]\d{9}", s):
        return s
    # 超长串兜底：从里面找出第一个合法 11 位号码
    m = re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", s)
    return m.group() if m else s


def _norm_email(value) -> str:
    return str(value or "").strip().lower()


def _norm_name(value) -> str:
    return _field_clean(value)


def identity_hits(r1, r2) -> List[Dict]:
    """按姓名 / 电话 / 邮箱逐项比对，返回命中的字段明细"""
    hits = []
    pairs = [
        ("姓名", "name", _norm_name, lambda v: v or "—"),
        ("电话", "phone", _norm_phone, mask_phone),
        ("邮箱", "email", _norm_email, mask_email),
    ]
    for label, attr, norm, display in pairs:
        v1, v2 = norm(getattr(r1, attr, None)), norm(getattr(r2, attr, None))
        matched = bool(v1 and v2 and v1 == v2)
        hits.append({
            "field": label,
            "key": attr,
            "matched": matched,
            "left": display(getattr(r1, attr, None)),
            "right": display(getattr(r2, attr, None)),
        })
    return hits


def is_suspect(r1, r2) -> bool:
    """姓名 / 电话 / 邮箱任一项一致即为疑似重复"""
    return any(h["matched"] for h in identity_hits(r1, r2))


def _same_content(r1, r2) -> bool:
    """正文哈希一致：同一份简历的重排版/跨站重下（V2.11）

    文件哈希只能抓「一模一样的文件」；同一个人把简历重新导出、或从另一个站点
    下载，文件必然不同，但正文一样。正文哈希剔掉站点页眉后比对，才抓得住这种情况。
    """
    h1 = getattr(r1, "content_hash", None)
    return bool(h1 and h1 == getattr(r2, "content_hash", None))


def _is_exact(r1, r2) -> bool:
    hash_match = bool(r1.file_hash and r1.file_hash == r2.file_hash)
    content_match = _same_content(r1, r2)
    text_sim = _text_similarity(r1.raw_text or "", r2.raw_text or "")
    return hash_match or content_match or text_sim >= DEDUPE_EXACT_THRESHOLD


def _completeness(r) -> int:
    """解析完整度，用于给出保留建议"""
    fields = ("name", "phone", "email", "skills", "experience_years",
              "education", "industry", "company_history", "expected_salary")
    score = sum(1 for f in fields if getattr(r, f, None))
    if (getattr(r, "parse_status", None) or "") == "success":
        score += 3
    return score


def analyze_group(resumes: List) -> Dict:
    """生成一组疑似重复的逐字段比对分析与保留建议"""
    items = []
    for r in resumes:
        items.append({
            "resume_id": r.id,
            "name": getattr(r, "name", None) or getattr(r, "file_name", None),
            "file_name": getattr(r, "file_name", None),
            "phone": mask_phone(getattr(r, "phone", None)),
            "email": mask_email(getattr(r, "email", None)),
            "education": getattr(r, "education", None),
            "experience_years": getattr(r, "experience_years", None),
            "industry": getattr(r, "industry", None),
            "source_channel": getattr(r, "source_channel", None),
            "created_at": str(getattr(r, "created_at", None)) if getattr(r, "created_at", None) else None,
            "parse_status": getattr(r, "parse_status", None),
            "completeness": _completeness(r),
            "library": getattr(r, "library", None),
            "jd_id": getattr(r, "jd_id", None),
            "content_fp": (getattr(r, "content_hash", None) or "")[:8],
        })

    comparisons = []
    for i in range(len(resumes)):
        for j in range(i + 1, len(resumes)):
            hits = identity_hits(resumes[i], resumes[j])
            sim = _text_similarity(resumes[i].raw_text or "", resumes[j].raw_text or "")
            differences = []
            for attr, label in (("education", "学历"), ("experience_years", "工作年限"),
                                ("industry", "行业"), ("source_channel", "来源")):
                a, b = getattr(resumes[i], attr, None), getattr(resumes[j], attr, None)
                if str(a or "") != str(b or ""):
                    differences.append(f"{label}：{a or '空'} / {b or '空'}")
            comparisons.append({
                "left_id": resumes[i].id,
                "right_id": resumes[j].id,
                "matched_fields": [h["field"] for h in hits if h["matched"]],
                "fields": hits,
                "text_similarity": round(sim, 3),
                "same_content": _same_content(resumes[i], resumes[j]),
                "differences": differences[:6],
            })

    ranked = sorted(resumes, key=lambda r: -_completeness(r))
    recommend = ranked[0].id if ranked else None
    all_matched = sorted({h["field"] for c in comparisons for h in c["fields"] if h["matched"]})
    reason = ("命中身份字段：" + "、".join(all_matched)) if all_matched else "内容高度雷同"
    return {
        "items": items,
        "comparisons": comparisons,
        "recommend": recommend,
        "recommend_reason": reason + "；建议保留解析完整度最高的一份，其余交人工确认",
    }


def scan_duplicates(resumes: List) -> Dict:
    """扫描简历库，返回两层去重结果（兼容旧接口）"""
    exact_groups = []
    suspect_groups = []

    assigned = set()
    for i, r1 in enumerate(resumes):
        if r1.id in assigned:
            continue
        group = [r1]
        for j in range(i + 1, len(resumes)):
            r2 = resumes[j]
            if r2.id in assigned:
                continue
            if _is_exact(r1, r2):
                group.append(r2)
                assigned.add(r2.id)
        if len(group) > 1:
            exact_groups.append({"resumes": group, "similarity": 1.0})

    remaining = [r for r in resumes if r.id not in assigned]
    suspect_assigned = set()
    for i, r1 in enumerate(remaining):
        if r1.id in suspect_assigned:
            continue
        group = [r1]
        match_field = None
        for j in range(i + 1, len(remaining)):
            r2 = remaining[j]
            if r2.id in suspect_assigned:
                continue
            # 强标识优先：电话 > 邮箱 > 姓名，与旧接口的 match_field 取值保持一致
            priority = {"phone": 0, "email": 1, "name": 2}
            hits = sorted(
                (h["key"] for h in identity_hits(r1, r2) if h["matched"]),
                key=lambda k: priority.get(k, 9),
            )
            sim = _text_similarity(r1.raw_text or "", r2.raw_text or "")
            if hits or sim >= DEDUPE_SUSPECT_THRESHOLD:
                group.append(r2)
                suspect_assigned.add(r2.id)
                match_field = match_field or (hits[0] if hits else f"文本相似度({sim:.2f})")
        if len(group) > 1:
            suspect_groups.append({
                "resumes": group,
                "match_field": match_field,
                "similarity": None,
            })
            suspect_assigned.add(r1.id)

    for g in exact_groups:
        g["analysis"] = analyze_group(g["resumes"])
    for g in suspect_groups:
        g["analysis"] = analyze_group(g["resumes"])

    return {
        "exact_groups": exact_groups,
        "suspect_groups": suspect_groups,
        "total_resumes": len(resumes),
    }


def match_against_library(new_resume, existing: List) -> List[Dict]:
    """新简历入库即时筛重：返回命中它的已有简历及比对明细

    V2.11 增加正文哈希命中：身份字段一个都对不上、但正文完全一致（同一个人重排版
    或跨招聘网站重下），同样拦下来交人工，不能因为姓名写法不同就放过。
    """
    hits = []
    for old in existing:
        fields = identity_hits(new_resume, old)
        matched = [h["field"] for h in fields if h["matched"]]
        same_content = _same_content(new_resume, old)
        if not matched and not same_content:
            continue
        hits.append({
            "resume": old,
            "matched_fields": matched + (["正文一致"] if same_content else []),
            "fields": fields,
            "same_content": same_content,
            "text_similarity": round(
                _text_similarity(new_resume.raw_text or "", old.raw_text or ""), 3
            ),
        })
    return hits


def analysis_from_hits(new_resume, hits: List[Dict]) -> Dict:
    """把新简历与命中项的比对结果整理成可持久化的分析 JSON"""
    members = [new_resume] + [h["resume"] for h in hits]
    base = analyze_group(members)
    comparisons = []
    for h in hits:
        comparisons.append({
            "left_id": new_resume.id,
            "right_id": h["resume"].id,
            "matched_fields": h["matched_fields"],
            "fields": h["fields"],
            "text_similarity": h["text_similarity"],
            "same_content": h.get("same_content", False),
        })
    base["comparisons"] = comparisons
    base["recommend"] = new_resume.id
    base["recommend_reason"] = (
        "新简历命中已有简历的：" + "、".join(sorted({f for h in hits for f in h["matched_fields"]}))
        + "。由人工确认是否同一人，系统不自动合并。"
    )
    return base
