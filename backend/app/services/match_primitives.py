"""匹配判定原语（V2.11.6）

把「专业匹配 / 技能覆盖 / 证书同义」这些**判定逻辑**从打分器里抽出来单独成模块，
让两套打分器共用同一套口径：

    scoring_service（旧五维连续分）─┐
                                   ├─→ match_primitives（本模块）
    bars_service（BARS 行为锚定）───┘

为什么要下沉：
1. 旧算法把岗位要求「财务/会计/金融」当整串比对，把「中级职称」与「中级会计师」
   当字面比对，导致专业与证书被误判为不达标；
2. 同一个 JD 在「简历库」和「评审页」给出两个分数，根因就是两套判定各写一份。

本模块只依赖标准库与 app.utils.text，**不反向依赖任何 service**，
因此两个打分器都可以安全 import，不会形成循环导入。
"""
import re
from typing import Dict, List, Optional

from app.utils.text import to_json_array

# ---------------------------------------------------------------------------
# 技能归一
# ---------------------------------------------------------------------------
# 技能同义词归一（只做常见技术/系统别名，避免过度联想）
_SKILL_ALIAS = {
    "sql server": "sqlserver", "mssql": "sqlserver", "sqlserver": "sqlserver",
    "postgresql": "postgres", "postgre": "postgres", "pgsql": "postgres",
    "javascript": "js", "typescript": "ts", "node.js": "nodejs", "node": "nodejs",
    "spring boot": "springboot", "spring cloud": "springcloud",
    "my sql": "mysql", "oracle db": "oracle",
    "用友u8": "yonyouu8", "用友 u8": "yonyouu8", "u8": "yonyouu8", "u8cloud": "yonyouu8",
    "用友nc": "yonyounc", "nc": "yonyounc",
    "金蝶k3": "kingdeek3", "k3": "kingdeek3", "k3cloud": "kingdeek3",
    "excel": "excel", "microsoft excel": "excel", "office": "office", "wps": "wps",
}

# 岗位要求侧：中文技术/职能词（出现在 JD 原文即视为岗位要求）
_ZH_SKILL_DICT = (
    "ERP", "SAP", "用友", "金蝶", "数据库", "服务器", "网络", "系统运维", "运维",
    "实施", "交付", "项目管理", "需求分析", "需求调研", "数据迁移", "接口", "报表",
    "财务", "会计", "成本", "预算", "核算", "审计", "税务", "资金", "应收", "应付",
    "总账", "存货", "进销存", "合并报表", "财务分析", "内部控制", "凭证", "报税",
    "测试", "部署", "监控", "故障排查", "问题排查", "权限管理", "流程优化",
    "数据清洗", "数据统计", "机器学习", "爬虫",
)

# 软性要求不计入技能覆盖（沟通/团队等由面试评估，避免虚高）
_SOFT_TERMS = {"沟通", "团队", "协作", "学习能力", "责任心", "抗压", "表达", "执行力", "逻辑"}

# 抽取岗位要求时过滤的泛词（不是可核验的技能）
_GENERIC_TERMS = {
    "技术", "经验", "能力", "相关", "优先", "熟悉", "精通", "了解", "具备",
    "负责", "参与", "编写", "处理", "确保", "配合", "良好", "以上", "以及",
    "进行", "文档", "记录", "状态", "部门", "业务", "工作", "要求", "岗位",
    "监控", "优化", "管理", "分析", "维护", "支持",
}

_EN_STOPWORDS = {
    "and", "or", "the", "with", "for", "from", "that", "this", "are", "was",
    "will", "can", "able", "good", "have", "has", "you", "our", "job", "work",
    "server", "system", "systems", "data", "management", "business", "support",
    "service", "technology", "platform", "cloud", "engineer", "experience",
    "years", "year", "plus", "etc", "other", "related", "above", "more",
}

# 复合英文产品名：整体抽取，避免 "SQL Server" 被拆成 SQL + Server 重复计数
_EN_COMPOUNDS = (
    "SQL Server", "Spring Boot", "Spring Cloud", "Node.js", "Power BI",
    "Windows Server", "Office 365", "Data Warehouse", "Azure AD",
)

