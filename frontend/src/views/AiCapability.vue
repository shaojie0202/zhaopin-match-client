<template>
  <div class="page fade-up">
    <!-- hero -->
    <section class="hero">
      <div class="hero-head">
        <div class="hero-badge"><span class="spark">✦</span> AI 招聘能力基座 <i>core engine</i></div>
        <button class="model-entry" @click="$router.push('/settings')">
          <span class="gear">⚙</span> 模型与接口设置
          <span class="model-cur">{{ modelLabel }}</span>
        </button>
      </div>
      <p class="hero-desc">
        把招聘全链路的判断沉淀成可复用、可审计、可自迭代的 AI 能力：
        接入即结构化，评估靠 BARS 逻辑，面试有 Copilot，校准闭环让模型越用越准。
        当前识别、打分与理由生成使用 <b>{{ modelLabel }}</b>，可在右上角切换本地模型或云端 API。
      </p>
      <div class="hero-nums">
        <div class="hn"><b>{{ h.calls }}</b><span>次能力调用</span></div>
        <div class="hn"><b>{{ h.auto_rate }}</b><span>免人工处理</span></div>
        <div class="hn"><b>{{ h.traceable }}</b><span>判断可追溯</span></div>
        <div class="hn"><b>{{ h.hours_saved }}</b><span>小时节省人工</span></div>
      </div>
    </section>

    <!-- 能力卡 -->
    <div class="caps">
      <section class="cap" v-for="c in caps" :key="c.title">
        <div class="cap-title">{{ c.title }}</div>
        <div class="cap-desc">{{ c.desc }}</div>
        <div class="cap-items">
          <div v-for="it in c.items" :key="it" class="cap-item">{{ it }}</div>
        </div>
      </section>
    </div>

    <!-- 口径说明 -->
    <section class="card">
      <div class="card-title"><span class="dot"></span>口径说明</div>
      <div class="caliber">
        <div><b>适配分</b> = BARS 加权综合分：五维度各判 L3/L2/L1/L0 一档 → 档位分（100/80/60/35）× 维度权重 → 加权平均。简历无证据的维度判 NA，按中性 70 分计入，不奖不罚但会拉低置信度。</div>
        <div><b>等级</b> S≥85 / A≥75 / B≥60 / C&lt;60，并与档位矩阵强制自洽：S 级至少 2 个 L3 且无 L1/L0，A 级不允许出现 L0。</div>
        <div><b>置信度</b> = 三个信号加权得出：① 档位一致性 50% ② 证据覆盖度 30% ③ 硬门槛确定性 20%，低于 {{ barsStat.confidence_min || 70 }} 自动标记「需人工复核」。</div>
        <div><b>硬门槛一票否决</b>：只有学历 / 工作年限<u>明确</u>不达标才否决；字段缺失或由履历推算的值不否决，只降置信度，避免数据问题误杀。</div>
        <div><b>判档引擎</b>：{{ engineText }}。模型判出的档位必须附简历原文证据，证据在原文里找不到就回退规则档位，并记录回退原因。</div>
      </div>
    </section>

    <!-- BARS 评分卡 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>BARS 评分卡 · 五维度 × L0–L3 行为锚点
        <span class="dim">评分卡版本 {{ card.card_version || 'bars-v1' }}，判档与复核都按这张表执行</span>
      </div>
      <div class="lv-legend">
        <span v-for="l in card.levels" :key="l.level" class="lg" :class="'lg-' + l.level">
          {{ l.level }} · {{ l.score }} 分
        </span>
        <span class="lg lg-NA">NA · {{ card.missing?.score ?? 70 }} 分（未判档）</span>
      </div>
      <div class="mtx">
        <div class="mtx-row head">
          <span>维度 / 取证依据</span>
          <span v-for="l in card.levels" :key="l.level">{{ l.level }}</span>
        </div>
        <div class="mtx-row" v-for="d in card.dimensions" :key="d.key">
          <div class="mtx-name">
            {{ d.label }}
            <i>{{ d.evidence_rule }}</i>
          </div>
          <div v-for="l in d.levels" :key="l.level" class="mtx-cell" :class="'cell-' + l.level">
            {{ l.anchor }}
          </div>
        </div>
      </div>
    </section>

    <!-- 判档实况 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>判档实况
        <span class="dim">全部来自已落库的 BARS 结果，不做估算</span>
      </div>
      <div class="calib">
        <div class="cb"><b>{{ barsStat.evaluated || 0 }}</b><span>已判档简历</span></div>
        <div class="cb"><b>{{ barsStat.avg_confidence || 0 }}</b><span>平均置信度</span></div>
        <div class="cb"><b>{{ barsStat.needs_review || 0 }}</b><span>需人工复核</span></div>
        <div class="cb"><b>{{ barsStat.vetoed || 0 }}</b><span>硬门槛否决</span></div>
      </div>
      <div class="dist">
        <div class="dt-row" v-for="d in barsStat.dimension_levels || []" :key="d.key">
          <span class="dt-name">{{ d.label }}</span>
          <div class="dt-bar">
            <i
              v-for="lv in ['L3', 'L2', 'L1', 'L0', 'NA']"
              :key="lv"
              :class="'seg-' + lv"
              :style="{ width: segW(d, lv) }"
            ></i>
          </div>
          <span class="dt-count">{{ d.counts.L3 }} / {{ d.counts.L2 }} / {{ d.counts.L1 }} / {{ d.counts.L0 }} / {{ d.counts.NA }}</span>
        </div>
      </div>
      <div class="eng-row">
        <span>引擎来源：规则 {{ barsStat.engine?.rule || 0 }} · 混合 {{ barsStat.engine?.hybrid || 0 }} · 模型 {{ barsStat.engine?.llm || 0 }}</span>
        <span class="dim">档位分布顺序：L3 / L2 / L1 / L0 / NA</span>
      </div>
    </section>

    <!-- 闭环验证 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>AI 初筛结论 × 实际面试结果
        <span class="dim">验证「AI 说进入」到底准不准</span>
      </div>
      <div class="close-loop">
        <div class="cl-item">
          <span class="pill pill-s">AI 判 S 级</span>
          <b>{{ p.S }}</b><span class="dim">进入面试</span>
          <div class="cl-bar"><i class="b-s" :style="{ width: p.S_rate }"></i></div>
          <span class="cl-rate">{{ p.S_rate }}</span>
        </div>
        <div class="cl-item">
          <span class="pill pill-a">AI 判 A 级</span>
          <b>{{ p.A }}</b><span class="dim">进入面试</span>
          <div class="cl-bar"><i class="b-a" :style="{ width: p.A_rate }"></i></div>
          <span class="cl-rate">{{ p.A_rate }}</span>
        </div>
        <div class="cl-item">
          <span class="pill">人工结论一致率</span>
          <b>{{ ag.rate }}</b><span class="dim">样本 {{ ag.sample }} 条</span>
          <div class="cl-bar"><i class="b-purple" :style="{ width: ag.rate }"></i></div>
          <span class="cl-rate">{{ ag.agree }}/{{ ag.sample }}</span>
        </div>
      </div>
    </section>

    <!-- 维度覆盖 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>AI 判断 vs 人的判断 · 维度覆盖
        <span class="dim">覆盖率越高说明该维度证据越充分</span>
      </div>
      <div class="dims">
        <div class="dm" v-for="d in dims" :key="d.key">
          <div class="dm-head">
            <span>{{ d.label }}</span>
            <b>{{ d.rate }}%</b>
          </div>
          <div class="dm-bar"><i :style="{ width: Math.max(2, d.rate) + '%' }"></i></div>
          <div class="dm-note dim">有数据 {{ d.hit }} / {{ d.total }}</div>
        </div>
      </div>
    </section>

    <!-- 校准闭环 -->
    <section class="card">
      <div class="card-title"><span class="dot"></span>校准闭环 · 标准漂移监控</div>
      <div class="calib">
        <div class="cb"><b>{{ cal.standard_drift }}</b><span>标准漂移</span></div>
        <div class="cb"><b>{{ cal.recent_30d }}</b><span>近 30 天 AI 处理</span></div>
        <div class="cb"><b>{{ cal.ai_evals }}</b><span>AI 评估份数</span></div>
        <div class="cb"><b>{{ cal.correction_rate }}</b><span>纠偏率</span></div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'

