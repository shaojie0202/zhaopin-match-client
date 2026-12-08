"""月度招聘报告（V2.9）

输入：一个自然月（YYYY-MM）
输出：一份可直接阅读的招聘月度报告数据结构 + 规则生成的诊断结论

设计原则：
- 纯规则统计，不调模型，任何数字都能回溯到库里的行，可复核、可复现
- 口径固定写在 `data_note` 里，避免「这个数怎么算的」反复解释
- 诊断结论按「现象 → 依据 → 建议」三段写，不给空话

月度口径（与库内字段一一对应）：
- 新增简历：resumes.created_at 落在本月
- 有效简历：library != '重复丢弃'
- 已判档：grade ∈ S/A/B/C 且 match_score 非空
- 进入候选人库：library == '候选人库'
- 面试：interviews.scheduled_at 落在本月
"""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.interview import Interview
from app.models.jd import JD
from app.models.resume import Resume

GRADE_ORDER = ["S", "A", "B", "C"]
GRADE_LABEL = {"S": "S 优秀", "A": "A 可用", "B": "B 备选", "C": "C 不匹配"}
DUP_LIB = "重复丢弃"
CAND_LIB = "候选人库"
TALENT_LIB = "人才库"


# ---------------------------------------------------------------------------
# 时间工具
# ---------------------------------------------------------------------------
def parse_month(month: Optional[str]) -> Tuple[int, int]:
    """'2026-12' → (2026, 12)；非法或缺省时退回本月"""
    if month:
        try:
            y, m = month.split("-")[:2]
            y, m = int(y), int(m)
            if 1 <= m <= 12 and 1990 <= y <= 2999:
                return y, m
        except (ValueError, AttributeError):
            pass
    today = datetime.now()
    return today.year, today.month


def month_bounds(year: int, month: int) -> Tuple[datetime, datetime]:
    start = datetime(year, month, 1)
    end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
    return start, end


def prev_month(year: int, month: int) -> Tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _pct(a: float, b: float) -> Optional[float]:
    if not b:
        return None
    return round(a * 100.0 / b, 1)


def _delta(cur: float, prev: float) -> Optional[float]:
    if prev in (0, None):
        return None
    return round((cur - prev) * 100.0 / prev, 1)


# ---------------------------------------------------------------------------
# 单月取数
# ---------------------------------------------------------------------------
def _load_month(db: Session, year: int, month: int) -> Dict:
    start, end = month_bounds(year, month)
    rows = (
        db.query(Resume)
        .filter(Resume.created_at >= start, Resume.created_at < end)
        .all()
    )
    interviews = (
        db.query(Interview)
        .filter(Interview.scheduled_at >= start, Interview.scheduled_at < end)
        .all()
    )
    jds = db.query(JD).all()
    return {"start": start, "end": end, "resumes": rows, "interviews": interviews, "jds": jds}


def _interview_resume_ids(interviews: List[Interview]) -> set:
    return {i.resume_id for i in interviews if i.resume_id}


# ---------------------------------------------------------------------------
# 各板块统计
# ---------------------------------------------------------------------------
def _funnel(resumes: List[Resume], interview_ids: set) -> List[Dict]:
    total = len(resumes)
    valid = [r for r in resumes if (r.library or "") != DUP_LIB]
    parsed = [r for r in valid if (r.parse_status or "") == "success"]
    graded = [r for r in parsed if (r.grade in GRADE_ORDER) and r.match_score is not None]
    cand = [r for r in graded if (r.library or "") == CAND_LIB]
    invited = [r for r in graded if r.id in interview_ids]
    done = [r for r in graded if r.id in interview_ids]

    stages = [
        ("新增简历", total),
        ("去重后有效", len(valid)),
        ("完成解析", len(parsed)),
        ("已判档", len(graded)),
        ("进入候选人库", len(cand)),
        ("已安排面试", len(invited)),
    ]
    out, prev_n = [], None
    for label, n in stages:
        out.append({
            "stage": label,
            "count": n,
            "convert": _pct(n, total) if total else None,
            "step": _pct(n, prev_n) if prev_n else None,
        })
        prev_n = n
    return out


