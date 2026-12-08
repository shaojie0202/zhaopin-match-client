"""复试提纲生成（V2.8 · 关键面试点）

输入：BARS 判档结论 + 简历结构化事实与原文 + 岗位 JD 原文
输出四块可直接执行的内容：
- keypoints    关键面试点：岗位 JD 的核心要求 × 简历对应证据，交叉提取出来的考察点
- doubts       疑点：这次判档里「拿不准、对不上、缺依据」的地方
- questions    候选问题：复试时照着问的话
- verifications 需要验证的项：要什么材料、怎么核实、是否阻断

主次关系：关键面试点是主线（这场复试要考什么），疑点是补丁（哪里对不上要补问）。
设计原则：纯规则生成，不调模型。每条都绑定 JD 原文与简历原句，
保证可落地、可复现、可审计——复试官拿着就能问，不用二次解释。
"""
import re
from typing import Dict, List, Optional

from app.services import bars_service, scoring_service
from app.utils.text import to_json_array

SEVERITY_RANK = {"high": 0, "mid": 1, "low": 2}
SEVERITY_LABEL = {"high": "高", "mid": "中", "low": "低"}

# 关键面试点的类别：决定前端标签颜色与问法模板
KIND_LABEL = {
    "core": "核心要求",     # 岗位点名的硬技能/业务要求
    "gap": "要求空白",      # 岗位明确要求，简历里找不到对应
    "achievement": "业绩核实",  # 简历里的量化成果，要拆解真假与归因
    "project": "项目复盘",   # 简历里的项目/系统上线，要问透角色与深度
    "soft": "协作软性",     # JD 里的沟通/协作类要求
    "bonus": "加分项",      # JD 里的「优先」条件
}

# 从 JD 文本抽出来的泛化词（"运维经验""沟通能力"）不适合当核心技能追问，过滤掉
_GENERIC_WORDS = ("经验", "能力", "意识", "精神", "态度", "优先", "以上",
                  "熟悉", "掌握", "了解", "相关", "良好", "较强")


def _is_generic(term: str) -> bool:
    """泛化描述词不算具体技能要求"""
    t = str(term or "").strip()
    if len(t) <= 2:
        return True
    return any(g in t for g in _GENERIC_WORDS) and len(t) <= 6


def _nn(s) -> str:
    """归一化：小写去符号，用于技能/要求的包含比对"""
    return re.sub(r"[\s\-_/·、，,。.()（）【】\[\]]+", "", str(s or "").lower())


def _fmt_years(v: float) -> str:
    if v is None or v < 0:
        return "未写明"
    if v < 1:
        return f"{round(v * 12)} 个月"
    return f"{v:g} 年"


# ---------------------------------------------------------------------------
# 原文抽取：把简历与 JD 拆成可引用的句子/条目
# ---------------------------------------------------------------------------
# 招聘网站导出的 PDF 里夹带的页眉页脚与操作提示，不是简历内容
_NOISE = ("扫码", "点击此处", "虚拟电话", "简历下载于", "应聘企业", "归属地",
          "政治面貌", "支持: 微信", "支持：微信", "电脑端查看", "重新获取",
          "刷新", "智联", "虚拟号", "仅限通过")

_SEC_DUTY = ("岗位职责", "工作内容", "职责描述", "主要职责", "职位描述", "工作职责")
_SEC_REQ = ("任职要求", "岗位要求", "任职资格", "职位要求", "技能要求", "任职条件")

_DUTY_STARTS = ("负责", "主导", "统筹", "参与", "协助", "完成", "承担", "组织",
                "制定", "编制", "管理", "维护", "推进", "对接", "处理", "监控",
                "搭建", "建设", "优化", "实施", "交付", "开发", "设计", "审核")

# 量化成果的信号词：只留强结果词（「优化」「覆盖」太泛，会把「链路优化」误判成业绩）
_RESULT_WORDS = ("提升", "提高", "降低", "下降", "节省", "减少", "增长", "增加",
                 "缩短", "达成", "完成率", "翻番", "节约", "准确率", "合格率",
                 "周转率", "回款率", "毛利率", "降本")

_PROJ_NOUN = ("项目", "系统", "平台", "工程", "模块")
_PROJ_ACT = ("上线", "迁移", "实施", "交付", "切换", "改造", "推广", "版本")

# 履历时间行（2019.07 - 2021.06）、公司+职位行：都是分段边界，不能和正文拼在一起
_DATE_LINE = re.compile(r"^\d{4}\s*[.\-/年]\s*\d{1,2}")
_TITLE_WORDS = ("工程师", "经理", "主管", "专员", "总监", "顾问", "助理",
                "会计", "出纳", "设计师", "架构师", "技术员", "负责人")
_VERBS = ("负责", "完成", "参与", "管理", "维护", "处理", "保障", "推进", "实施",
          "交付", "编制", "审核", "统筹", "组织", "对接", "优化", "搭建", "监控",
          "开发", "设计", "核算", "分析", "培训", "支持", "排查")


def _clean_item(s: str) -> str:
    """去掉 JD 条目编号与项目符号"""
    s = str(s or "").strip()
    s = re.sub(r"^[\s\-–—•·*]+", "", s)
    s = re.sub(r"^\(?\d{1,2}[.、)）]\s*", "", s)
    s = re.sub(r"^[（(][一二三四五六七八九十\d]+[)）]\s*", "", s)
    return s.strip()


def _noisy(s: str) -> bool:
    return any(n in s for n in _NOISE)


# 简历段落标题归一：用来判断一句话出自「工作经历」还是「项目经历」
_SEC_MAP = (
    ("project", ("项目经历", "项目经验", "主要项目", "项目")),
    ("work", ("工作经历", "工作经验", "工作描述", "实习经历", "职业经历", "任职经历")),
    ("skill", ("技能", "专业技能", "IT技能", "技能特长")),
    ("edu", ("教育经历", "教育背景", "教育")),
    ("summary", ("自我评价", "个人优势", "自我介绍", "个人总结")),
    ("intent", ("求职意向", "期望职位", "求职期望")),
    ("base", ("基本信息", "个人信息")),
)

_SENT_TAIL = ("。", "；", "!", "?", "！", "？")


def _section_of(line: str) -> Optional[str]:
    """把一行标题归一成段落标签；不是标题返回 None"""
    t = _clean_item(line)
    if not t or len(t) > 14 or re.search(r"[，。；：,;:！？]", t):
        return None
    for tag, words in _SEC_MAP:
        if any(w in t for w in words):
            return tag
    return None