const h = ref({ calls: 0, auto_rate: '0%', traceable: '0%', hours_saved: '0' })
const p = ref({ S: 0, A: 0, S_rate: '0%', A_rate: '0%' })
const ag = ref({ rate: '0%', sample: 0, agree: 0 })
const dims = ref([])
const cal = ref({ standard_drift: 0, recent_30d: 0, ai_evals: 0, correction_rate: '0%' })
const modelLabel = ref('本地模型')
const card = ref({ levels: [], dimensions: [], missing: {} })
const barsStat = ref({ levels: [], engine: {}, dimension_levels: [], evaluated: 0 })

const engineText = computed(() => {
  const e = barsStat.value.engine || {}
  const total = (e.rule || 0) + (e.hybrid || 0) + (e.llm || 0)
  if (!total) return '当前未产生判档数据，可在「模型与接口设置」选择规则判档 / 规则+模型复核 / 全部模型判档'
  return `已判档 ${total} 份，其中规则 ${e.rule || 0}、规则+模型复核 ${e.hybrid || 0}、全部模型 ${e.llm || 0}`
})

function segW(d, lv) {
  const total = d.total || 0
  if (!total) return '0%'
  return ((d.counts?.[lv] || 0) / total) * 100 + '%'
}

async function loadModel() {
  try {
    const r = await axios.get('/api/v1/settings/model')
    const d = r.data.data || {}
    if (d.model_provider === 'cloud') {
      modelLabel.value = '云端 API' + (d.cloud_model ? ` · ${d.cloud_model}` : '')
    } else {
      modelLabel.value = '本地模型' + (d.local_model ? ` · ${d.local_model}` : '')
    }
  } catch (e) { /* 设置接口不可用时保持默认 */ }
}