def _grades(resumes: List[Resume]) -> Dict:
    valid = [r for r in resumes if (r.library or "") != DUP_LIB]
    graded = [r for r in valid if (r.grade in GRADE_ORDER) and r.match_score is not None]
    scores = [r.match_score for r in graded]
    confs = [r.bars_confidence for r in graded if r.bars_confidence]
    dist = []
    for g in GRADE_ORDER:
        n = sum(1 for r in graded if r.grade == g)
        dist.append({
            "grade": g,
            "label": GRADE_LABEL[g],
            "count": n,
            "share": _pct(n, len(graded)),
        })
    return {
        "graded": len(graded),
        "ungraded": len(valid) - len(graded),
        "dist": dist,
        "s_plus_a": sum(1 for r in graded if r.grade in ("S", "A")),
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        "median_score": round(statistics.median(scores), 1) if scores else None,
        "best_score": max(scores) if scores else None,
        "avg_confidence": round(sum(confs) / len(confs), 1) if confs else None,
        "veto": sum(1 for r in valid if r.bars_veto),
        "a_ratio": _pct(sum(1 for r in graded if r.grade in ("S", "A")), len(graded)),
        "c_ratio": _pct(sum(1 for r in graded if r.grade == "C"), len(graded)),
    }


def _positions(jds: List[JD], resumes: List[Resume], interviews: List[Interview]) -> List[Dict]:
    valid = [r for r in resumes if (r.library or "") != DUP_LIB]
    out = []
    for jd in jds:
        mine = [r for r in valid if r.jd_id == jd.id]
        graded = [r for r in mine if (r.grade in GRADE_ORDER) and r.match_score is not None]
        scores = [r.match_score for r in graded]
        a_plus = [r for r in graded if r.grade in ("S", "A")]
        usable = [r for r in graded if (r.library or "") == CAND_LIB]
        ivs = [i for i in interviews if i.jd_id == jd.id]
        need = jd.headcount or 0
        gap = max(0, need - len(a_plus))
        out.append({
            "id": jd.id,
            "title": jd.title,
            "headcount": need,
            "resumes": len(mine),
            "graded": len(graded),
            "a_plus": len(a_plus),
            "usable": len(usable),
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "best_score": max(scores) if scores else None,
            "interviews": len(ivs),
            "gap": gap,
            "status": "已满足" if need and len(a_plus) >= need else ("无候选" if not mine else "缺口"),
        })
    out.sort(key=lambda x: (-(x["gap"] or 0), -(x["resumes"] or 0)))
    return out


def _channels(resumes: List[Resume]) -> List[Dict]:
    """分来源统计：量、重复率、质量（A 以上/均分）、转化（进入分级库）"""
    grouped: Dict[str, List[Resume]] = {}
    for r in resumes:
        key = (r.source_channel or "未标注").strip() or "未标注"
        grouped.setdefault(key, []).append(r)

    valid_total = sum(
        1 for r in resumes if (r.library or "") != DUP_LIB
    )
    out = []
    for name, all_rs in grouped.items():
        valid = [r for r in all_rs if (r.library or "") != DUP_LIB]
        if not valid:
            continue  # 该来源本月只带来重复简历，不单列
        graded = [r for r in valid if (r.grade in GRADE_ORDER) and r.match_score is not None]
        scores = [r.match_score for r in graded]
        to_lib = [r for r in valid if (r.library or "") in ("候选人库", "人才库")]
        out.append({
            "channel": name,
            "count": len(valid),
            "share": _pct(len(valid), valid_total),
            "duplicates": len(all_rs) - len(valid),
            "dup_rate": _pct(len(all_rs) - len(valid), len(all_rs)),
            "a_plus": sum(1 for r in graded if r.grade in ("S", "A")),
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "to_lib": len(to_lib),
            "lib_rate": _pct(len(to_lib), len(valid)),
        })
    out.sort(key=lambda x: -x["count"])
    return out


def _interviews(interviews: List[Interview]) -> Dict:
    by_round: Dict[str, int] = {}
    by_status: Dict[str, int] = {}
    results = {"通过": 0, "不通过": 0, "待定": 0}
    for i in interviews:
        by_round[i.round or "未标注"] = by_round.get(i.round or "未标注", 0) + 1
        by_status[i.status or "未标注"] = by_status.get(i.status or "未标注", 0) + 1
        if i.result in results:
            results[i.result] += 1
    judged = results["通过"] + results["不通过"]
    return {
        "total": len(interviews),
        "by_round": [{"name": k, "count": v} for k, v in sorted(by_round.items(), key=lambda x: -x[1])],
        "by_status": [{"name": k, "count": v} for k, v in sorted(by_status.items(), key=lambda x: -x[1])],
        "results": results,
        "pass_rate": _pct(results["通过"], judged) if judged else None,
        "pending_result": results["待定"],
    }