def _resume_sentences(raw: str, limit: int = 160) -> List[Dict]:
    """把简历原文切成句子（带段落标签）

    PDF 导出常把一行断在词中间（「完」/「成服务器调优」），所以同一段内的行直接
    拼接、不插空格；靠「短行且无标点」识别小标题来分段。
    """
    # PDF 里的 \x00 是项目符号占位，直接当换行用，否则会粘在句首挡住规则判断
    lines = [ln.strip() for ln in (raw or "").replace("\x00", "\n").splitlines()]
    blocks, buf, section = [], [], ""

    def flush():
        if buf:
            blocks.append((section, "".join(buf)))
            buf.clear()

    for ln in lines:
        if not ln:
            flush()
            continue
        if len(ln) < 2 or _noisy(ln):
            continue
        tag = _section_of(ln)
        if tag:
            flush()
            section = tag
            continue
        # 履历时间行、公司+职位行：分段边界，不并入正文（职位行可能很长，不能只看长度）
        if _DATE_LINE.match(ln):
            flush()
            continue
        if any(w in ln for w in _TITLE_WORDS) and not any(v in ln for v in _VERBS):
            flush()
            continue
        if len(ln) <= 26 and any(w in ln for w in _TITLE_WORDS):
            flush()
            continue
        buf.append(ln)
        if ln.endswith(_SENT_TAIL):
            flush()
        elif len(ln) <= 26 and not any(v in ln for v in _VERBS):
            # 技能罗列行（「SQL 系统安全 Oracle MySQL」）：单独成句，别和下一段的公司名粘一起
            flush()
        elif len(ln) <= 18 and any(ln.startswith(v) for v in _VERBS) and \
                not re.search(r"[，,]", ln):
            # 「完成领导安排其他临时工作事项」这类短尾句，别和后面的技能清单粘连
            flush()
    flush()

    out, seen = [], set()
    for sec, blk in blocks:
        for s in re.split(r"[。；;!?！？]", blk):
            s = s.strip(" \t，,、·-—|｜")
            s = re.sub(r"^\d{1,2}\s*[、.）)]\s*", "", s)
            if len(s) < 10 or len(s) > 260:
                continue
            key = _nn(s)
            if not key or key in seen:
                continue
            seen.add(key)
            out.append({"text": s if len(s) <= limit else s[:limit - 2] + "…",
                        "section": sec})
    return out


def _jd_items(jd) -> Dict[str, List[str]]:
    """把 JD 拆成 职责条 / 要求条 / 加分条，尽量保留原文"""
    text = getattr(jd, "text", "") or ""
    duty, req, bonus = [], [], []
    section = None
    for raw in text.splitlines():
        ln = _clean_item(raw)
        if not ln or len(ln) < 2:
            continue
        if len(ln) <= 12 and any(k in ln for k in _SEC_DUTY):
            section = "duty"
            continue
        if len(ln) <= 12 and any(k in ln for k in _SEC_REQ):
            section = "req"
            continue

        target = duty if section == "duty" else req
        if section is None:
            target = duty if ln.startswith(_DUTY_STARTS) else req
        if target is duty:
            duty.append(ln)
        else:
            req.append(ln)
        if "优先" in ln:
            bonus.append(ln)

    def _uniq(xs):
        out, seen = [], set()
        for x in xs:
            k = _nn(x)
            if k and k not in seen and not _is_generic(x):
                seen.add(k)
                out.append(x)
        return out

    return {"duty": _uniq(duty), "req": _uniq(req), "bonus": _uniq(bonus)}


def _sentence_score(sent: str) -> int:
    """句子作为面试依据的价值：有数字、有动作、有结果，分数越高"""
    score = 0
    if re.search(r"\d", sent):
        score += 2
    if any(w in sent for w in _RESULT_WORDS):
        score += 2
    if any(v in sent[:8] for v in _VERBS):
        score += 1
    if any(w in sent for w in _PROJ_NOUN):
        score += 1
    if 12 <= len(sent) <= 90:
        score += 1
    return score


def _find_sentence(sentences: List[Dict], term: str,
                   taken: Optional[Dict[str, int]] = None,
                   max_reuse: int = 1,
                   prefer: tuple = ("work",)) -> str:
    """在简历句子里找最能支撑该要求的一句（同义词组也认）

    taken 记录每句已被几条面试点引用；默认一句只给一条面试点用，
    避免同一句话被反复当依据，读起来像在凑数。
    prefer 里的段落再加分：岗位要求一般对应「工作经历」里的职责描述，
    项目段留给项目复盘单独讲。
    """
    taken = taken if taken is not None else {}
    hits = [s for s in sentences
            if bars_service._term_hit(term, _nn(s["text"])) and taken.get(s["text"], 0) < max_reuse]
    if not hits:
        return ""
    # 优先用还没被别的面试点引过的句子；都被引过时再复用，避免同一段经历重复出现
    fresh = [s for s in hits if taken.get(s["text"], 0) == 0]
    pool = fresh or hits
    best = max(pool, key=lambda s: _sentence_score(s["text"]) +
               (2 if s.get("section") in prefer else 0))["text"]
    taken[best] = taken.get(best, 0) + 1
    return best if len(best) <= 100 else best[:98] + "…"


class _Guide:
    """收集四类条目并自动编号、互相关联"""

    def __init__(self):
        self.keypoints: List[Dict] = []
        self.doubts: List[Dict] = []
        self.questions: List[Dict] = []
        self.verifications: List[Dict] = []

    def point(self, kind: str, title: str, jd_basis: str, resume_basis: str,
              ask: str, probe: List[str], good: str, risk: str,
              priority: int = 1, gap: Optional[bool] = None) -> Dict:
        """关键面试点：JD 要什么 × 简历写了什么 × 这场怎么问

        gap 默认由「简历有没有对应依据」推断；软性素质类简历本就不写，显式传 False。
        """
        item = {
            "id": f"K{len(self.keypoints) + 1}",
            "kind": kind,
            "kind_label": KIND_LABEL.get(kind, kind),
            "title": title,
            "jd_basis": jd_basis,
            "resume_basis": resume_basis,
            "gap": (not bool(resume_basis)) if gap is None else bool(gap),
            "ask": ask,
            "probe": [p for p in (probe or []) if p][:3],
            "good": good,
            "risk": risk,
            "priority": priority,
        }
        self.keypoints.append(item)
        return item

    def doubt(self, dim: str, label: str, severity: str,
              title: str, detail: str, basis: str = "") -> Dict:
        item = {
            "id": f"D{len(self.doubts) + 1}",
            "dimension": dim,
            "dimension_label": label,
            "severity": severity,
            "severity_label": SEVERITY_LABEL.get(severity, severity),
            "title": title,
            "detail": detail,
            "basis": basis,
        }
        self.doubts.append(item)
        return item

    def ask(self, dim: str, label: str, question: str,
            listen_for: str = "", priority: int = 1,
            doubt_ids: Optional[List[str]] = None) -> Dict:
        item = {
            "id": f"Q{len(self.questions) + 1}",
            "dimension": dim,
            "dimension_label": label,
            "question": question,
            "listen_for": listen_for,
            "priority": priority,
            "doubts": list(doubt_ids or []),
        }
        self.questions.append(item)
        return item

    def verify(self, dim: str, label: str, item_name: str, how: str,
               blocking: bool = False,
               doubt_ids: Optional[List[str]] = None) -> Dict:
        item = {
            "id": f"V{len(self.verifications) + 1}",
            "dimension": dim,
            "dimension_label": label,
            "item": item_name,
            "how": how,
            "blocking": bool(blocking),
            "doubts": list(doubt_ids or []),
        }
        self.verifications.append(item)
        return item