# 同义词组：同组任一词命中即视为该要求被满足
_TERM_SYNONYMS = (
    {"ERP", "ERP系统", "企业资源计划", "erp软件"},
    {"数据库", "数据库管理", "DB", "数据管理"},
    {"SQL", "SQL语言", "结构化查询"},
    {"SQL Server", "sqlserver", "MSSQL"},
    {"运维", "系统运维", "IT运维", "运维经验", "维护", "系统维护"},
    {"问题排查", "故障排查", "故障处理", "异常处理", "排障", "troubleshooting"},
    {"实施", "实施经验", "实施顾问", "系统实施"},
    {"交付", "项目交付", "交付经验"},
    {"需求分析", "需求调研", "需求梳理"},
    {"财务分析", "财务分析能力", "经营分析"},
    {"成本", "成本管理", "成本核算", "成本控制"},
    {"预算", "预算管理", "全面预算"},
    {"报表", "财务报表", "报表编制", "合并报表"},
    {"税务", "报税", "税务筹划", "纳税申报"},
    {"审计", "内部审计", "审计经验"},
    {"Excel", "电子表格", "办公软件"},
    {"Python", "python开发"},
    {"Java", "java开发"},
)


def _norm_skill(text: str) -> str:
    """技能归一化：小写、去空格与常见分隔符、套用别名表"""
    s = (text or "").strip().lower()
    s = re.sub(r"[\s\-_/·、，,。.()（）]+", "", s)
    for raw, alias in _SKILL_ALIAS.items():
        if s == re.sub(r"[\s\-_/·、，,。.()（）]+", "", raw.lower()):
            return alias
    return s


def _alias_key(text: str) -> str:
    return re.sub(r"[\s\-_/·、，,。.()（）]+", "", (text or "").strip().lower())


# ---------------------------------------------------------------------------
# 岗位要求抽取 + 技能覆盖率（双向口径）
# ---------------------------------------------------------------------------
def jd_requirements(jd_text: str, jd_tags=None) -> List[str]:
    """从 JD 抽取「岗位要求侧」的技术/职能词

    优先级：JD 标签 > 复合产品名 > 中文技术词 > 英文单独词；
    同义词组内只保留一个代表（避免「数据库 / 数据库管理」「ERP / ERP系统」重复计数）。
    """
    text = jd_text or ""
    candidates, seen = [], set()

    def push(t):
        t = str(t or "").strip()
        if not t or len(t) < 2:
            return
        if any(s in t for s in _SOFT_TERMS):
            return
        if _norm_skill(t) in {_norm_skill(g) for g in _GENERIC_TERMS}:
            return
        key = _norm_skill(t)
        if key and key not in seen:
            seen.add(key)
            candidates.append(t)

    for t in to_json_array(jd_tags):
        push(t)
    low = text.lower()
    for c in _EN_COMPOUNDS:
        if c.lower() in low:
            push(c)
    for word in _ZH_SKILL_DICT:
        if word.lower() in low:
            push(word)
    for w in re.findall(r"[A-Za-z][A-Za-z0-9+.#]{1,15}", text):
        if w.lower() not in _EN_STOPWORDS:
            push(w)

    # 同义词组归并：一组只保留第一个（标签优先，故更贴近用人方原话）
    group_of = {}
    for idx, group in enumerate(_TERM_SYNONYMS):
        for g in group:
            group_of[_norm_skill(g)] = idx
    used_groups, out = set(), []
    for t in candidates:
        gid = group_of.get(_norm_skill(t))
        if gid is not None:
            if gid in used_groups:
                continue
            used_groups.add(gid)
        out.append(t)
    return out[:12]


def _term_hit(term: str, haystack_norm: str) -> bool:
    """判断某条岗位要求是否被简历满足（含同义词组）"""
    n = _norm_skill(term)
    if n and n in haystack_norm:
        return True
    for group in _TERM_SYNONYMS:
        if term in group or any(_norm_skill(g) == n for g in group):
            if any(_norm_skill(g) in haystack_norm for g in group):
                return True
    return False