# ---------------------------------------------------------------------------
# 诊断结论（现象 → 依据 → 建议）
# ---------------------------------------------------------------------------
def _findings(m: Dict, year: int, month: int) -> List[Dict]:
    out: List[Dict] = []
    kpi, grades, positions = m["kpi"], m["grades"], m["positions"]
    channels, ivs = m["channels"], m["interviews"]

    def add(level: str, title: str, detail: str, suggestion: str):
        out.append({"level": level, "title": title, "detail": detail, "suggestion": suggestion})

    if kpi["resumes_new"] == 0:
        add("risk", "本月没有新增简历",
            f"{year}年{month}月简历表零新增，招聘处于停滞状态。",
            "先确认导入渠道是否断流（批量导入/招聘网站/内推），再决定是否补渠道投放。")

    empty_jd = [p for p in positions if p["resumes"] == 0]
    if empty_jd:
        names = "、".join(p["title"] for p in empty_jd[:4])
        add("risk", f"{len(empty_jd)} 个在招岗位本月零简历",
            f"零投递岗位：{names}。岗位开着但无人投，等于空转。",
            "先看岗位要求是否过窄（学历/证书/年限），必要时放宽硬条件或换渠道定向找。")

    gap_jd = [p for p in positions if p["headcount"] and p["a_plus"] < p["headcount"]]
    if gap_jd:
        total_gap = sum(p["headcount"] - p["a_plus"] for p in gap_jd)
        names = "、".join(f"{p['title']}缺 {p['headcount'] - p['a_plus']}" for p in gap_jd[:4])
        add("warn", f"按 A 级以上口径，需求仍有 {total_gap} 人缺口",
            f"{names}。A 级以上才算可推进，B/C 只能算蓄水。",
            "缺口岗位优先从人才库（B 级）复筛，或调整岗位画像后重新筛选存量简历。")

    if kpi["duplicates"] and (kpi["dup_rate"] or 0) >= 25:
        add("warn", f"重复简历占比 {kpi['dup_rate']}%，渠道重复投递严重",
            f"本月 {kpi['resumes_new']} 份简历中 {kpi['duplicates']} 份判为重复，净增有效仅 {kpi['resumes_valid']} 份。",
            "同一候选人多头投递时按手机号/邮箱合并，并在导入前先跑筛重，减少无效判档开销。")

    if grades["ungraded"] > 0:
        add("warn", f"{grades['ungraded']} 份有效简历尚未判档",
            "未判档的简历无法进入分级库，也不会出现在候选人库里，属于悬空数据。",
            "在「简历管理」按岗位批量判档，或确认这些简历是否缺关联岗位。")

    if grades["avg_confidence"] is not None and grades["avg_confidence"] < 75:
        add("info", f"平均判档置信度 {grades['avg_confidence']}，低于 75",
            "置信度低说明档位一致性或证据覆盖不足，判档结论需要人工复核。",
            "优先复核置信度低于 70 的简历，检查简历原文是否缺关键字段（年限/学历/技能）。")

    if (grades["c_ratio"] or 0) >= 40:
        add("warn", f"C 级占比 {grades['c_ratio']}%，简历池与岗位画像错配",
            f"已判档 {grades['graded']} 人中 C 级 {sum(d['count'] for d in grades['dist'] if d['grade'] == 'C')} 人。",
            "要么岗位要求偏高，要么渠道带来的人不对口。先复核 2–3 份 C 级样本再定调整方向。")

    idle_a = kpi["s_plus_a_not_invited"]
    if idle_a > 0:
        add("risk", f"{idle_a} 名 S/A 级候选人本月未安排面试",
            "高分候选人放着不约，是最容易流失的部分，且越晚约越难约。",
            "本周内把这批人排进面试日程，先用复试提纲过一遍关键点再定面。")

    if ivs["total"] == 0 and kpi["s_plus_a"] > 0:
        add("risk", "本月没有面试安排",
            f"已有 {kpi['s_plus_a']} 名 S/A 级候选人，但面试日程为空。",
            "按岗位把 S/A 候选人排面，避免简历堆在库里空转。")

    pending = ivs["pending_result"]
    if pending > 0:
        add("info", f"{pending} 场面试结果未回填",
            "结果不回填，漏斗后续环节就没数据，月度报告也失真。",
            "面试当天或次日回填结果，未通过的写清原因，便于后续复盘岗位画像。")

    if kpi["parse_failed"] > 0:
        add("warn", f"{kpi['parse_failed']} 份简历解析失败",
            "解析失败意味着原文没进结构化字段，判档只能靠降级手段，分数不可信。",
            "先看是否为扫描件（需 OCR）或加密 PDF，再单独重解析。")

    no_src = next((c for c in channels if c["channel"] == "未标注"), None)
    if no_src and (no_src["share"] or 0) >= 30:
        add("info", f"{no_src['share']}% 的简历没有来源标注",
            "没有来源就无法判断哪个渠道有效，渠道投入只能凭感觉。",
            "在「简历管理」点「识别来源」，系统会按文件名与页眉痕迹自动判定；仍判不出的再人工指定。")

    single = channels[0] if channels else None
    if single and (single["share"] or 0) >= 80 and len(channels) >= 2:
        add("warn", f"来源结构单一：{single['channel']} 占 {single['share']}%",
            f"本月 {single['count']} 份有效简历来自单一渠道，其余渠道合计 {100 - (single['share'] or 0)}%。"
            "单一渠道一旦断流或涨价，招聘会立刻停摆。",
            "补第二渠道并做小规模试投；同时对比各来源的 A 以上占比，把预算往转化高的渠道挪。")

    if not out:
        add("good", "本月招聘流程运转正常，未发现明显堵点",
            "简历、判档、分级、面试各环节均有数据流转，没有悬空或积压。",
            "保持当前节奏，重点跟踪 S/A 候选人的面试转化。")
    return out


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def monthly(db: Session, month: Optional[str] = None) -> Dict:
    year, mon = parse_month(month)
    data = _load_month(db, year, mon)
    resumes, interviews, jds = data["resumes"], data["interviews"], data["jds"]
    iv_ids = _interview_resume_ids(interviews)

    valid = [r for r in resumes if (r.library or "") != DUP_LIB]
    grades = _grades(resumes)
    positions = _positions(jds, resumes, interviews)
    channels = _channels(resumes)
    ivs = _interviews(interviews)

    invited_ids = iv_ids
    s_plus_a = grades["s_plus_a"]
    idle = sum(1 for r in valid
               if r.grade in ("S", "A") and r.id not in invited_ids)

    kpi = {
        "resumes_new": len(resumes),
        "resumes_valid": len(valid),
        "duplicates": len(resumes) - len(valid),
        "dup_rate": _pct(len(resumes) - len(valid), len(resumes)),
        "parse_failed": sum(1 for r in valid if (r.parse_status or "") != "success"),
        "graded": grades["graded"],
        "s_plus_a": s_plus_a,
        "s_plus_a_not_invited": idle,
        "to_candidate_lib": sum(1 for r in valid if (r.library or "") == CAND_LIB),
        "to_talent_lib": sum(1 for r in valid if (r.library or "") == TALENT_LIB),
        "positions_active": len([p for p in positions if p["headcount"] or p["resumes"]]),
        "positions_new": len([j for j in jds
                              if j.created_at and data["start"] <= j.created_at < data["end"]]),
        "headcount_total": sum(p["headcount"] for p in positions),
        "interviews": ivs["total"],
    }

    # 环比：上月同口径
    py, pm = prev_month(year, mon)
    pdata = _load_month(db, py, pm)
    pvalid = [r for r in pdata["resumes"] if (r.library or "") != DUP_LIB]
    p_grades = _grades(pdata["resumes"])
    mom = {
        "month": f"{py}-{pm:02d}",
        "resumes_new": {"cur": len(resumes), "prev": len(pdata["resumes"]),
                        "delta": _delta(len(resumes), len(pdata["resumes"]))},
        "resumes_valid": {"cur": len(valid), "prev": len(pvalid),
                          "delta": _delta(len(valid), len(pvalid))},
        "s_plus_a": {"cur": s_plus_a, "prev": p_grades["s_plus_a"],
                     "delta": _delta(s_plus_a, p_grades["s_plus_a"])},
        "interviews": {"cur": ivs["total"], "prev": len(pdata["interviews"]),
                       "delta": _delta(ivs["total"], len(pdata["interviews"]))},
        "has_data": bool(pdata["resumes"] or pdata["interviews"]),
    }

    report = {
        "period": {"year": year, "month": mon, "label": f"{year}年{mon}月",
                   "value": f"{year}-{mon:02d}"},
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kpi": kpi,
        "funnel": _funnel(resumes, iv_ids),
        "grades": grades,
        "positions": positions,
        "channels": channels,
        "interviews": ivs,
        "mom": mom,
        "data_note": "口径：新增简历按 created_at 计；有效简历剔除重复丢弃；"
                     "已判档需 grade 属 S/A/B/C 且有适配分；面试按 scheduled_at 计。",
    }
    report["findings"] = _findings(report, year, mon)
    report["risk_count"] = sum(1 for f in report["findings"] if f["level"] == "risk")
    report["warn_count"] = sum(1 for f in report["findings"] if f["level"] == "warn")
    report["summary"] = _summary(report)
    report["verdict"] = _verdict(report)
    report["text"] = to_text(report)
    return report