def _check_gate(g: _Guide, resume, jd, gate: Dict):
    """硬门槛：明确不达标 → 阻断疑点；不确定 → 需验证"""
    checks = {str(c.get("item")): c for c in (gate.get("checks") or [])}

    edu = checks.get("学历")
    if edu:
        ok, certain = edu.get("ok"), edu.get("certain")
        actual = edu.get("actual") or "未写明"
        required = edu.get("required") or "未设定"
        if ok is False and certain:
            d = g.doubt("hard", "硬性条件", "high",
                        f"学历未达门槛：要求 {required}，简历为 {actual}",
                        "岗位把学历列为硬门槛，此项不满足属阻断性问题，需先确认能否例外",
                        "硬门槛检查 · 学历")
            g.ask("hard", "硬性条件",
                  f"这个岗位要求{required}学历，您目前是{actual}。是否有在读的学历提升，"
                  f"或者您认为哪些实际能力可以弥补这一项？",
                  "是否已在读、预计毕业时间；对能力替代的说法是否具体可验证",
                  priority=1, doubt_ids=[d["id"]])
            g.verify("hard", "硬性条件", "学历证明",
                     "要求提供学信网《教育部学历证书电子注册备案表》，核对院校、专业、毕业时间与简历一致；"
                     "若为在读，提供学籍在线验证报告",
                     blocking=True, doubt_ids=[d["id"]])
        elif ok is None and actual == "未写明":
            d = g.doubt("hard", "硬性条件", "mid",
                        f"简历未写明学历，无法判断是否满足 {required}",
                        "学历字段为空，硬门槛只能判为「不确定」，不能算通过也不能算不通过",
                        "硬门槛检查 · 学历 · 字段缺失")
            g.ask("hard", "硬性条件", "请确认您的最高学历层次、毕业院校与毕业时间。",
                  "能否当场说清并愿意提供证书", priority=2, doubt_ids=[d["id"]])
            g.verify("hard", "硬性条件", "学历信息补全",
                     "复试前请候选人补齐最高学历与毕业时间，并提交学历证书照片",
                     doubt_ids=[d["id"]])

    year = checks.get("工作年限")
    if year:
        ok, certain = year.get("ok"), year.get("certain")
        actual, required = year.get("actual") or "未写明", year.get("required") or "未设定"
        try:
            req_val = float(str(required).replace(" 年", "").strip())
        except (TypeError, ValueError):
            req_val = None
        if ok is False and certain:
            got = scoring_service.parse_years(resume.experience_years)
            near = req_val is not None and got >= 0 and got >= req_val * 0.8
            severity = "mid" if near else "high"
            d = g.doubt("hard", "硬性条件", severity,
                        f"工作年限不足：要求 {required}，简历为 {actual}"
                        + ("（差距在 20% 内）" if near else ""),
                        "年限是岗位硬门槛之一；若差距较小，需确认是否存在未写入简历的相关经历",
                        "硬门槛检查 · 工作年限")
            g.ask("hard", "硬性条件",
                  f"岗位要求{required}相关经验，简历上体现的是{actual}。"
                  f"中间这段差距，是有空档期，还是有些相关工作没有写进简历？",
                  "是否补充出可核实的经历；若为转岗，说明可迁移的部分",
                  priority=1 if severity == "high" else 2, doubt_ids=[d["id"]])
            g.verify("hard", "硬性条件", "在职时间核验",
                     "要求提供近几段工作的离职证明或社保缴纳记录，核对起止月份，"
                     "确认累计年限是否达到要求", doubt_ids=[d["id"]])
        elif ok is None and actual == "未写明":
            d = g.doubt("hard", "硬性条件", "mid",
                        f"简历未写明工作年限，无法判断是否满足 {required}",
                        "年限字段为空，且履历不足以推算，硬门槛无法定论",
                        "硬门槛检查 · 工作年限 · 字段缺失")
            g.ask("hard", "硬性条件", "您从哪一年开始从事这个方向的工作？中间是否有中断？",
                  "能否给出明确的起止年份", priority=2, doubt_ids=[d["id"]])
            g.verify("hard", "硬性条件", "累计年限确认",
                     "按各段工作起止月份累加，扣除空档，确认是否达到岗位要求",
                     doubt_ids=[d["id"]])

    major = checks.get("专业")
    if major and major.get("ok") is False and major.get("certain"):
        d = g.doubt("hard", "硬性条件", "mid",
                    f"专业不对口：要求 {major.get('required')}，简历为 {major.get('actual')}",
                    "专业为岗位参考项时影响有限，但需确认是否有对口实操经验支撑",
                    "硬门槛检查 · 专业")
        g.ask("hard", "硬性条件",
              f"您的专业是{major.get('actual')}，岗位偏向{major.get('required')}。"
              f"您做过哪些与这个方向直接相关的实际工作？",
              "能否举出具体项目/职责，而不是只谈自学", priority=2, doubt_ids=[d["id"]])

    cert = checks.get("证书")
    if cert and cert.get("ok") is False and cert.get("certain"):
        d = g.doubt("hard", "硬性条件", "mid",
                    f"缺少要求的证书：{cert.get('required')}",
                    "证书为岗位明确要求时需核实是否已取得或在考",
                    "硬门槛检查 · 证书")
        g.ask("hard", "硬性条件",
              f"岗位要求{cert.get('required')}，您目前是否已取得？如果还没，是否在备考？",
              "是否已报名、预计拿证时间", priority=2, doubt_ids=[d["id"]])
        g.verify("hard", "硬性条件", "证书核验",
                 f"要求提供{cert.get('required')}证书原件或查询截图，核对证书编号与有效期",
                 doubt_ids=[d["id"]])