def skill_coverage(jd_text: str, resume_skills: List[str], resume_text: str = "",
                   jd_tags=None) -> Dict:
    """技能覆盖度（双向口径）

    旧口径只算「简历技能字符串是否原样出现在 JD 里」，分母是简历技能总条数：
    简历写了 14 项技能、JD 只提 3 项，覆盖率天然只有 20%，中文一改写直接判 0 命中。
    这里改为两侧各占一半：
      简历侧 = 简历技能被岗位提及的比例（强命中 1.0 / 子词弱命中 0.5）
      岗位侧 = 岗位要求被简历满足的比例（同义词组 + 双向包含）
    """
    jd_norm = _norm_skill(jd_text)
    jd_raw = (jd_text or "").lower()
    skills = [s for s in (resume_skills or []) if str(s).strip()]
    reqs = jd_requirements(jd_text, jd_tags)

    haystack = _norm_skill((resume_text or "")[:6000] + " " + " ".join(map(str, skills)))
    req_hits = [r for r in reqs if _term_hit(r, haystack)]
    req_side = (len(req_hits) / len(reqs)) if reqs else None

    if not skills:
        if not (resume_text or "").strip():
            # 简历既无技能清单也无正文：完全无证据，交由上层判为「未判档」，
            # 不能因为没数据就判 0 命中（那会把解析缺口当成能力缺失）
            return {
                "coverage": None, "strong": [], "weak": [], "total": 0,
                "req_total": len(reqs), "req_hits": [],
                "skill_side": None, "req_side": None,
            }
        return {
            "coverage": (0.6 * req_side if req_side is not None else None),
            "strong": [], "weak": [], "total": 0,
            "req_total": len(reqs), "req_hits": req_hits,
            "skill_side": None, "req_side": req_side,
        }

    strong, weak = [], []
    # 技能 → 同义词组：简历侧同样按同义组判定，
    # 否则「成本核算」会因为 JD 写的是「成本控制」而被漏掉
    group_members = {}
    for group in _TERM_SYNONYMS:
        keys = [_norm_skill(g) for g in group]
        for k in keys:
            group_members.setdefault(k, keys)
    for s in skills:
        n = _norm_skill(s)
        if not n:
            continue
        if n in jd_norm or _alias_key(s) in jd_norm:
            strong.append(s)
            continue
        grp = group_members.get(n)
        if grp and any(g in jd_norm for g in grp):
            strong.append(s)
            continue
        tokens = [t for t in re.split(r"[\s\-_/·、，,（）()]+", str(s).lower()) if len(t) >= 2]
        if any(t in jd_raw for t in tokens):
            weak.append(s)

    skill_side = (len(strong) + 0.5 * len(weak)) / len(skills)
    if req_side is None:
        coverage = skill_side
    else:
        coverage = 0.5 * skill_side + 0.5 * req_side
    return {
        "coverage": min(1.0, coverage),
        "strong": strong,
        "weak": weak,
        "total": len(skills),
        "req_total": len(reqs),
        "req_hits": req_hits,
        "skill_side": round(skill_side, 3),
        "req_side": (None if req_side is None else round(req_side, 3)),
    }


# ---------------------------------------------------------------------------
# 专业匹配
# ---------------------------------------------------------------------------
_MAJOR_GROUPS = [
    ("计算机", ["计算机", "软件", "信息管理", "信息工程", "信息安全", "网络工程",
                "人工智能", "数据科学", "大数据", "物联网", "电子", "通信"]),
    ("财会", ["会计", "财务", "金融", "审计", "经济", "财政", "税务", "统计"]),
    ("机械", ["机械", "机电", "自动化", "材料", "工业工程"]),
    ("管理", ["工商管理", "人力资源", "行政管理", "市场营销", "物流"]),
]


def major_group(name: str):
    """专业归大类：软件工程 与 计算机/信息管理 同属计算机类，不算跨专业"""
    n = str(name or "")
    for group, members in _MAJOR_GROUPS:
        if any(m in n for m in members):
            return group
    return None


def major_matches(req_major: str, got_major: str) -> bool:
    """专业匹配：岗位要求常写「财务/会计/金融」，先拆开逐段比，再按专业大类兜底

    旧实现拿整串做包含判断（`req_major in got_major`），把「财务/会计/金融」
    当成一个词，于是「会计学」「财务学」全部被判成专业不符。
    """
    if not req_major or not got_major:
        return False
    segments = [s.strip() for s in re.split(r"[/、，,;；或|]+", req_major) if s.strip()]
    if not segments:
        segments = [req_major]
    for seg in segments:
        if seg in got_major or got_major in seg:
            return True
        # 「计算机」这类上位词命中「计算机软件」也算对口
        if len(seg) >= 2 and seg in got_major:
            return True
    if got_major in req_major or req_major in got_major:
        return True
    # 同专业大类（软件工程 vs 计算机/信息管理）视为对口
    req_group = major_group(req_major)
    got_group = major_group(got_major)
    return bool(req_group and req_group == got_group)


# ---------------------------------------------------------------------------
# 证书同义判定
# ---------------------------------------------------------------------------
# 岗位写「中级职称」，简历写「中级会计师 / 会计中级职称」，字面不匹配会被误判缺证。
# 这里按「职称级别 + 专业方向」两层判定：
#   级别：正高级 > 高级 > 中级 > 助理 > 初级 > 员级（要求中级，拿到高级算满足）
#   方向：剥掉级别词后比对专业名（会计师 ≠ 经济师）
_CERT_TIERS = (
    ("正高级", 5), ("高级", 4), ("中级", 3), ("助理", 2), ("初级", 1), ("员级", 0),
)