def to_text(r: Dict) -> str:
    """纯文本版报告：与页面同源，便于复制到微信 / Word"""
    p, k, g, iv = r["period"], r["kpi"], r["grades"], r["interviews"]
    L: List[str] = []
    L.append(f"【{p['label']} 招聘月度报告】")
    L.append(f"生成时间：{r['generated_at']}")
    L.append("")
    L.append(f"结论：{r['verdict']['text']}")
    L.append(r["summary"])
    L.append("")
    L.append("一、本月数据")
    L.append(f"  新增简历 {k['resumes_new']} 份｜有效 {k['resumes_valid']} 份｜重复 {k['duplicates']} 份（{k['dup_rate']}%）")
    L.append(f"  已判档 {k['graded']} 人｜S/A 级 {k['s_plus_a']} 人｜进入候选人库 {k['to_candidate_lib']} 人｜人才库 {k['to_talent_lib']} 人")
    L.append(f"  在招岗位 {k['positions_active']} 个｜合计需求 {k['headcount_total']} 人｜新开岗位 {k['positions_new']} 个")
    L.append(f"  面试安排 {k['interviews']} 场")
    L.append("")
    if g["graded"]:
        L.append("二、分级与质量")
        for d in g["dist"]:
            L.append(f"  {d['label']}：{d['count']} 人（{d['share']}%）")
        L.append(f"  平均适配分 {g['avg_score']}｜中位 {g['median_score']}｜最高 {g['best_score']}")
        if g["avg_confidence"] is not None:
            L.append(f"  平均判档置信度 {g['avg_confidence']}｜硬门槛否决 {g['veto']} 人｜未判档 {g['ungraded']} 份")
        L.append("")
    if r["positions"]:
        L.append("三、分岗位")
        for x in r["positions"]:
            L.append(f"  {x['title']}：简历 {x['resumes']}｜A 以上 {x['a_plus']}｜需求 {x['headcount']}"
                     f"｜缺口 {x['gap']}｜平均分 {x['avg_score'] if x['avg_score'] is not None else '—'}"
                     f"｜面试 {x['interviews']}｜{x['status']}")
        L.append("")
    if r["channels"]:
        L.append("四、渠道来源")
        for c in r["channels"]:
            L.append(f"  {c['channel']}：{c['count']} 份（{c['share']}%）｜重复 {c['duplicates']}"
                     f"｜A 以上 {c['a_plus']}"
                     f"｜平均分 {c['avg_score'] if c['avg_score'] is not None else '—'}"
                     f"｜入库 {c['to_lib']}（{c['lib_rate']}%）")
        L.append("")
    L.append("五、面试进展")
    if iv["total"]:
        L.append(f"  场次 {iv['total']}｜" + "、".join(f"{b['name']} {b['count']}" for b in iv["by_round"]))
        L.append("  状态：" + "、".join(f"{b['name']} {b['count']}" for b in iv["by_status"]))
        L.append(f"  结果：通过 {iv['results']['通过']}｜不通过 {iv['results']['不通过']}｜待定 {iv['results']['待定']}"
                 + (f"｜通过率 {iv['pass_rate']}%" if iv["pass_rate"] is not None else ""))
    else:
        L.append("  本月无面试安排")
    L.append("")
    L.append("六、问题与建议")
    for i, f in enumerate(r["findings"], 1):
        tag = {"risk": "【急】", "warn": "【关注】", "info": "【提示】", "good": "【正常】"}.get(f["level"], "")
        L.append(f"  {i}. {tag}{f['title']}")
        L.append(f"     {f['detail']}")
        L.append(f"     建议：{f['suggestion']}")
    if r["mom"]["has_data"]:
        L.append("")
        L.append(f"七、环比（对比 {r['mom']['month']}）")
        for name, key in (("新增简历", "resumes_new"), ("有效简历", "resumes_valid"),
                          ("S/A 级", "s_plus_a"), ("面试场次", "interviews")):
            m = r["mom"][key]
            d = f"{m['delta']:+.1f}%" if m["delta"] is not None else "上月无数据"
            L.append(f"  {name}：{m['cur']} vs {m['prev']}（{d}）")
    L.append("")
    L.append(f"口径说明：{r['data_note']}")
    return "\n".join(L)