def _check_skill(g: _Guide, resume, jd, dims: Dict):
    """技能：覆盖度低 / 覆盖度与档位矛盾 / 岗位核心要求未体现"""
    dim = dims.get("skill") or {}
    level = dim.get("level")
    skills = [str(s) for s in to_json_array(getattr(resume, "skills", None))]
    raw_text = getattr(resume, "raw_text", "") or ""
    cov = bars_service.skill_coverage(jd.text or "", skills, raw_text)
    cov_val = cov.get("coverage")
    reqs = bars_service.jd_requirements(getattr(jd, "text", None), getattr(jd, "tags", None))

    hits = " ".join(_nn(x) for x in (cov.get("strong") or []) + (cov.get("weak") or []))
    raw_nn = _nn(raw_text)
    uncovered = [r for r in reqs
                 if _nn(r) and not _is_generic(r)
                 and _nn(r) not in hits and _nn(r) not in raw_nn][:4]

    if not skills:
        d = g.doubt("skill", "技能匹配", "high",
                    "简历未抽取到技能清单",
                    "没有技能字段时，技能维度只能看语义相似度，档位依据最弱",
                    "skill 维度 · skills 字段为空")
        g.ask("skill", "技能匹配",
              "请按熟练程度说一下您日常使用的工具/系统，分别用到什么程度（能独立操作 / 能配置 / 只能查看）",
              "能否给出分层回答，而不是罗列名词", priority=1, doubt_ids=[d["id"]])
        g.verify("skill", "技能匹配", "技能清单补全",
                 "请候选人补充技能清单，标注使用年限与熟练程度；有作品/系统截图的一并提供",
                 doubt_ids=[d["id"]])
        return

    if cov_val is not None and cov_val < 0.35 and uncovered:
        top = "、".join(uncovered[:3])
        strong_n = len(cov.get("strong") or [])
        total_n = cov.get("total") or len(skills) or 0
        d = g.doubt("skill", "技能匹配", "high",
                    f"岗位核心要求未在简历中体现：{top}",
                    f"简历技能清单 {total_n} 项，被岗位明确提及的只有 {strong_n} 项；"
                    f"岗位点名的技术点大部分对不上，说明方向可能偏了而不只是表述差异",
                    "skill 维度 · 双向技能覆盖")
        g.ask("skill", "技能匹配",
              f"岗位核心是{top}，但简历里没有直接写到。请举一个您实际用过其中任意一项的场景："
              f"当时要解决什么问题、您具体做了哪几步、结果怎么验证？",
              "能否说出具体模块/操作步骤/异常处理；只会说概念或推给别人做的，不算具备",
              priority=1, doubt_ids=[d["id"]])
        g.verify("skill", "技能匹配", "技能实操验证",
                 f"针对 {top} 安排现场实操或让候选人提供过往系统截图/工单记录，"
                 f"重点看是否能独立完成而非仅参与", doubt_ids=[d["id"]])

    if level in ("L1", "L0") and cov_val is not None and cov_val >= 0.35:
        d = g.doubt("skill", "技能匹配", "mid",
                    f"技能覆盖 {cov_val:.0%}，但档位仍判 {level}：命中停在名词层面",
                    "关键词对上了不少，但缺少项目产出/职责描述支撑深度，"
                    "覆盖率和实际水平不一致，需要用案例来确认",
                    "skill 维度 · 覆盖度与档位不自洽")
        g.ask("skill", "技能匹配",
              "您简历里提到的那几项技能，挑最熟的一项，讲一个您独立负责的完整案例，"
              "包括您判断和决策的部分。",
              "能否区分「参与」和「负责」；细节是否经得起追问", priority=2, doubt_ids=[d["id"]])

    rejected = dim.get("llm_level_rejected")
    if rejected and rejected != dim.get("level_rule"):
        d = g.doubt("skill", "技能匹配", "mid",
                    f"模型曾判 {rejected}，但简历找不到对应原文证据，已回退到 {dim.get('level_rule')}",
                    "模型与规则在这一维结论不同，且模型的档位拿不出原文支撑，属于需要人来定的分歧",
                    "skill 维度 · 模型档位回退")
        g.ask("skill", "技能匹配",
              f"系统认为您在技能上可能达到更高水平（{rejected}），但简历里缺少能支撑的具体描述。"
              f"能否补充一个能体现该水平的项目或成果？",
              "是否会临时编造；追问细节即可验证", priority=2, doubt_ids=[d["id"]])

    if level == "L3" and cov_val is not None and cov_val < 0.6:
        d = g.doubt("skill", "技能匹配", "low",
                    f"技能档位判 L3，但覆盖率只有 {cov_val:.0%}，档位偏乐观",
                    "L3 要求核心技能覆盖 ≥60%，当前覆盖率未达标，可能被语义分抬高",
                    "skill 维度 · 档位与锚点不符")


def _check_industry(g: _Guide, resume, jd, dims: Dict):
    dim = dims.get("industry") or {}
    level = dim.get("level")
    target = getattr(jd, "target_industry", None)
    current = getattr(resume, "industry", None)
    if not target:
        return
    if level in ("L1", "L0"):
        sev = "high" if level == "L0" else "mid"
        d = g.doubt("industry", "行业经验", sev,
                    f"行业不对口：岗位在「{target}」，简历为「{current or '未写明'}」，判 {level}",
                    "跨行业本身不必然淘汰，但需要确认业务复杂度与岗位职能是否可迁移",
                    "industry 维度 · 目标行业比对")
        g.ask("industry", "行业经验",
              f"您过去主要在{current or '其他行业'}，我们这个岗位在{target}。"
              f"您觉得两边业务上最大的差别在哪？您打算前三个月怎么补这块？",
              "是否理解行业差异的本质（合规、结算周期、数据口径等），而不是空谈学习能力",
              priority=1 if sev == "high" else 2, doubt_ids=[d["id"]])
        if sev == "high":
            g.verify("industry", "行业经验", "行业认知验证",
                     f"复试中要求候选人说出「{target}」与「{current or '原行业'}」"
                     f"在至少一个具体业务环节上的差异，并能对应到岗位职责",
                     doubt_ids=[d["id"]])


def _check_stability(g: _Guide, resume, dims: Dict):
    dim = dims.get("stability") or {}
    level = dim.get("level")
    hist = to_json_array(getattr(resume, "company_history", None))
    n = len(hist)
    years, certain = bars_service.effective_years(resume)
    avg = (years / n) if (n and years and years > 0) else None

    short = avg is not None and avg < 1.5
    many = n >= 5 and (avg is None or avg < 2.5)

    if short:
        sev = "high" if (n >= 5 or (avg is not None and avg < 1.0)) else "mid"
        very_short = avg is not None and avg < 0.6
        d = g.doubt("stability", "工作稳定性", sev,
                    f"单段任职偏短：{n} 段经历，平均每段约 {avg:.1f} 年" if avg
                    else f"单段任职偏短：{n} 段经历",
                    ("单段平均不足 7 个月，很可能以实习/短期项目为主而非全职任职，"
                     "需先确认这段经历的性质" if very_short else
                     "单段不足 1.5 年，业务还没沉淀就离开，尤其系统类岗位重建信任成本高"),
                    "stability 维度 · 履历时长")
        g.ask("stability", "工作稳定性",
              (f"您这 {n} 段经历平均时长都不到 7 个月，请问其中哪些是全职、哪些是实习或短期项目？"
               if very_short else
               f"您近 {n} 段工作平均时长偏短，能否分别说一下离开的原因？"
               f"下一份工作您希望做多久、需要什么条件才能稳定下来？"),
              "能否清楚区分全职与实习；全职段落的离职原因是否说得通" if very_short
              else "原因是否一致且有逻辑（避免每段都是「公司不行」）；对稳定期的预期是否现实",
              priority=2, doubt_ids=[d["id"]])
        g.verify("stability", "工作稳定性", "任职性质与离职原因核验",
                 "要求提供最近两段的离职证明或社保缴纳记录，先确认全职段落的真实时长，"
                 "再核对离职原因", doubt_ids=[d["id"]])
    elif many:
        # 单段时长健康、但段数偏多：只作低优先提示，不当作风险项
        d = g.doubt("stability", "工作稳定性", "low",
                    f"经历段数偏多：{n} 段" + (f"，平均每段约 {avg:.1f} 年" if avg else ""),
                    "每段时长都在正常范围，段数多是行业/职业路径造成的，确认离职脉络连贯即可，不构成风险",
                    "stability 维度 · 履历段数")
        g.ask("stability", "工作稳定性",
              f"您有 {n} 段经历，能否按顺序说一下每段的承接关系——上一份为什么走、下一份为什么选？",
              "脉络是否连贯、是否有清晰的职业主线", priority=3, doubt_ids=[d["id"]])
    elif level in ("L1", "L0") and avg is None:
        d = g.doubt("stability", "工作稳定性", "low",
                    "履历缺少起止时间，无法判断稳定性",
                    "company_history 只有公司名没有时间段，稳定性档位依据不足",
                    "stability 维度 · 履历字段缺失")
        g.ask("stability", "工作稳定性", "每段工作的起止时间分别是什么时候？",
              "能否给出年/月，避免只报年份", priority=3, doubt_ids=[d["id"]])