const caps = [
  {
    title: '插入即结构化',
    desc: '简历进来自动清洗、抽取、去重、抽取，无需人工录入',
    items: ['简历解析 0 次', 'PDF/Word/图片 → 结构化文本，扫描件自动 OCR', '入库即脱敏', '姓名/电话/邮箱等敏感字段在入库前隔离'],
  },
  {
    title: '评估靠证据',
    desc: '不看关键词命中，而是逐维度对照行为锚点、引用原文证据',
    items: ['BARS 矩阵判档', 'LLM 按评分卡对档并引用证据，并标 L0–L3 档位', '硬门槛确定性一票否决，避免误杀'],
  },
  {
    title: '面试有副驾',
    desc: '面试官带着准备卡上场：验证清单、问题、红牌预警',
    items: ['面试 Copilot', '按候选人汇总疑点 + 候选问题 + 需要验证的项', '结构化面评'],
  },
  {
    title: '校准能自迭代',
    desc: '人的每次改判都沉淀为规范版本，让模型越用越懂你的标准',
    items: ['纠偏留句', '人工改判 → 归纳共性 → 收敛出新的判断规则', 'AI vs 人 一致率', '维度级口径一致率'],
  },
]

onMounted(async () => {
  loadModel()
  try {
    const c = await axios.get('/api/v1/bars/card')
    card.value = c.data.data
  } catch (e) { /* 评分卡接口不可用时表格留空 */ }
  const res = await axios.get('/api/v1/ai/capability')
  const d = res.data.data
  h.value = d.hero
  p.value = d.screen_pass
  ag.value = d.agreement
  dims.value = d.dimension_agreement
  cal.value = d.calibration
  barsStat.value = d.bars || { levels: [], engine: {}, dimension_levels: [], evaluated: 0 }
})
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 14px; }