def _summary(r: Dict) -> str:
    p, k, g = r["period"], r["kpi"], r["grades"]
    if k["resumes_new"] == 0:
        return f"{p['label']}没有新增简历，招聘未产生新的输入，本月报表只反映存量数据。"
    parts = [
        f"{p['label']}新增简历 {k['resumes_new']} 份",
        f"去重后有效 {k['resumes_valid']} 份（重复 {k['duplicates']} 份，重复率 {k['dup_rate']}%）",
    ]
    if g["graded"]:
        parts.append(
            f"判档完成 {g['graded']} 人：S/A 级 {g['s_plus_a']} 人、B 级 "
            f"{sum(d['count'] for d in g['dist'] if d['grade'] == 'B')} 人、C 级 "
            f"{sum(d['count'] for d in g['dist'] if d['grade'] == 'C')} 人，"
            f"平均适配分 {g['avg_score']}"
        )
    if k["to_candidate_lib"]:
        parts.append(f"进入候选人库 {k['to_candidate_lib']} 人")
    parts.append(f"在招岗位 {k['positions_active']} 个、合计需求 {k['headcount_total']} 人")
    parts.append(f"面试安排 {k['interviews']} 场")
    text = "；".join(parts) + "。"
    if r["risk_count"]:
        text += f"本月有 {r['risk_count']} 项需要立即处理的风险点。"
    elif r["warn_count"]:
        text += f"本月有 {r['warn_count']} 项需要关注的偏差。"
    else:
        text += "流程未发现明显堵点。"
    return text