def _check_salary_location(g: _Guide, resume, jd, dims: Dict):
    jd_sal = scoring_service.parse_salary_range(getattr(jd, "salary_range", None))
    res_sal = scoring_service.parse_salary_range(getattr(resume, "expected_salary", None))
    if jd_sal and res_sal:
        jmin, jmax = jd_sal
        rmin, rmax = res_sal
        if rmin > jmax * 1.3:
            d = g.doubt("salary", "薪资地点", "high",
                        f"期望薪资明显高于岗位预算：期望 {resume.expected_salary}，岗位 {jd.salary_range}",
                        "差距超过 30%，入职概率低，需先对齐预期再谈其他",
                        "salary 维度 · 区间比对")
            g.ask("salary", "薪资地点",
                  f"这个岗位预算是{jd.salary_range}，您的期望是{resume.expected_salary}。"
                  f"这个差距是否有调整空间？如果综合福利/职级更高，您的最低接受线是多少？",
                  "是否给出明确可谈区间；一直强调「不能低于」说明预期难对齐",
                  priority=1, doubt_ids=[d["id"]])
        elif rmin > jmax:
            d = g.doubt("salary", "薪资地点", "mid",
                        f"期望薪资略高于岗位上限：期望 {resume.expected_salary}，岗位 {jd.salary_range}",
                        "小幅超出可能有谈判空间，但需要在复试中确认",
                        "salary 维度 · 区间比对")
            g.ask("salary", "薪资地点",
                  f"岗位预算上限是{jd.salary_range}，您的期望略高一些。除了固定薪资，"
                  f"您更看重哪部分（奖金、成长、稳定性）？",
                  "是否能接受区间；关注点是否与岗位能给的对得上",
                  priority=2, doubt_ids=[d["id"]])

    jd_loc = (getattr(jd, "work_location", None) or "").strip()
    res_loc = (getattr(resume, "expected_location", None) or "").strip()
    if jd_loc and res_loc and jd_loc not in res_loc and res_loc not in jd_loc:
        d = g.doubt("salary", "薪资地点", "mid",
                    f"工作地点不一致：岗位在「{jd_loc}」，期望「{res_loc}」",
                    "地点不匹配会影响到岗意愿和稳定性，需要当面确认通勤或搬迁安排",
                    "salary 维度 · 地点比对")
        g.ask("salary", "薪资地点",
              f"岗位工作地在{jd_loc}，您期望的是{res_loc}。通勤或搬迁上您是怎么考虑的？"
              f"最快什么时候能到岗？",
              "是否有明确可行的安排；含糊回答视为风险", priority=2, doubt_ids=[d["id"]])
        g.verify("salary", "薪资地点", "到岗可行性与时间",
                 f"确认候选人的现居地、通勤方式与单程时间，明确最早到岗日期",
                 doubt_ids=[d["id"]])


def _number_span(sent: str) -> str:
    """抠出可核实的成果数字；时间类（小时/天/年/月）不算业绩，直接跳过"""
    for m in re.finditer(r"\d+(?:\.\d+)?\s*(?:%|％|万|亿|台|人|个|次|倍|元|条|项|单|笔|张|份)",
                         sent or ""):
        span = m.group(0)
        if "%" in span or "％" in span or re.search(r"万|亿|倍|元", span):
            return span
        return span
    return ""


def _project_name(sent: str) -> str:
    """抽项目名：优先「药品零售 ERP系统」这种名词短语，抽不准就返回空"""
    m = re.search(r"([\u4e00-\u9fa5A-Za-z0-9][\u4e00-\u9fa5A-Za-z0-9\-]{1,11}(?:项目|系统|平台|工程))",
                  sent or "")
    if not m:
        return ""
    name = re.sub(r"^.*?(?:参与|负责|完成|进行|开展|推进|主导|独立|以及)", "", m.group(1))
    name = re.sub(r"^.*[与和及]", "", name)
    return name if len(name) >= 4 else ""


# 两字但过于宽泛、做不成面试点的词（「财务」「系统」「管理」这类方向名/动作名）
_TOO_GENERIC = {"财务", "会计", "审计", "管理", "系统", "数据", "技术", "业务",
                "工作", "产品", "项目", "服务", "质量", "安全", "运营",
                "运维", "维护", "监控", "优化", "实施", "交付", "支持",
                "培训", "文档", "记录", "编写", "分析", "沟通"}


def _useless_term(t: str) -> bool:
    """不能当面试点核心词的：泛化描述、软性素质、过宽的方向名

    注意不能用 _is_generic：它把「报表」「预算」「成本」这类两字实词也判成泛词，
    而财务/供应链岗的核心要求恰恰都是两字词。
    """
    s = str(t or "").strip()
    if len(s) < 2 or s in _TOO_GENERIC:
        return True
    if any(x in s for x in bars_service._SOFT_TERMS):
        return True
    if any(x in s for x in ("经验", "能力", "意识", "精神", "态度", "以上",
                            "相关", "良好", "较强", "熟悉", "掌握", "了解",
                            "优先", "背景", "水平")):
        return True
    return False


def _terms_of(line: str) -> List[str]:
    """单个 JD 条目里点了哪些可核验的技能/职能词（按原文出现顺序排）"""
    out, seen = [], set()
    for t in bars_service.jd_requirements(line, None):
        if _useless_term(t):
            continue
        k = _nn(t)
        if k and k not in seen:
            seen.add(k)
            out.append(t)
    low = (line or "").lower()
    ordered = sorted(out, key=lambda t: low.find(t.lower()) if t.lower() in low else 999)
    # 「SQL Server」已经含「SQL」，短词不再单列
    uniq = [t for t in ordered
            if not any(t != o and t.lower() in o.lower() for o in ordered)]
    return uniq