# 泛称后缀：剥掉后剩下的为空，说明岗位只写了「中级职称」这类不限方向的写法
_CERT_GENERIC_TAIL = ("专业技术资格", "资格证", "职称", "资格", "证书")

# 完全等价的不同写法
_CERT_SYNONYMS = (
    {"注册会计师", "cpa", "执业cpa", "执业cpa会员", "cpa会员"},
    {"注册税务师", "税务师", "税务师资格证", "cta"},
    {"会计师", "中级会计师", "高级会计师", "注册会计师"},
    {"经济师", "中级经济师", "高级经济师"},
    {"审计师", "中级审计师", "高级审计师"},
    {"统计师", "中级统计师", "高级统计师"},
    {"一级建造师", "一级建造师证"},
    {"二级建造师", "二级建造师证"},
    {"管理会计师", "cma"},
)

# 已知证书的默认级别（证书名里没有「中级/高级」等字样时用这张表兜底）
_CERT_DEFAULT_TIER = {
    "注册会计师": 5, "cpa": 5, "执业cpa": 5, "执业cpa会员": 5, "cpa会员": 5,
    "税务师": 3, "注册税务师": 3, "税务师资格证": 3, "cta": 3,
    "会计师": 3, "中级会计师": 3, "高级会计师": 4,
    "经济师": 3, "中级经济师": 3, "高级经济师": 4,
    "审计师": 3, "中级审计师": 3, "高级审计师": 4,
    "统计师": 3, "中级统计师": 3, "高级统计师": 4,
    "管理会计师": 3, "cma": 3,
    "一级建造师": 4, "二级建造师": 3,
}

_CERT_PUNCT = re.compile(r"[\s\-_/·、，,。.()（）\[\]【】:：;；'\"\\|]+")


def _norm_cert(text) -> str:
    """证书名归一化：去空白与标点，转小写"""
    return _CERT_PUNCT.sub("", str(text or "").strip().lower())


def _cert_tier(text: str) -> Optional[int]:
    """取职称级别（证书名无级别字样时查默认表，仍查不到返回 None）"""
    for word, level in _CERT_TIERS:
        if word in text:
            return level
    return _CERT_DEFAULT_TIER.get(text)


def _strip_tier(text: str) -> str:
    """剥掉级别词与泛称后缀，剩下的就是专业方向"""
    s = text
    for word, _ in _CERT_TIERS:
        if word in s:
            s = s.replace(word, "")
    for tail in _CERT_GENERIC_TAIL:
        if s.endswith(tail):
            s = s[: -len(tail)]
            break
    return s


def _cert_same_group(a: str, b: str) -> bool:
    for group in _CERT_SYNONYMS:
        if a in group and b in group:
            return True
    return False


def cert_matches(req: str, got: str) -> bool:
    """岗位要求的证书是否被简历满足（职称级别 + 专业方向 + 同义组）"""
    nr, ng = _norm_cert(req), _norm_cert(got)
    if not nr or not ng:
        return False
    # 1) 归一化后互相包含（含「中级职称 ⊂ 会计中级职称」这类包含关系）
    if nr in ng or ng in nr:
        return True
    tr, tg = _cert_tier(nr), _cert_tier(ng)
    if tr is None or tg is None:
        # 2) 任一侧没有级别信息 → 只能靠同义组
        return _cert_same_group(nr, ng)
    if tg < tr:
        # 3) 级别不够（岗位要中级，简历只有初级）
        return False
    rc, gc = _strip_tier(nr), _strip_tier(ng)
    if not rc or not gc:
        # 4) 岗位只写「中级职称」这类泛称，不限专业方向
        return True
    if rc in gc or gc in rc:
        # 5) 专业方向一致（会计师 ⊂ 会计）
        return True
    return _cert_same_group(nr, ng)


def cert_matches_any(req: str, got_certs) -> bool:
    """简历证书清单里是否有任意一张能满足岗位要求"""
    return any(cert_matches(req, g) for g in (got_certs or []))


# ---------------------------------------------------------------------------
# 行业占位值
# ---------------------------------------------------------------------------
# 简历里常写「不限行业」「无经验限制」，这是求职者的偏好而非过往行业，
# 当成真行业去跟岗位目标行业比对会误判成「跨行业」，应按无数据处理。
_PLACEHOLDER_INDUSTRY = {
    "不限行业", "不限", "无", "无限制", "任意", "待定", "不限岗位", "都可以",
    "不限地域", "无特殊要求", "暂无", "无经验限制",
}


def is_placeholder_industry(text) -> bool:
    """判断行业字段是否为「不限/待定」这类占位写法"""
    s = str(text or "").strip()
    if not s:
        return True
    return s in _PLACEHOLDER_INDUSTRY
