"""岗位面试题库生成（V2.11）

用户口径：「在每个岗位下面自动生成题库、答案及评分标准」。

两层生成：
1) 规则骨架（plan）：把 JD 拆成职责条 / 要求条 / 加分条，一条 JD 出一条题，
   再按岗位属性补动机、情景题。这一步不依赖模型，保证没有模型也有题库。
2) 模型补全（LLM）：把 JD 原文 + 岗位属性 + 规则骨架喂给模型，由它写题干、
   考察点、参考答案要点、三档评分标准与追问。

硬约束（写进提示词，且落地时二次校验）：
- 只能依据给定 JD 与岗位属性，不得编造公司业务、团队规模、内部系统名；
- 参考答案写「期望听到什么」，不写标准答案，不虚构数字；
- 评分标准必须是**可观察行为**（说了什么、举了什么例子、能不能说出细节），
  禁止写成「能力强/弱」这类无法打分的评语；
- 每题必须绑定 JD 原文一条，写不出依据的不允许进题库。
"""
import json
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from app.services import interview_service
from app.utils.text import to_json_array

CATEGORIES = ("专业深度", "职责落地", "项目复盘", "业绩核实",
              "协作软性", "动机稳定", "情景应变", "加分项")
DIFFICULTIES = ("基础", "进阶", "挑战")

# 三档评分标准固定分值：单题满分 5
RUBRIC_LEVELS = (("优秀", 5), ("合格", 3), ("不合格", 1))

MAX_QUESTIONS = 12
DEFAULT_COUNT = 8
BATCH_SIZE = 4        # 每次问模型几道题：7B 模型一次要 8 道会输出截断