# 强动作动词：用来判断一句话是「干过什么」还是「只会名词」。「管理/分析」这类太泛，不算
_ACT_VERBS = ("负责", "完成", "参与", "主导", "统筹", "协调", "推进", "搭建", "建设",
              "维护", "处理", "编制", "审核", "实施", "交付", "开发", "设计",
              "优化", "排查", "监控", "培训", "对接", "组织", "核算", "跟踪",
              "督促", "报请", "报送", "催收")


def _is_skill_list(sent: str) -> bool:
    """只有技能名词、没有经历描述（「SQL 系统安全 Oracle MySQL」「成本管理 财务分析 报表」）

    有句读标点的句子一律不判罗列——那是正经的职责/成果描述，
    例如「按集团制度对应付账款账龄分析报请采购部，督促集团财务付款」。
    """
    t = sent or ""
    if re.search(r"\d", t) or any(v in t for v in _ACT_VERBS):
        return False
    if re.search(r"[，。；,;：:]", t):
        return False
    if len(t) <= 40:
        return True
    # 长一点但明显是空格分隔的名词罗列：短词 ≥3 段
    return len(re.findall(r"[^\s]{2,9}", t)) >= 3


_TOPIC_SKIP = {"项目描述", "项目背景", "项目简介", "项目名称", "项目内容",
               "工作描述", "工作内容", "主要内容", "职责描述"}


def _sub_topic(sent: str) -> str:
    """简历自带的模块前缀：「业务设计:……」「工程交付:……」（通用标签不算）"""
    m = re.match(r"^([\u4e00-\u9fa5A-Za-z]{2,10})\s*[:：]", sent or "")
    if not m:
        return ""
    return "" if m.group(1) in _TOPIC_SKIP else m.group(1)


