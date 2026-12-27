"""导出服务 - Excel/CSV 报告"""
import io
from typing import List, Dict
import pandas as pd


def export_matching_report(results: List[Dict], fmt: str = "xlsx") -> bytes:
    """导出匹配报告"""
    rows = []
    for item in results:
        resume = item["resume"]
        rows.append({
            "排名": item.get("rank", ""),
            "姓名": resume.name or "",
            "手机号": resume.phone or "",
            "邮箱": resume.email or "",
            "匹配分数": item.get("score", ""),
            "命中技能": "、".join(item.get("matched_skills", [])),
            "工作年限": resume.experience_years or 0,
            "学历": resume.education or "",
            "匹配理由": item.get("reason", ""),
        })
    return _dataframe_to_bytes(pd.DataFrame(rows), fmt)


def export_dedupe_report(exact_groups: List[Dict], suspect_groups: List[Dict], fmt: str = "xlsx") -> bytes:
    """导出去重报告"""
    rows = []
    for g in exact_groups:
        for r in g["resumes"]:
            rows.append({
                "分组类型": "完全重复",
                "组相似度": g.get("similarity", ""),
                "简历ID": r.id,
                "姓名": r.name or "",
                "手机号": r.phone or "",
                "邮箱": r.email or "",
                "匹配字段": "",
                "处理状态": r.duplicate_status,
            })
    for g in suspect_groups:
        for r in g["resumes"]:
            rows.append({
                "分组类型": "疑似同人",
                "组相似度": "",
                "简历ID": r.id,
                "姓名": r.name or "",
                "手机号": r.phone or "",
                "邮箱": r.email or "",
                "匹配字段": g.get("match_field", ""),
                "处理状态": r.duplicate_status,
            })
    return _dataframe_to_bytes(pd.DataFrame(rows), fmt)


def _dataframe_to_bytes(df: pd.DataFrame, fmt: str) -> bytes:
    buf = io.BytesIO()
    if fmt == "csv":
        df.to_csv(buf, index=False, encoding="utf-8-sig")
    else:
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="报告")
    return buf.getvalue()