def _verdict(r: Dict) -> Dict:
    if r["risk_count"] >= 2:
        return {"tone": "risk", "text": "本月招聘存在多处堵点，建议先处理风险项再谈进度"}
    if r["risk_count"] == 1:
        return {"tone": "warn", "text": "整体可推进，但有 1 项风险需要本周处理"}
    if r["warn_count"]:
        return {"tone": "caution", "text": "流程通畅，存在若干偏差，按建议逐条校正即可"}
    return {"tone": "good", "text": "本月招聘运转正常，保持当前节奏"}


def available_months(db: Session, limit: int = 12) -> List[Dict]:
    """有数据的月份列表，倒序；用于前端月份选择"""
    rows = db.query(Resume.created_at).all()
    months = {}
    for (ts,) in rows:
        if not ts:
            continue
        key = f"{ts.year}-{ts.month:02d}"
        months[key] = months.get(key, 0) + 1
    out = [{"value": k, "label": f"{k[:4]}年{int(k[5:])}月", "resumes": v}
           for k, v in sorted(months.items(), reverse=True)]
    cur = datetime.now()
    now = f"{cur.year}-{cur.month:02d}"
    if now not in months:
        out.insert(0, {"value": now, "label": f"{cur.year}年{cur.month}月", "resumes": 0})
    return out[:limit]


# ---------------------------------------------------------------------------
# 模型撰写（一键生成）
# ---------------------------------------------------------------------------
SECTION_TITLES = [
    "本月概览",
    "招聘漏斗与转化",
    "岗位与人才供给",
    "渠道与效率",
    "风险与问题",
    "下月行动建议",
]

AI_TIMEOUT = 300
REPORT_DIR_NAME = "reports"


def _report_dir():
    from app.core.config import APP_DIR
    d = APP_DIR / "data" / REPORT_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def report_path(month: str):
    return _report_dir() / f"{month}.json"