def _extract_keypoints(g: _Guide, resume, jd):
    """关键面试点：以 JD 条目为单位，逐条找简历证据

    为什么以「条目」为单位而不是以「技能词」为单位：一条要求里常常并列几个技能
    （「精通 Oracle、SQL Server 等数据库」），拆成多个点会把同一件事问三遍。
    一条 JD = 一个面试点，未覆盖的技能放进追问里点名，更贴近真实的复试节奏。

    三类来源：
      ① 岗位职责 / 任职要求条目 —— 覆盖上 → 深挖做法；覆盖不上 → 要求空白
      ② 简历侧亮点 —— 量化成果、项目经历（JD 未必点名，但要核实真假与贡献）
      ③ JD 加分项 —— 「优先」条件，确认是否真具备
    """
    raw = getattr(resume, "raw_text", "") or ""
    sents = _resume_sentences(raw)
    if not sents:
        return
    items = _jd_items(jd)
    taken: Dict[str, int] = {}

    texts = " ".join(s["text"] for s in sents)
    texts_nn = _nn(texts)

    def covered(terms: List[str]) -> List[str]:
        return [t for t in terms if bars_service._term_hit(t, texts_nn)]

    # ① 逐条生成核心点：职责优先（考的是「能不能干这些活」），要求补位
    plan = []
    for line in (items.get("duty") or [])[:5]:
        plan.append(("duty", line))
    for line in (items.get("req") or [])[:6]:
        plan.append(("req", line))

    picked_terms: List[str] = []
    core_n = 0
    for source, line in plan:
        if core_n >= 5:
            break
        terms = _terms_of(line)
        if not terms:
            continue
        # 整条关键词都被已出的点覆盖，就跳过，避免同一件事问两遍
        overlap = [t for t in terms if any(_nn(t) == _nn(p) for p in picked_terms)]
        if overlap and len(overlap) == len(terms):
            continue
        # 纯年限条目交给硬门槛，不占面试点
        if re.search(r"\d+\s*年以上", line) and len(terms) <= 1:
            continue

        hit_terms = covered(terms)
        miss_terms = [t for t in terms if t not in hit_terms]
        if hit_terms:
            sent = ""
            for t in hit_terms:
                # 允许不同 JD 条目复用同一句：两条要求在简历里常常由同一段经历支撑
                sent = _find_sentence(sents, t, taken, max_reuse=2)
                if sent:
                    break
            resume_basis = sent
        else:
            resume_basis = ""

        core_n += 1
        picked_terms.extend(terms)
        name = "、".join(terms[:2])
        # 引用 JD 原文时去掉句末标点，避免「…。」。」双标点
        clean = line.rstrip("。；;，,、 ")
        short = clean if len(clean) <= 34 else clean[:32] + "…"

        if resume_basis and _is_skill_list(resume_basis):
            # 简历只把这几个词列进技能清单，没有写做过什么——问的就不是「多深」而是「有没有」
            g.point(
                "core", f"{name}：只列了名词，没写经历",
                short,
                resume_basis,
                f"岗位要「{short}」。您简历里只是把这几个词列进了技能清单，没有写做过什么。"
                f"请举一次实际用它的场景：当时要解决什么问题、您动了哪几步？",
                ["是日常在用，还是只在学习/项目里碰过",
                 "上一次独立处理相关问题是什么时候",
                 "如果现在给您一套环境，您能直接上手吗"],
                "能立刻给出具体场景和动作，不是复述技能名词",
                "只能说「会用」「学过」，拿不出时间、场景和结果",
                priority=1,
            )
        elif resume_basis:
            probe = ["哪一步是您独立做的，哪一步是配合别人",
                     f"{hit_terms[0]}上最难处理的一次异常是什么，怎么定位的"]
            if miss_terms:
                probe.append(f"这条还点了{'、'.join(miss_terms[:2])}，简历没写，一并问清楚")
            else:
                probe.append("上一次没做好是什么情况，原因在哪")
            g.point(
                "core", f"{name}：做到什么程度",
                short,
                resume_basis,
                f"岗位这条写的是「{short}」。您简历里对应的经历是「{resume_basis}」——"
                f"请挑其中一次讲透：要解决什么问题、您本人动了哪几步、怎么确认做到位了？",
                probe,
                "能按「问题—动作—验证」讲完整，说得出具体配置/流程节点，并主动提到失败案例",
                "只讲概念名词、把团队成果说成个人成果、追问两步就说「大概就是这样」",
                priority=1,
            )
        else:
            g.point(
                "gap", f"{name}：简历里找不到对应描述",
                short,
                "",
                f"岗位明确要「{name}」，但简历里没有对应描述。是确实没接触过，"
                f"还是做过但没写进去？如果做过，请举一个具体场景。",
                ["没做过的话，打算多久补上、怎么补",
                 "有没有相近的经验可以迁移过来",
                 "上手这件事，您估计要多久能独立做"],
                "坦诚说明边界，同时能给出可执行的补齐路径",
                "临时编造、用「了解过」「看过资料」充数，或把别人的活说成自己的",
                priority=2,
            )

    # ② 简历侧亮点：量化业绩 / 项目经历
    def pick_sents(pred, n: int, prefer: tuple = (), max_taken: int = 0) -> List[str]:
        out = [s for s in sents
               if taken.get(s["text"], 0) <= max_taken and pred(s)
               and (not prefer or s["section"] in prefer)]
        out.sort(key=lambda s: (_sentence_score(s["text"]) + (2 if s["section"] in prefer else 0)),
                 reverse=True)
        return [s["text"] for s in out][:n]

    ach = pick_sents(lambda s: bool(_number_span(s["text"])) and
                     any(w in s["text"] for w in _RESULT_WORDS),
                     2, prefer=("work", "project"))
    for sent in ach:
        taken[sent] = taken.get(sent, 0) + 1
        num = _number_span(sent)
        g.point(
            "achievement", f"业绩核实：{num or '量化结果'} 是怎么来的",
            "",
            sent,
            f"简历写到「{sent}」。请把这个结果拆开：基数是多少、您个人贡献占多少、"
            f"用什么口径统计、谁能证明？",
            ["这个数从哪个系统/报表出的，谁核对的",
             "去掉您这部分，结果会差多少",
             "同期别人做同类事情是什么水平"],
            "说得出基数与计算口径，能清楚区分个人贡献和团队贡献",
            "只给结论给不出基数，或前后口径不一致、数字随口改",
            priority=2,
        )

    def is_project(s) -> bool:
        """项目句：项目段里点了项目名词，或普通段落里既有项目名词又有交付动作"""
        t = s["text"]
        if len(t) < 14:
            return False
        has_noun = any(w in t for w in _PROJ_NOUN)
        if not has_noun:
            return False
        if s["section"] == "project":
            return True
        return any(w in t for w in _PROJ_ACT)

    proj = pick_sents(is_project, 2, prefer=("project",), max_taken=1)
    for idx, sent in enumerate(proj, 1):
        taken[sent] = taken.get(sent, 0) + 1
        topic = _sub_topic(sent)
        name = _project_name(sent) or topic or (f"第 {idx} 段项目经历" if idx > 1 else "重点项目")
        if topic and not _project_name(sent):
            # 简历里自带的模块分类（「业务设计：…」）：问的是这一块做到什么程度
            g.point(
                "project", f"项目里的{topic}",
                "",
                sent,
                f"简历写「{sent}」。这块请您具体讲：当时为什么这么设计、您本人负责到哪一步、"
                f"上线后有没有被推翻或返工过？",
                ["这个决定是您拍的板，还是照着别人方案做的",
                 "有没有做得不理想、后来改掉的地方",
                 "同事或业务方对这块的评价是什么"],
                "说得出自己的判断依据和被修正的过程，细节经得起追问",
                "把团队产出说成个人成果，或只会念简历上的原话",
                priority=2,
            )
            continue
        g.point(
            "project", f"项目复盘：{name}",
            "",
            sent,
            f"简历提到「{sent}」。请把这个项目讲完整：背景和目标是什么、您的角色、"
            f"最难的决策点在哪、上线后实际效果如何？",
            ["需求是谁提的，方案为什么这么定",
             "上线后出过什么事故/返工，怎么收的",
             "如果重做一次，您会改哪一步"],
            "能讲清取舍与权衡，说得出自己踩过的坑和修正动作",
            "全程只说「我们」，说不出自己那一份；只讲顺利部分，回避问题",
            priority=2,
        )

    # 软性要求：JD 里点了沟通/协作的，也要有可验证的例子，不能只凭印象
    soft_lines = [x for x in (items.get("req") or [])
                  if any(w in x for w in ("沟通", "协作", "团队", "协调", "推动", "抗压"))]
    if soft_lines and core_n >= 3:
        line = soft_lines[0]
        g.point(
            "soft", "跨部门协作：举一次真实的推动过程",
            line if len(line) <= 34 else line[:32] + "…",
            "",
            f"岗位要求「{'、'.join(w for w in ('沟通', '协作', '协调') if w in line) or '协作'}」。"
            f"请举一次您需要说服别人配合的事：对方为什么不愿意、您怎么推动的、最后结果如何？",
            ["遇到推不动的时候，您做了什么", "有没有把事办砸过的例子"],
            "能说清对方顾虑、自己的动作和最终结果，承认办砸过的部分",
            "只说「我沟通能力好」，举不出具体的人和事",
            priority=3, gap=False,
        )

    # ③ JD 加分项：只保留前两类没覆盖到的，且排除纯年限/学历类（那些归硬门槛）
    for line in (items.get("bonus") or [])[:2]:
        if re.search(r"\d+\s*年以上", line) or re.search(r"学历|以上职称", line):
            continue
        terms = _terms_of(line)
        if terms and all(t in picked_terms for t in terms):
            continue
        g.point(
            "bonus", f"加分项确认：{line[:26]}",
            line if len(line) <= 34 else line[:32] + "…",
            "",
            f"JD 把「{line[:40]}」列为优先条件。您实际用到什么程度？请举一个用它的场景。",
            ["是在什么业务场景下用的", "和替代方案比，它好在哪、限制在哪"],
            "有真实使用场景，能说出限制和替代方案",
            "只是听说过、培训过，拿不出落地场景",
            priority=3,
        )

    # 复试时间有限：整体收敛到 7 条以内，优先保留高优先级点
    if len(g.keypoints) > 7:
        g.keypoints.sort(key=lambda x: x["priority"])
        del g.keypoints[7:]


def _check_overall(g: _Guide, bars: Dict, dims: Dict):
    conf = int(bars.get("confidence") or 0)
    conf_min = int(bars.get("confidence_min") or 70)
    if conf < conf_min:
        reasons = []
        sig = bars.get("confidence_signals") or {}
        if sig.get("agreement") is not None and sig["agreement"] < 60:
            reasons.append(f"规则与模型判档一致率仅 {sig['agreement']}%")
        if (sig.get("evidence") or 0) < 80:
            reasons.append(f"证据覆盖 {sig.get('evidence')}%")
        if (sig.get("hard_certainty") or 0) < 100:
            reasons.append(f"硬门槛确定性 {sig.get('hard_certainty')}%")
        g.doubt("overall", "整体结论", "mid",
                f"整体置信度 {conf} 低于复核线 {conf_min}",
                "三个信号里有短板：" + ("；".join(reasons) if reasons else "判档依据不足") +
                "。分数本身可以参考，但不宜作为唯一决策依据",
                "confidence_signals")

    for key, d in dims.items():
        if d.get("diverged_big"):
            g.doubt(key, d.get("label") or key, "mid",
                    f"{d.get('label')}判档分歧 ≥2 档：模型判 {d.get('llm_level_rejected')}，"
                    f"规则判 {d.get('level_rule')}",
                    "两边差两档以上说明信息量不足以支撑单一结论，已按规则档计分，需人工定档",
                    f"{key} 维度 · 分歧")
            g.ask(key, d.get("label") or key,
                  f"关于{d.get('label')}，系统给出的判断存在分歧。"
                  f"请针对这一点补充一个能直接说明水平的实例。",
                  "实例是否具体、可追问", priority=2)
        # 一档内的分歧属于正常波动，不构成复试要问的点，只在汇总里计数

    for flag in bars.get("flags") or []:
        if "等级按档位矩阵校正" in str(flag):
            g.doubt("overall", "整体结论", "low",
                    str(flag),
                    "按档位矩阵规则调整了等级，原始分与最终等级不完全对应，"
                    "面试时以维度档位为准，不要只看总分",
                    "flags · 等级校正")