.hero {
  padding: 24px 26px;
  border-radius: var(--radius);
  background: linear-gradient(120deg, #4C2A9E 0%, #3A2278 40%, #221846 100%);
  border: 1px solid #4A3590;
}
.hero-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.hero-badge {
  display: flex; align-items: center; gap: 8px;
  font-size: 15px; font-weight: 700;
}
.model-entry {
  display: inline-flex; align-items: center; gap: 7px;
  padding: 7px 12px; border-radius: 8px;
  background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.28);
  color: #fff; font-size: 11.5px; font-weight: 600; cursor: pointer;
  transition: background .15s;
}
.model-entry:hover { background: rgba(255,255,255,.24); }
.model-entry .gear { font-size: 14px; }
.model-cur {
  font-size: 10px; font-weight: 500; color: #E4DFFF;
  background: rgba(0,0,0,.18); padding: 2px 7px; border-radius: 10px;
}
.hero-badge i {
  font-style: normal; font-size: 10px; font-weight: 500;
  color: #C9BCFF; background: rgba(255, 255, 255, .12);
  padding: 2px 8px; border-radius: 10px;
}
.spark { color: #B9A6FF; }
.hero-desc {
  margin-top: 10px; max-width: 760px;
  font-size: 12px; line-height: 1.8; color: #CFC6F0;
}
.hero-nums { display: flex; gap: 44px; margin-top: 18px; }
.hn { display: flex; flex-direction: column; gap: 3px; }
.hn b { font-size: 20px; font-weight: 700; color: #fff; }
.hn span { font-size: 11px; color: #B9AEE0; }

.caps { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.cap {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 16px;
}
.cap-title { font-size: 13px; font-weight: 600; }
.cap-desc { margin-top: 7px; font-size: 11.5px; color: var(--tx-3); line-height: 1.7; }
.cap-items { margin-top: 12px; display: flex; flex-direction: column; gap: 6px; }
.cap-item {
  font-size: 11px; color: var(--tx-2); line-height: 1.6;
  padding-left: 10px; position: relative;
}
.cap-item::before {
  content: ''; position: absolute; left: 0; top: 7px;
  width: 3px; height: 3px; border-radius: 50%; background: var(--purple);
}

.caliber { display: flex; flex-direction: column; gap: 10px; font-size: 11.5px; color: var(--tx-2); line-height: 1.8; }
.caliber b { color: var(--tx-1); }
.caliber u { text-decoration: none; border-bottom: 1px dashed var(--yellow); color: var(--yellow); }

/* BARS 评分卡矩阵 */
.lv-legend { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.lg { font-size: 10.5px; font-weight: 600; padding: 2px 9px; border-radius: 10px; }
.lg-L3 { color: var(--green); background: var(--green-soft); }
.lg-L2 { color: #7FA6FF; background: var(--brand-soft); }
.lg-L1 { color: var(--yellow); background: var(--yellow-soft); }
.lg-L0 { color: var(--red); background: var(--red-soft); }
.lg-NA { color: var(--tx-3); background: var(--bg-inset); }
.mtx { border: 1px solid var(--line-soft); border-radius: 10px; overflow: hidden; }
.mtx-row {
  display: grid; grid-template-columns: 170px repeat(4, 1fr); gap: 8px;
  padding: 9px 11px; border-top: 1px solid var(--line-soft); align-items: start;
}
.mtx-row.head {
  border-top: none; background: var(--bg-inset);
  font-size: 10.5px; font-weight: 600; color: var(--tx-3);
}
.mtx-name { font-size: 12px; font-weight: 600; color: var(--tx-1); display: flex; flex-direction: column; gap: 3px; }
.mtx-name i { font-style: normal; font-size: 10px; font-weight: 400; color: var(--tx-3); line-height: 1.45; }
.mtx-cell {
  font-size: 10.5px; line-height: 1.65; color: var(--tx-2);
  padding-left: 8px; border-left: 2px solid var(--line);
}
.cell-L3 { border-left-color: rgba(46, 213, 115, .55); }
.cell-L2 { border-left-color: rgba(74, 124, 255, .55); }
.cell-L1 { border-left-color: rgba(245, 165, 36, .55); }
.cell-L0 { border-left-color: rgba(239, 75, 75, .55); }

/* 判档实况 */
.dist { margin-top: 14px; display: flex; flex-direction: column; gap: 8px; }
.dt-row { display: grid; grid-template-columns: 90px 1fr 130px; align-items: center; gap: 10px; }
.dt-name { font-size: 11.5px; color: var(--tx-2); }
.dt-bar { display: flex; height: 8px; border-radius: 4px; overflow: hidden; background: var(--bg-inset); }
.dt-bar i { display: block; height: 100%; }
.seg-L3 { background: var(--green); }
.seg-L2 { background: var(--brand); }
.seg-L1 { background: var(--yellow); }
.seg-L0 { background: var(--red); }
.seg-NA { background: var(--line); }
.dt-count { font-size: 10.5px; color: var(--tx-3); text-align: right; }
.eng-row {
  margin-top: 12px; display: flex; justify-content: space-between; gap: 12px;
  flex-wrap: wrap; font-size: 10.5px; color: var(--tx-2);
}

.close-loop { display: flex; flex-direction: column; gap: 14px; }
.cl-item { display: grid; grid-template-columns: 120px 50px 70px 1fr 60px; align-items: center; gap: 10px; }
.cl-item b { font-size: 15px; font-weight: 700; }
.cl-bar { height: 7px; background: var(--bg-inset); border-radius: 4px; overflow: hidden; }
.cl-bar i { display: block; height: 100%; border-radius: 4px; }
.b-s { background: var(--green); }
.b-a { background: var(--brand); }
.b-purple { background: var(--purple); }
.cl-rate { font-size: 12px; color: var(--tx-2); text-align: right; }

.dims { display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; }
.dm-head { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; color: var(--tx-2); }
.dm-head b { color: var(--tx-1); }
.dm-bar { height: 6px; background: var(--bg-inset); border-radius: 3px; overflow: hidden; margin: 7px 0 5px; }
.dm-bar i { display: block; height: 100%; background: var(--brand); border-radius: 3px; }
.dm-note { font-size: 10px; }

.calib { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.cb {
  display: flex; flex-direction: column; gap: 4px;
  padding: 12px 14px; background: var(--bg-inset);
  border: 1px solid var(--line-soft); border-radius: var(--radius-sm);
}
.cb b { font-size: 18px; font-weight: 700; }
.cb span { font-size: 10.5px; color: var(--tx-3); }
</style>