def facts_digest(r: Dict) -> str:
    """喂给模型的事实清单：只用已算好的数字，避免模型自己造数"""
    p, k, g, iv = r["period"], r["kpi"], r["grades"], r["interviews"]
    L = [
        f"报告月份：{p['label']}",
        f"新增简历 {k['resumes_new']} 份，去重后有效 {k['resumes_valid']} 份，"
        f"重复 {k['duplicates']} 份（重复率 {k['dup_rate']}%），解析失败 {k['parse_failed']} 份",
        f"已判档 {k['graded']} 人，S/A 级 {k['s_plus_a']} 人，进入候选人库 {k['to_candidate_lib']} 人，"
        f"人才库 {k['to_talent_lib']} 人",
        f"在招岗位 {k['positions_active']} 个，新开 {k['positions_new']} 个，合计需求 {k['headcount_total']} 人",
    ]
    if g["graded"]:
        dist = "、".join(f"{d['grade']} 级 {d['count']} 人（{d['share']}%）" for d in g["dist"])
        L.append(f"分级分布：{dist}")
        L.append(f"适配分：平均 {g['avg_score']}，中位 {g['median_score']}，最高 {g['best_score']}")
        if g["avg_confidence"] is not None:
            L.append(f"平均判档置信度 {g['avg_confidence']}，硬门槛否决 {g['veto']} 人，未判档 {g['ungraded']} 份")
    L.append("漏斗： " + " → ".join(f"{s['stage']} {s['count']}" for s in r["funnel"]))
    if r["positions"]:
        L.append("分岗位：")
        for x in r["positions"]:
            L.append(f"  - {x['title']}：需求 {x['headcount']} 人，简历 {x['resumes']} 份，"
                     f"A 以上 {x['a_plus']} 人，缺口 {x['gap']}，平均分 "
                     f"{x['avg_score'] if x['avg_score'] is not None else '无'}，"
                     f"面试 {x['interviews']} 场，状态 {x['status']}")
    if r["channels"]:
        L.append("渠道： " + "；".join(
            f"{c['channel']} {c['count']} 份（{c['share']}%，重复 {c['duplicates']} 份，"
            f"A 以上 {c['a_plus']} 人，均分 "
            f"{c['avg_score'] if c['avg_score'] is not None else '无'}，"
            f"入库 {c['to_lib']} 人/{c['lib_rate']}%）" for c in r["channels"]))
    if iv["total"]:
        L.append(f"面试：共 {iv['total']} 场，" +
                 "、".join(f"{b['name']} {b['count']}" for b in iv["by_round"]) +
                 "；状态 " + "、".join(f"{b['name']} {b['count']}" for b in iv["by_status"]) +
                 f"；通过 {iv['results']['通过']}，不通过 {iv['results']['不通过']}，待定 {iv['results']['待定']}")
    else:
        L.append("面试：本月无面试安排")
    if r["mom"]["has_data"]:
        L.append(f"环比（上月 {r['mom']['month']}）：" + "；".join(
            f"{name} {r['mom'][key]['cur']} vs {r['mom'][key]['prev']}" for name, key in
            (("新增简历", "resumes_new"), ("有效简历", "resumes_valid"),
             ("S/A 级", "s_plus_a"), ("面试场次", "interviews"))))
    else:
        L.append("环比：上月无数据，不做环比")
    if r["findings"]:
        L.append("规则体检已发现的问题（可作为分析依据，不要照抄，要合并同类项）：")
        for f in r["findings"]:
            L.append(f"  - [{f['level']}] {f['title']}：{f['detail']}")
    return "\n".join(L)


def build_prompt(r: Dict) -> str:
    facts = facts_digest(r)
    titles = " / ".join(f"## {t}" for t in SECTION_TITLES)
    k = r["kpi"]
    totals = (f"本月全公司合计（凡说总量只能用这几个数）：新增简历 {k['resumes_new']} 份、"
              f"有效简历 {k['resumes_valid']} 份、已判档 {k['graded']} 人、"
              f"S/A 级 {k['s_plus_a']} 人、需求 {k['headcount_total']} 人、面试 {k['interviews']} 场。")
    return f"""你是一家企业的资深招聘负责人，向总经理汇报本月招聘情况。请基于下面的真实数据写一份月度招聘分析报告。

写作要求：
1. 只能使用给定数据，禁止编造任何数字、姓名、公司名、岗位名。数据没覆盖的地方直接写「本期数据未覆盖」，不要猜。
2. {totals}「分岗位」里的数字只属于该岗位，不能当成全公司合计来写。
3. 分级含义：S/A 为可推进，B 为备选，C 为不匹配。引用分级人数时按 S、A、B、C 原样说，不要改写成「高分/中分/低分」。
4. 必须严格按以下六节输出，每节以「## 节名」单独起行，节名与顺序不得改动：
{titles}
5. 每节 2-5 句，能落到数字就写数字，且数字必须与数据完全一致（不四舍五入、不换单位）。不要用「综上所述」「继续努力」「高度重视」这类空话。
6. 分析要给出因果判断，不只是复述数字：例如某岗位有简历但 A 级以上为 0，要明确表态是画像过严还是渠道不对。
7. 「渠道与效率」一节必须逐个来源比较：量、重复率、A 以上占比、平均分、入库转化，并明确说出哪个来源值得加投、哪个来源质量差，不能只说「渠道有待优化」。
8. 最后一节给可执行动作：谁、做什么、什么时间做完。没有依据就写「待补充」，不要凑。
9. 全文 600-900 字，用简体中文。

数据：
{facts}

现在直接输出报告正文（从「## 本月概览」开始，不要任何前言或结语）："""