def _check_missing_dims(g: _Guide, dims: Dict):
    """整维无数据：该维度按中性分计入，不奖不罚，但必须当面补齐"""
    prompts = {
        "industry": ("过往行业与目标行业是否一致", "请说明每段工作所属的行业，以及主要负责的业务线"),
        "salary": ("薪资与地点预期是否可达成", "请确认您的期望薪资区间与可接受的工作地点"),
        "hard": ("学历与年限是否满足岗位门槛", "请确认最高学历、毕业时间与累计相关工作时长"),
        "stability": ("任职时长是否健康", "请给出每段工作的起止年月"),
    }
    for key, d in dims.items():
        if key == "skill" or not d.get("missing"):
            continue
        label = d.get("label") or key
        q_text = prompts.get(key, (label, f"请补充能说明{label}的具体信息"))[1]
        item = g.doubt(key, label, "mid",
                       f"{label}维度没有可用数据，判档按中性分计入",
                       "这一维不参与加分也不扣分，等于把判断权完全交给面试——需要当面核清楚",
                       f"{key} 维度 · 数据缺失")
        g.ask(key, label, q_text + "？",
              "能否当场给出明确事实，而不是「差不多」「好几年」", priority=2,
              doubt_ids=[item["id"]])
        g.verify(key, label, f"{label}信息补全",
                 f"复试前请候选人补齐{label}相关字段，或在复试记录中当场确认并回填",
                 doubt_ids=[item["id"]])


def _renumber(g: _Guide):
    """排完序后重新编号，保证前端看到的顺序与编号一致"""
    for i, k in enumerate(g.keypoints):
        k["id"] = f"K{i + 1}"
    dmap = {}
    for i, d in enumerate(g.doubts):
        old = d["id"]
        d["id"] = f"D{i + 1}"
        dmap[old] = d["id"]
    for q in g.questions:
        q["doubts"] = [dmap.get(x, x) for x in q["doubts"]]
    for i, q in enumerate(g.questions):
        q["id"] = f"Q{i + 1}"
    for v in g.verifications:
        v["doubts"] = [dmap.get(x, x) for x in v["doubts"]]
    for i, v in enumerate(g.verifications):
        v["id"] = f"V{i + 1}"


def build_guide(resume, jd, bars: Dict) -> Dict:
    """生成复试提纲。bars 必须是 compute() 的完整返回值"""
    if not bars:
        return {
            "readiness": "该简历尚未判档，无法生成复试提纲", "tone": "normal",
            "headline": "", "keypoints": [], "doubts": [], "questions": [],
            "verifications": [],
            "counts": {"keypoints": 0, "gaps": 0, "doubts": 0, "high": 0,
                       "questions": 0, "verifications": 0, "blocking": 0},
        }
    dims = bars.get("dimensions") or {}
    gate = bars.get("hard_gate") or {}
    g = _Guide()

    if jd is not None:
        _extract_keypoints(g, resume, jd)
        _check_gate(g, resume, jd, gate)
        _check_skill(g, resume, jd, dims)
        _check_industry(g, resume, jd, dims)
        _check_stability(g, resume, dims)
        _check_salary_location(g, resume, jd, dims)
        _check_missing_dims(g, dims)
    _check_overall(g, bars, dims)

    g.keypoints.sort(key=lambda x: (x["priority"], x["id"]))
    g.doubts.sort(key=lambda x: SEVERITY_RANK.get(x["severity"], 9))
    g.questions.sort(key=lambda x: (x["priority"], SEVERITY_RANK.get(
        next((d["severity"] for d in g.doubts if d["id"] in x["doubts"]), "mid"), 9)))
    # 验证项：阻断项排最前
    g.verifications.sort(key=lambda x: (not x["blocking"], x["id"]))

    high = [d for d in g.doubts if d["severity"] == "high"]
    blocking = [v for v in g.verifications if v["blocking"]]
    gaps = [k for k in g.keypoints if k["gap"]]
    grade = bars.get("grade")
    kp_n = len(g.keypoints)
    if blocking:
        readiness, tone = "有阻断项，先核实再决定是否约面", "blocked"
    elif high:
        readiness, tone = f"可约面，按 {kp_n} 个面试点走，重点追问 {len(high)} 项", "caution"
    elif grade == "C":
        readiness, tone = "当前判档为 C，是否复试建议先看下方疑点再定", "caution"
    elif g.doubts:
        readiness, tone = f"可约面，{kp_n} 个面试点 + {len(g.doubts)} 项常规确认", "normal"
    else:
        readiness, tone = f"未发现实质疑点，按 {kp_n} 个面试点过一遍即可", "clear"

    parts = []
    if kp_n:
        seg = f"{kp_n} 个关键面试点"
        if gaps:
            seg += f"（{len(gaps)} 项简历未体现，需当面确认）"
        parts.append(seg)
    if g.doubts:
        seg = f"{len(g.doubts)} 个疑点"
        extra = []
        if blocking:
            extra.append(f"{len(blocking)} 个阻断项")
        if high:
            extra.append(f"{len(high)} 个高优先")
        parts.append(seg + ("（" + "、".join(extra) + "）" if extra else ""))
    if not parts:
        headline = "这轮判档没有留下需要追问的点，简历信息与岗位要求基本对得上"
    else:
        headline = "；".join(parts)
        if g.questions:
            headline += f"，共 {len(g.questions)} 问"
        if g.verifications:
            headline += f"，核验 {len(g.verifications)} 项"

    _renumber(g)

    return {
        "readiness": readiness,
        "tone": tone,
        "headline": headline,
        "keypoints": g.keypoints,
        "doubts": g.doubts,
        "questions": g.questions,
        "verifications": g.verifications,
        "counts": {
            "keypoints": len(g.keypoints),
            "gaps": len(gaps),
            "doubts": len(g.doubts),
            "high": len(high),
            "questions": len(g.questions),
            "verifications": len(g.verifications),
            "blocking": len(blocking),
            "minor_divergence": sum(1 for d in dims.values() if d.get("diverged")),
        },
        "grade": bars.get("grade"),
        "score": bars.get("score"),
        "confidence": bars.get("confidence"),
        "level_summary": bars.get("level_summary"),
        "needs_review": bars.get("needs_review"),
    }