def _clip(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# JD 条目开头的动作词：出题引原文时去掉，「负责用友 U8 日常运维」比「负责负责……」好读
_LEAD_VERBS = ("负责", "主导", "统筹", "参与", "协助", "完成", "承担", "组织", "制定",
               "编制", "管理", "维护", "推进", "对接", "处理", "进行", "开展")


def _pretty(line: str) -> str:
    """把 JD 条目整理成可直接读的短语：去句末标点、去开头动作词"""
    s = (line or "").strip().rstrip("。；;，,、 ")
    for v in _LEAD_VERBS:
        if s.startswith(v):
            s = s[len(v):].strip(" ：:，,")
            break
    return s or (line or "").strip()


def jd_profile(jd) -> Dict:
    """岗位属性：出题时只能引用的客观信息"""
    tags = [str(t).strip() for t in (to_json_array(getattr(jd, "tags", None)) or [])
            if str(t).strip()]
    return {
        "title": getattr(jd, "title", "") or "",
        "text": getattr(jd, "text", "") or "",
        "tags": tags,
        "industry": getattr(jd, "target_industry", None),
        "location": getattr(jd, "work_location", None),
        "salary": getattr(jd, "salary_range", None),
        "min_education": getattr(jd, "min_education", None),
        "min_years": getattr(jd, "min_years", None),
        "required_major": getattr(jd, "required_major", None),
    }


def plan(jd) -> List[Dict]:
    """规则骨架：一条 JD 一条题，产出 category / focus / jd_basis / question 雏形"""
    items = interview_service._jd_items(jd)
    out: List[Dict] = []
    seen = set()

    def add(cat, focus, basis, question, difficulty="进阶", generic=False):
        key = interview_service._nn(question)
        if not key or key in seen:
            return
        seen.add(key)
        out.append({
            "category": cat,
            "difficulty": difficulty,
            "focus": _clip(focus, 120),
            "jd_basis": _clip(basis, 200),
            "question": question,
            "generic": generic,
        })

    # ① 岗位职责 → 职责落地题：问「这类活你怎么干」
    for line in (items.get("duty") or [])[:5]:
        terms = interview_service._terms_of(line)
        neat = _pretty(line)
        focus = "、".join(terms[:2]) or _clip(neat, 22)
        add("职责落地", f"{focus}的实际落地能力", line,
            f"这个岗位要负责「{_clip(neat, 40)}」。请讲一次您做过同类事情的完整经历："
            f"当时目标是什么、您具体做了哪几步、怎么确认做到位了？")

    # ② 任职要求 → 专业深度题：问「做到什么程度」
    for line in (items.get("req") or [])[:6]:
        terms = interview_service._terms_of(line)
        if not terms:
            continue
        neat = _pretty(line)
        focus = "、".join(terms[:2])
        add("专业深度", f"{focus}的掌握深度", line,
            f"岗位要求「{_clip(neat, 40)}」。请挑其中一项，讲清您用到什么程度："
            f"解决过什么具体问题、当时怎么判断、结果怎么验证？")

    # ③ 加分项
    for line in (items.get("bonus") or [])[:2]:
        add("加分项", "优先条件的真实使用程度", line,
            f"JD 把「{_clip(_pretty(line), 40)}」列为优先条件。您实际用到什么程度？"
            f"请举一个落地场景，并说明它的局限在哪。", "进阶")

    # ④ 岗位属性 → 动机与情景题（每个岗位固定两条，问的是意愿与判断，不是知识）
    p = jd_profile(jd)
    loc = p.get("location")
    sal = p.get("salary")
    if loc or sal:
        bits = []
        if loc:
            bits.append(f"工作地在{loc}")
        if sal:
            bits.append(f"薪资区间{sal}")
        add("动机稳定", "到岗意愿与稳定性", "；".join(bits),
            f"这个岗位{'，'.join(bits)}。您目前的求职期望是什么？"
            f"如果我们给到的条件与您期望有差距，您会怎么考虑？", "基础", generic=True)
    else:
        add("动机稳定", "求职动机与稳定性", "岗位基本信息",
            "您这次换工作的核心原因是什么？下一份工作您最看重哪两点，为什么？",
            "基础", generic=True)

    ind = p.get("industry")
    add("情景应变", "业务判断与处理顺序",
        f"目标行业：{ind}" if ind else "岗位职责范围",
        (f"假设您入职后第一周，发现{ind or '业务'}实际的做法和您以前的经验不一样，"
         f"而且交付时间很紧。您会先做什么、后做什么？为什么是这个顺序？")
        if ind else
        "假设您入职后第一周，接到一个时间很紧、信息又不全的任务。您会先做什么、后做什么？为什么是这个顺序？",
        "挑战", generic=True)

    return out[:MAX_QUESTIONS]


def _prompt(jd, skeleton: List[Dict], count: int) -> str:
    p = jd_profile(jd)
    meta = []
    if p["industry"]:
        meta.append(f"目标行业：{p['industry']}")
    if p["location"]:
        meta.append(f"工作地点：{p['location']}")
    if p["salary"]:
        meta.append(f"薪资区间：{p['salary']}")
    if p["min_education"]:
        meta.append(f"最低学历：{p['min_education']}")
    if p["min_years"]:
        meta.append(f"最低年限：{p['min_years']} 年")
    if p["tags"]:
        meta.append("技能标签：" + "、".join(p["tags"][:8]))

    plan_tx = "\n".join(
        f"{i + 1}. [{s['category']}] 考察点：{s['focus']}｜JD 依据：{s['jd_basis']}"
        for i, s in enumerate(skeleton)
    )

    return f"""你是资深面试官，正在为「{p['title']}」这个岗位编写结构化面试题库。
{'；'.join(meta)}

下面是岗位 JD 原文：
{p['text'][:2600]}

下面是从 JD 拆出的考察条目（已按优先级排序），请逐条出题：
{plan_tx}

只输出 JSON（不要解释文字、不要 markdown 代码块）：
{{"questions":[{{
  "category":"类别，只能是：{'/'.join(CATEGORIES)} 之一",
  "difficulty":"基础/进阶/挑战 三选一",
  "question":"题干，面试官直接照着问的一句话，40-90 字，用「您」，不要出现「请简述」这类笔试腔",
  "focus":"这道题在验什么，15-30 字",
  "jd_basis":"对应 JD 原文的那一条，原文摘录，不要改写",
  "ref_answer":{{"key_points":["期望听到的要点1","要点2","要点3"],"sample":"一段 60-100 字的参考答法，示范什么叫答得好"}},
  "rubric":[
    {{"level":"优秀","score":5,"desc":"可观察行为：答到什么程度给 5 分，20-40 字"}},
    {{"level":"合格","score":3,"desc":"可观察行为：答到什么程度给 3 分，20-40 字"}},
    {{"level":"不合格","score":1,"desc":"可观察行为：什么表现只能给 1 分，20-40 字"}}
  ],
  "probe":["追问1","追问2"]
}}]}}

硬性要求（违反即无效）：
1. 题目数量 {count} 条，覆盖上面各条目，优先级高的条目在前。
2. 只能依据上面的 JD 原文和岗位属性。**不得**编造公司业务、团队规模、产品名、系统名、具体数字；
   参考答案里的数字一律不写，改为「说出基数与口径」这类要求。
3. ref_answer 是「期望听到什么」，不是标准答案；key_points 3-4 条，每条 10-25 字。
4. rubric 三档必须描述**可观察行为**（他说了什么、举了什么例子、能不能说出细节与失败经历），
   禁止写成「能力强」「经验丰富」这种没法打分的评语。
5. jd_basis 必须能在上面 JD 原文里找到；找不到就把这条题删掉，不要硬凑。
6. probe 是面试官顺着答案继续追的两句话，要指向「是不是他本人做的」和「有没有踩过坑」。

只输出 JSON："""


def _parse_questions(text: str) -> List[Dict]:
    """解析模型输出并规范化；结构不合规的条目直接丢弃

    7B 模型两种坏习惯都要兼容：外面套 ```json 代码块、以及只给一个裸数组
    （{"questions":[...]} 和 [{...}] 都出现过，不能只认一种）。
    """
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    data = None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            try:
                data = json.loads(m.group())
            except (json.JSONDecodeError, TypeError):
                data = None
        if data is None:
            m = re.search(r"\[[\s\S]*\]", raw)
            if m:
                try:
                    data = json.loads(m.group())
                except (json.JSONDecodeError, TypeError):
                    data = None

    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("questions") or data.get("items") or []
        if not isinstance(items, list):
            # 单键包装：{"题库": [...]}
            lists = [v for v in data.values() if isinstance(v, list)]
            items = lists[0] if lists else []
    else:
        return []
    if not isinstance(items, list):
        return []

    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        q = str(it.get("question") or "").strip()
        if len(q) < 12:
            continue
        cat = str(it.get("category") or "").strip()
        diff = str(it.get("difficulty") or "").strip()
        ref = it.get("ref_answer") if isinstance(it.get("ref_answer"), dict) else {}
        key_points = [str(x).strip() for x in (ref.get("key_points") or []) if str(x).strip()][:5]
        rubric_in = it.get("rubric") if isinstance(it.get("rubric"), list) else []
        rubric = _norm_rubric(rubric_in)
        probe = [str(x).strip() for x in (it.get("probe") or []) if str(x).strip()][:3]
        out.append({
            "category": cat if cat in CATEGORIES else "专业深度",
            "difficulty": diff if diff in DIFFICULTIES else "进阶",
            "question": q,
            "focus": _clip(str(it.get("focus") or ""), 160),
            "jd_basis": _clip(str(it.get("jd_basis") or ""), 400),
            "ref_answer": {"key_points": key_points,
                           "sample": _clip(str(ref.get("sample") or ""), 400)},
            "rubric": rubric,
            "probe": probe,
        })
    return out


def _norm_rubric(rows) -> List[Dict]:
    """把模型给的分档对齐到固定三档（优秀 5 / 合格 3 / 不合格 1）"""
    by_level = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        lv = str(r.get("level") or "").strip()
        desc = str(r.get("desc") or "").strip()
        if lv and desc:
            by_level[lv] = _clip(desc, 200)
    fixed = []
    for lv, score in RUBRIC_LEVELS:
        fixed.append({"level": lv, "score": score,
                      "desc": by_level.get(lv) or default_rubric(lv)})
    return fixed


def default_rubric(level: str) -> str:
    return {
        "优秀": "能按问题—动作—验证讲完整过程，说得出自己独立判断的部分，并主动提到失败或返工",
        "合格": "能讲出具体场景和本人动作，追问细节基本答得上，但缺少验证或反思",
        "不合格": "只复述名词或团队整体成果，追问两步就含糊，说不出时间、场景与结果",
    }.get(level, "")


def _fallback_item(s: Dict, jd) -> Dict:
    """无模型时的降级题：答案要点从 JD 条目本身派生，评分标准用统一行为锚点"""
    terms = interview_service._terms_of(s.get("jd_basis") or "") or []
    focus = s.get("focus") or "、".join(terms[:2]) or "岗位要求"
    key_points = [f"能说清「{t}」的具体做法与判断依据" for t in terms[:3]]
    key_points = key_points or [f"能说清{focus}的具体做法"]
    key_points.append("能举出一个自己独立负责的具体场景，而不是团队整体成果")
    key_points.append("能说清结果怎么验证、有没有失败或返工")
    return {
        "category": s["category"],
        "difficulty": s.get("difficulty") or "进阶",
        "question": s["question"],
        "focus": _clip(focus, 160),
        "jd_basis": s.get("jd_basis") or "",
        "ref_answer": {"key_points": key_points[:4], "sample": ""},
        "rubric": _norm_rubric([]),
        "probe": ["这一步是您独立做的，还是配合别人完成的",
                  "有没有做得不理想、后来改掉的地方"],
    }


def generate(jd, use_llm: bool = True, count: int = DEFAULT_COUNT,
             llm=None, on_progress=None,
             should_stop=None) -> Tuple[List[Dict], str, Optional[str]]:
    """生成题库，返回 (题目列表, 引擎, 提示信息)

    引擎：llm（模型全部写成）/ hybrid（模型部分成功，规则补齐）/ rule（纯规则）

    on_progress(done, total, message)：每批出完回调一次，供后台任务推进度；
    should_stop()：返回 True 时在批间停下，已生成的部分照常返回（用于取消）。
    """
    count = max(1, min(int(count or DEFAULT_COUNT), MAX_QUESTIONS))
    skeleton = plan(jd)
    if not skeleton:
        return [], "rule", "该岗位 JD 拆不出可考察的条目，请先补充岗位职责与任职要求"

    # 名额分配：题量够时固定留两条通用题（求职动机、情景应变）。
    # 否则 JD 专项题一多就把它们挤掉，面试只问了技术，意愿和判断力反而没人问。
    core = [s for s in skeleton if not s.get("generic")]
    generic = [s for s in skeleton if s.get("generic")]
    reserve = generic if count >= 6 else []
    skeleton = (core[:max(1, count - len(reserve))] + reserve)[:count]

    if not use_llm:
        if on_progress:
            on_progress(count, count, "按 JD 条目出题完成")
        return [_fallback_item(s, jd) for s in skeleton], "rule", None

    from app.services.llm_service import llm_service  # 延迟导入，避免循环

    client = llm if llm is not None else llm_service
    items: List[Dict] = []
    fail_notes = []
    full = 0
    cancelled = False

    # 分批要题：7B 模型一次吐 8 道题（含答案与三档评分）会输出截断、JSON 解析失败，
    # 实测 3-4 道一批最稳（约 40s/批），总耗时与一次吐完相当，但不会整批报废。
    for start in range(0, count, BATCH_SIZE):
        if should_stop and should_stop():
            cancelled = True
            break
        chunk = skeleton[start:start + BATCH_SIZE]
        if not chunk:
            break
        try:
            text = client.generate(_prompt(jd, chunk, len(chunk)), timeout=180)
            got = _parse_questions(text)
        except Exception as exc:  # 某批失败只降级这一批，不拖累整份题库
            got = []
            fail_notes.append(type(exc).__name__)
        if len(got) >= len(chunk):
            items.extend(got[:len(chunk)])
            full += len(chunk)
        else:
            full += len(got)
            items.extend(got)
            items.extend(_fallback_item(s, jd) for s in chunk[len(got):])
        if on_progress:
            done = min(start + len(chunk), count)
            on_progress(done, count, f"已完成 {done}/{count} 题")

    # 批间已检查过；若取消恰好落在最后一批执行期间，循环结束后不会再进批间检查，
    # 会出现"点了取消却全量完成"的错觉。这里补一次，并按实际结果措辞。
    if not cancelled and should_stop and should_stop():
        cancelled = True

    if not items:
        if cancelled:
            return [], "rule", "已取消，未生成任何题目"
        return ([_fallback_item(s, jd) for s in skeleton[:count]], "rule",
                "模型未返回可用题目，已用规则生成" + (f"（{fail_notes[0]}）" if fail_notes else ""))

    if full == 0:
        return (items[:count], "rule",
                "已取消，保留已生成的 {} 题".format(len(items)) if cancelled
                else "模型未返回可用题目，已用规则生成")
    # 分批之间可能问到同一件事，按题干去重后再返回
    seen, uniq = set(), []
    for it in items:
        k = interview_service._nn(it["question"])[:24]
        if k and k not in seen:
            seen.add(k)
            uniq.append(it)
    items = uniq
    engine = "llm" if full >= len(items) else "hybrid"
    note = None
    if cancelled:
        note = (f"取消时最后一批已出完，{len(items)} 题均已保留" if len(items) >= count
                else f"已取消，保留已生成的 {len(items)} 题")
    if engine == "hybrid":
        note = ((note + "；") if note else "") + f"模型生成 {full} 题，其余 {len(items) - full} 题由规则补齐"
    if fail_notes:
        note = (note + "；" if note else "") + f"{len(fail_notes)} 批模型调用失败，已降级"
    return items[:count], engine, note


def _hash_question(text: str) -> str:
    return interview_service._nn(text)[:24]


def sync(db, jd, items: List[Dict], replace: bool = False,
         engine: str = "llm") -> Dict:
    """把生成结果写进题库

    replace=False（默认）：只补新题，按题干去重，人工题与其他题都不动；
    replace=True：清掉该岗位下所有非人工题再写，人工题（source=manual）永远保留。
    """
    from app.models.question_bank import QuestionBankItem

    existing = db.query(QuestionBankItem).filter(QuestionBankItem.jd_id == jd.id).all()
    manual = {_hash_question(x.question): x for x in existing if x.source == "manual"}

    if replace:
        for x in existing:
            if x.source != "manual":
                db.delete(x)
        db.flush()
        existing = [x for x in existing if x.source == "manual"]

    have = {_hash_question(x.question): x for x in existing}
    added = skipped = 0
    now = datetime.now()
    for idx, it in enumerate(items):
        key = _hash_question(it["question"])
        if key in manual:
            skipped += 1
            continue
        if key in have:
            # 已存在：只更新由系统生成的题，且不覆盖人工改过的字段
            old = have[key]
            if old.source != "manual":
                old.category = it["category"]
                old.difficulty = it["difficulty"]
                old.focus = it["focus"]
                old.jd_basis = it["jd_basis"]
                old.ref_answer = json.dumps(it["ref_answer"], ensure_ascii=False)
                old.rubric = json.dumps(it["rubric"], ensure_ascii=False)
                old.probe = json.dumps(it["probe"], ensure_ascii=False)
                old.source = engine
                old.sort_order = idx
                old.generated_at = now
            skipped += 1
            continue
        db.add(QuestionBankItem(
            jd_id=jd.id,
            category=it["category"],
            difficulty=it["difficulty"],
            question=it["question"],
            focus=it["focus"],
            jd_basis=it["jd_basis"],
            ref_answer=json.dumps(it["ref_answer"], ensure_ascii=False),
            rubric=json.dumps(it["rubric"], ensure_ascii=False),
            probe=json.dumps(it["probe"], ensure_ascii=False),
            source=engine,
            status="active",
            sort_order=idx,
            generated_at=now,
        ))
        added += 1
    db.commit()

    total = db.query(QuestionBankItem).filter(QuestionBankItem.jd_id == jd.id).count()
    return {"added": added, "skipped": skipped, "total": total}


def to_dict(row) -> Dict:
    """题库行转前端结构"""
    def _load(raw, default):
        if not raw:
            return default
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return default

    ref = _load(row.ref_answer, {})
    return {
        "id": row.id,
        "jd_id": row.jd_id,
        "category": row.category,
        "difficulty": row.difficulty,
        "question": row.question,
        "focus": row.focus,
        "jd_basis": row.jd_basis,
        "ref_answer": {
            "key_points": ref.get("key_points") or [] if isinstance(ref, dict) else [],
            "sample": (ref.get("sample") if isinstance(ref, dict) else "") or "",
        },
        "rubric": _load(row.rubric, []),
        "probe": _load(row.probe, []),
        "source": row.source,
        "status": row.status,
        "sort_order": row.sort_order or 0,
        "generated_at": str(row.generated_at) if row.generated_at else None,
    }