def split_sections(text: str) -> List[Dict]:
    """把「## 标题」结构的正文切成节；模型跑偏时兜底为一节"""
    import re as _re
    text = (text or "").strip()
    if not text:
        return []
    text = _re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text)
    parts = _re.split(r"\n(?=##\s*)", text)
    out = []
    for chunk in parts:
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _re.match(r"^##\s*(.+?)\s*\n([\s\S]*)$", chunk)
        if m:
            title, body = m.group(1).strip(), m.group(2).strip()
        else:
            title, body = SECTION_TITLES[0], chunk
        body = _re.sub(r"\n{3,}", "\n\n", body)
        if body:
            out.append({"title": title, "body": body})
    # 节名归一到固定清单（模型偶尔改字）
    for i, sec in enumerate(out):
        for t in SECTION_TITLES:
            if t in sec["title"]:
                sec["title"] = t
                break
    order = {t: i for i, t in enumerate(SECTION_TITLES)}
    out.sort(key=lambda s: order.get(s["title"], 99))
    return out


def generate_ai(db: Session, month: Optional[str] = None, save: bool = True,
                on_progress=None, should_stop=None) -> Dict:
    """一键生成：统计 → 组提示词 → 调模型 → 解析成节 → 落盘

    on_progress(pct, msg)：上报阶段进度，供后台任务转成可轮询的百分比；
    should_stop()：返回 True 即在「统计后 / 模型返回后」两处停下，且不落盘。
    两个钩子都是可选的，直接同步调用（不传）时行为与原来完全一致。
    """
    from app.services.llm_service import llm_service
    from app.core.exceptions import AIServiceError

    def step(pct: int, msg: str) -> None:
        if on_progress:
            on_progress(pct, msg)

    step(8, "正在汇总本月简历与去重数据")
    base = monthly(db, month)
    step(40, "已算完漏斗、分级、渠道与岗位缺口")
    value = base["period"]["value"]
    payload = {
        "period": base["period"],
        "base": {k: base[k] for k in ("kpi", "funnel", "grades", "positions",
                                      "channels", "interviews", "mom", "findings",
                                      "summary", "verdict", "risk_count", "warn_count",
                                      "data_note")},
        "fallback_text": base["text"],
        "ai": {"ok": False, "sections": [], "engine": None,
               "generated_at": None, "error": None, "raw": ""},
    }
    cfg = llm_service.current_config()
    engine = {"provider": cfg.get("provider"), "model": cfg.get("model")}

    # 统计阶段就点了取消：不给模型白跑一次
    if should_stop and should_stop():
        payload["cancelled"] = True
        payload["ai"]["error"] = "已取消，本次未调用模型"
        return payload

    try:
        step(45, "模型正在撰写报告正文（本地 7B 约 30–60 秒）")
        raw = llm_service.generate(build_prompt(base), timeout=AI_TIMEOUT)
        step(90, "正在校对数字并拆成六节")
        sections = split_sections(raw)
        if not sections:
            raise AIServiceError("模型返回内容为空或无法解析")
        payload["ai"] = {
            "ok": True,
            "sections": sections,
            "engine": engine,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "error": None,
            "raw": raw.strip(),
            "word_count": len("".join(s["body"] for s in sections)),
        }
    except AIServiceError as e:
        payload["ai"]["error"] = str(e)
    except Exception as e:  # 兜底：任何异常都不能让接口 500
        payload["ai"]["error"] = f"生成失败：{e}"

    # 模型已返回但期间点了取消：结果整份丢弃，不落盘（避免半份报告被当成定稿）
    if should_stop and should_stop():
        payload["cancelled"] = True
        payload["ai"]["ok"] = False
        payload["ai"]["error"] = "已取消，本次生成结果未保存"
        return payload

    if save and payload["ai"]["ok"]:
        try:
            import json as _json
            step(96, "正在保存报告")
            report_path(value).write_text(
                _json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as e:
            payload["ai"]["save_error"] = f"报告保存失败：{e}"
    return payload


def load_saved(month: Optional[str] = None) -> Optional[Dict]:
    """读取上次生成的报告；没有则返回 None"""
    import json as _json
    y, m = parse_month(month)
    p = report_path(f"{y}-{m:02d}")
    if not p.exists():
        return None
    try:
        data = _json.loads(p.read_text(encoding="utf-8"))
        data["saved"] = True
        return data
    except (OSError, ValueError):
        return None
