"""简历来源自动识别（V2.10）

不靠人工选渠道，而是从简历本身找来源痕迹：

  ① 文件名 —— 招聘网站导出的简历几乎都带站点名，如
     「周五郭菁芸_25岁_设备机修工_南阳_智联简历_20382.pdf」
  ② 页眉页脚 —— 导出的 PDF 会带站点专属文案，如智联的
     「支持: 微信 智联App」「简历下载于：2026年09月13日」「点击此处在电脑端查看简历」
  ③ 正文全域 —— 兜底，权重最低

判定采用**加权打分 + 阈值**，而不是命中即判：

  文件名命中站点名        +55
  页眉命中站点名          +35   （正文命中降为 +20）
  页眉命中站点专属文案    +30   （正文命中降为 +15）
  合计 ≥60 才自动落库，40–59 只作弱提示，<40 记为未标注

这样设计的原因：企业名里也可能出现「智联」，但那只能拿到 20 分，
不会把「智联科技」的候选人误判成智联招聘投递。宁可标未标注，
也不编一个看起来确定的错答案。

纯规则、无模型调用，可复现、可解释；每条结论都带 evidence 字符串，
页面上能直接看到「凭什么判成这个来源」。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

# 自动落库阈值
AUTO_MIN = 60
WEAK_MIN = 40

UNKNOWN = "未标注"

# 站点来源：channel 与前端上传页的选项保持一致
_SITES: List[Dict] = [
    {
        "channel": "智联招聘",
        "brand": ["智联招聘", "智联简历", "智联app", "zhaopin"],
        "prints": [
            "简历下载于", "点击此处在电脑端查看简历",
            "扫码获取最新联系方式", "扫码获取人才最新简历",
            "支持:微信智联", "支持微信智联",
        ],
    },
    {
        "channel": "BOSS直聘",
        "brand": ["boss直聘", "zhipin"],
        "prints": ["直接和老板谈", "和boss谈", "boss直聘"],
        # 「直聘」单独出现时须同时有 boss，避免把「直聘岗位」之类误判
        "co_brand": [("boss", "直聘")],
    },
    {
        "channel": "猎聘",
        "brand": ["猎聘网", "猎聘app", "liepin"],
        "prints": ["猎聘"],
    },
    {
        "channel": "前程无忧",
        "brand": ["前程无忧", "51job"],
        "prints": ["无忧职场", "51job"],
    },
    {
        "channel": "58同城",
        "brand": ["58同城", "58.com"],
        "prints": [],
    },
    {
        "channel": "拉勾",
        "brand": ["拉勾网", "拉勾", "lagou"],
        "prints": [],
    },
    {
        "channel": "脉脉",
        "brand": ["脉脉", "maimai"],
        "prints": [],
    },
    {
        "channel": "实习僧",
        "brand": ["实习僧", "shixiseng"],
        "prints": [],
    },
    {
        "channel": "应届生求职网",
        "brand": ["应届生求职网", "yingjiesheng"],
        # 「应届生」本身是身份描述，绝不能当来源信号
        "prints": ["应届生求职网"],
    },
]

# 投递方式类来源：不是网站，但同样是可核实的来源信息
_TYPE_SOURCES: List[Dict] = [
    {"channel": "内推", "prints": ["内部推荐", "员工推荐", "同事推荐", "内推"]},
    {"channel": "校招", "prints": ["校园招聘", "校招", "宣讲会", "双选会"]},
    {"channel": "猎头", "prints": ["猎头推荐", "猎头顾问", "猎头公司", "headhunter"]},
]

# 导入时批量写入的占位值，不算真实来源，可被自动识别覆盖
_PLACEHOLDERS = {"", "批量导入", "其他", "未知", UNKNOWN}


def _norm(s: Optional[str]) -> str:
    """去掉所有空白与零宽字符，统一小写。

    OCR / PDF 抽取常把「智联 App」拆成「智 联 A p p」，
    不去空白就永远匹配不上。
    """
    if not s:
        return ""
    s = s.replace("\u200b", "").replace("\ufeff", "")
    s = re.sub(r"[\s\u3000]+", "", s)
    return s.lower()


def _hit(needles: List[str], hay: str) -> str:
    for n in needles:
        if n and _norm(n) in hay:
            return n
    return ""


def detect(file_name: Optional[str], raw_text: Optional[str]) -> Dict:
    """识别单份简历的来源

    返回 {channel, confidence, evidence, signals, auto_ok}
    auto_ok=True 才允许自动写入 source_channel。
    """
    fname = _norm(file_name)
    body = _norm(raw_text)
    header = body[:600]

    best = {"channel": UNKNOWN, "confidence": 0, "signals": [], "evidence": ""}
    weak = []

    for site in _SITES:
        score, signals = 0, []
        brand = site["brand"]

        b_fn = _hit(brand, fname)
        if b_fn:
            # 导出件普遍以「站点名+简历」命名，文件名命中是几乎不会误判的强信号
            score += 65
            signals.append(f"文件名含「{b_fn}」")

        b_head = _hit(brand, header)
        b_any = _hit(brand, body)
        if b_head:
            score += 35
            signals.append(f"页眉含「{b_head}」")
        elif b_any:
            score += 20
            signals.append(f"正文含「{b_any}」")

        # 复合品牌（如 boss + 直聘）只在品牌词本身没命中时补位，避免同一处痕迹计两次分
        if not (b_fn or b_head or b_any):
            for pair in site.get("co_brand") or []:
                if all(_norm(p) in fname for p in pair):
                    score += 65
                    signals.append(f"文件名含「{''.join(pair)}」")
                    break
                if all(_norm(p) in header for p in pair):
                    score += 35
                    signals.append(f"页眉含「{''.join(pair)}」")
                    break

        # 专属文案：形如智联的「简历下载于」，普通简历绝不会出现这种句子。
        # 一条只算弱证据，两条及以上基本可断定来源，因此逐条累计（最多取两条）。
        brand_hits = {_norm(x) for x in (b_fn, b_head, b_any) if x}
        prints = site.get("prints") or []
        head_hits = [p for p in prints if _norm(p) in header and _norm(p) not in brand_hits]
        body_hits = [p for p in prints if _norm(p) in body and _norm(p) not in brand_hits]
        for p in head_hits[:2]:
            score += 35
            signals.append(f"页眉含站点文案「{p}」")
        if not head_hits:
            for p in body_hits[:2]:
                score += 18
                signals.append(f"正文含站点文案「{p}」")

        if score and signals:
            # 同一处痕迹可能被品牌词与专属文案同时命中，去重后只留一条陈述
            seen_sig, uniq = set(), []
            for s in signals:
                if s not in seen_sig:
                    seen_sig.add(s)
                    uniq.append(s)
            signals = uniq
            item = {
                "channel": site["channel"],
                "confidence": min(score, 98),
                "signals": signals,
                "evidence": "；".join(signals),
            }
            if item["confidence"] >= AUTO_MIN:
                if item["confidence"] > best["confidence"]:
                    best = item
            else:
                weak.append(item)

    # 网站品牌未达阈值时，看投递方式类线索
    if best["confidence"] < AUTO_MIN:
        for t in _TYPE_SOURCES:
            if _hit(t["prints"], fname):
                score, sig = 68, f"文件名含「{_hit(t['prints'], fname)}」"
            elif _hit(t["prints"], header):
                score, sig = 64, f"页眉含「{_hit(t['prints'], header)}」"
            elif _hit(t["prints"], body):
                score, sig = 52, f"正文含「{_hit(t['prints'], body)}」"
            else:
                continue
            if score >= AUTO_MIN and score > best["confidence"]:
                best = {"channel": t["channel"], "confidence": score,
                        "signals": [sig], "evidence": sig}
            elif score >= WEAK_MIN:
                weak.append({"channel": t["channel"], "confidence": score,
                             "signals": [sig], "evidence": sig})

    if best["confidence"] < AUTO_MIN:
        top = max(weak, key=lambda x: x["confidence"], default=None)
        if top:
            return {
                "channel": UNKNOWN,
                "confidence": top["confidence"],
                "signals": top["signals"],
                "evidence": f"弱信号（{top['channel']}）：{top['evidence']}，未达自动判定阈值，建议人工确认",
                "auto_ok": False,
            }
        return {"channel": UNKNOWN, "confidence": 0, "signals": [],
                "evidence": "", "auto_ok": False}

    return {**best, "auto_ok": True}


def is_placeholder(channel: Optional[str]) -> bool:
    return (channel or "").strip() in _PLACEHOLDERS


def apply(resume, overwrite: bool = True) -> Dict:
    """把识别结果写到简历对象上（不提交事务）

    规则：
      - 始终记录 source_auto / source_confidence / source_evidence
      - 只有未锁定（source_locked=0）且当前为占位值时才改写 source_channel
    """
    guess = detect(getattr(resume, "file_name", None), getattr(resume, "raw_text", None))
    resume.source_auto = guess["channel"]
    resume.source_confidence = guess["confidence"]
    resume.source_evidence = guess["evidence"][:250]
    changed = False
    if overwrite and not getattr(resume, "source_locked", 0) and is_placeholder(getattr(resume, "source_channel", None)):
        # 识别不出来时归一到「未标注」：留「批量导入」会让月报把它当成一个真实渠道
        target = guess["channel"] if guess["auto_ok"] else UNKNOWN
        if target != (getattr(resume, "source_channel", None) or ""):
            resume.source_channel = target
            changed = True
    return {**guess, "changed": changed}


def backfill(db, overwrite: bool = True, dry_run: bool = False) -> Dict:
    """对库内已有简历批量识别来源

    dry_run=True 只统计不改库，用于先看结果再决定是否落库。
    """
    from app.models.resume import Resume

    resumes = db.query(Resume).all()
    by_channel: Dict[str, int] = {}
    changed = detected = weak = unknown = 0
    samples: List[Dict] = []

    for r in resumes:
        # 先取改前值再落库，否则样本里「改前/改后」会变成同一个值
        before = getattr(r, "source_channel", None)
        locked = bool(getattr(r, "source_locked", 0))
        guess = apply(r, overwrite=overwrite) if not dry_run else detect(
            r.file_name, r.raw_text)

        # 分布按「实际生效的来源」统计：锁定的简历保持人工值，不能被识别值顶替
        if dry_run:
            if locked and not is_placeholder(before):
                effective = before
            elif is_placeholder(before):
                effective = guess["channel"] if guess["auto_ok"] else UNKNOWN
            else:
                effective = before
        else:
            effective = getattr(r, "source_channel", None) or UNKNOWN

        by_channel[effective] = by_channel.get(effective, 0) + 1
        if dry_run:
            # 预演不落库，改动量按「现状 vs 预期」比对得出
            if (before or "") != (effective or ""):
                changed += 1
        elif guess.get("changed"):
            changed += 1
        if guess["auto_ok"]:
            detected += 1
        elif guess["confidence"] >= WEAK_MIN:
            weak += 1
        else:
            unknown += 1

        if len(samples) < 40 and (before or "") != (effective or ""):
            samples.append({
                "id": r.id,
                "name": r.name or r.file_name,
                "file_name": r.file_name,
                "before": before,
                "after": effective,
                "confidence": guess["confidence"],
                "evidence": guess["evidence"],
                "auto_ok": guess["auto_ok"],
                "locked": locked,
            })

    if not dry_run and changed:
        db.commit()

    dist = sorted(
        ({"channel": k, "count": v} for k, v in by_channel.items()),
        key=lambda x: -x["count"],
    )
    return {
        "scanned": len(resumes),
        "changed": changed,
        "detected": detected,
        "weak": weak,
        "unidentified": unknown,
        "dist": dist,
        "samples": samples,
        "dry_run": dry_run,
    }
