<template>
  <div class="page fade-up" v-loading="loading">
    <!-- V2.11.6 上手引导：新用户/未完成流程时显示 -->
    <OnboardingGuide />

    <!-- 问候 hero -->
    <section class="hero">
      <div class="hero-left">
        <h2>{{ greeting }}，{{ d.greeting.name }}</h2>
        <p>{{ d.greeting.date }} {{ d.greeting.weekday }} · 招聘驾驶舱</p>
      </div>
      <div class="hero-stats">
        <div class="hs" v-for="s in heroStats" :key="s.label">
          <b>{{ s.value }}</b><span>{{ s.label }}</span>
        </div>
      </div>
    </section>

    <!-- V2.9 一键生成月度招聘报告 -->
    <section class="rep-entry">
      <div class="re-left">
        <b>月度招聘报告</b>
        <span>把本月简历、判档、岗位、渠道、面试数据交给模型，一键写成可直接汇报的月度分析</span>
      </div>
      <router-link class="btn btn-primary btn-sm" to="/report/monthly">一键整理报告</router-link>
    </section>

    <!-- KPI -->
    <section class="kpis">
      <div class="kpi" v-for="k in d.kpis" :key="k.key">
        <div class="kpi-label"><i class="kdot"></i>{{ k.label }}</div>
        <div class="kpi-value">{{ k.value }}</div>
        <div class="kpi-note">{{ k.note }}</div>
      </div>
    </section>

    <!-- 指标条 -->
    <div class="strip">
      <span>候选人总量 <b>{{ m.total_candidates }}</b> 人</span>
      <span>累计简历 <b>{{ m.total_resumes }}</b> 份</span>
      <span>AI 初筛 <b>{{ m.ai_screened }}</b> 份</span>
      <span>未评估 <b>{{ m.unrated }}</b> 份</span>
      <span>待人工拍板 <b>{{ m.pending_manual }}</b> 人</span>
      <span>人才库沉淀 <b>{{ m.talent_pool }}</b> 人</span>
      <span>免人工率 <b>{{ m.auto_rate }}</b></span>
    </div>

    <!-- 招聘漏斗 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>招聘漏斗
        <span class="dim">环节间转化率 · 累计到达</span>
      </div>
      <div class="funnel">
        <template v-for="(f, i) in d.funnel" :key="f.stage">
          <div v-if="i > 0" class="arrow">
            <span>{{ f.convert || '—' }}</span>
            <svg viewBox="0 0 24 10" preserveAspectRatio="none">
              <path d="M0 5h20M16 1l5 4-5 4" fill="none" stroke="currentColor" stroke-width="1.2" />
            </svg>
          </div>
          <div class="fstage" :style="stageStyle(i)">
            <div class="fs-name">{{ f.stage }}</div>
            <div class="fs-num">{{ f.count }}</div>
          </div>
        </template>
      </div>
    </section>

    <!-- 图表两栏 -->
    <div class="two-col">
      <section class="card">
        <div class="card-title"><span class="dot"></span>AI 初筛分布</div>
        <div ref="gradeEl" class="chart"></div>
      </section>
      <section class="card">
        <div class="card-title"><span class="dot"></span>渠道来源分布</div>
        <div ref="channelEl" class="chart"></div>
      </section>
    </div>

    <!-- 岗位漏斗 -->
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>岗位招聘漏斗
        <span class="dim">每岗位 · 简历 → 评估 → 面试 → Offer → 入职</span>
      </div>
      <div class="ptable">
        <div class="pt-head">
          <span>岗位</span><span>简历</span><span>评估</span><span>面试</span>
          <span>Offer</span><span>入职</span><span>需求</span><span>缺口</span>
        </div>
        <div v-if="!d.position_funnel.length" class="pt-empty">暂无职位，去「职位管理」新建</div>
        <div class="pt-row" v-for="p in d.position_funnel" :key="p.id">
          <span class="pt-title">{{ p.title }}</span>
          <span>{{ p.resume }}</span><span>{{ p.assess }}</span><span>{{ p.interview }}</span>
          <span>{{ p.offer }}</span><span>{{ p.hire }}</span><span>{{ p.demand }}</span>
          <span :class="p.gap > 0 ? 'gap-on' : 'dim'">{{ p.gap }}</span>
        </div>
      </div>
    </section>

    <!-- 底部 -->
    <section class="card foot-card">
      <div class="foot-line">
        <span class="dim">人工改判率</span>
        <b class="ok">{{ m.correction }}%</b>
        <span class="dim">{{ m.correction }} 次纠偏</span>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import axios from 'axios'
import * as echarts from 'echarts'
import OnboardingGuide from '../components/OnboardingGuide.vue'

const loading = ref(true)
const d = ref({
  greeting: { name: '招聘负责人', date: '', weekday: '' },
  top_stats: {}, kpis: [], metrics: {},
  funnel: [], grade_dist: { S: 0, A: 0, B: 0, C: 0 }, unrated: 0,
  channel_dist: [], position_funnel: [],
})
const gradeEl = ref(null)
const channelEl = ref(null)
let gradeChart = null
let channelChart = null

const m = computed(() => d.value.metrics || {})
const ts = computed(() => d.value.top_stats || {})

const greeting = computed(() => {
  const h = new Date().getHours()
  if (h < 6) return '夜深了'
  if (h < 12) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})

const heroStats = computed(() => [
  { label: '在招职位', value: ts.value.open_positions ?? 0 },
  { label: '还差人手', value: ts.value.vacancy ?? 0 },
  { label: '在流程', value: ts.value.in_progress ?? 0 },
  { label: '本周新增', value: ts.value.week_new ?? 0 },
  { label: '待你判断', value: ts.value.pending_judge ?? 0 },
])

const STAGE_COLORS = [
  ['#1E3A8A', '#2563EB'], ['#164E63', '#0891B2'], ['#14532D', '#16A34A'],
  ['#3B0764', '#7C3AED'], ['#713F12', '#D97706'], ['#831843', '#DB2777'],
]
function stageStyle(i) {
  const c = STAGE_COLORS[i % STAGE_COLORS.length]
  return { background: `linear-gradient(140deg, ${c[0]}55, ${c[1]}33)`, borderColor: `${c[1]}55` }
}

function renderGrade() {
  if (!gradeEl.value) return
  gradeChart = gradeChart || echarts.init(gradeEl.value)
  const g = d.value.grade_dist || {}
  const unrated = d.value.unrated || 0
  const data = [
    { value: g.S || 0, name: 'S 级', itemStyle: { color: '#2ED573' } },
    { value: g.A || 0, name: 'A 级', itemStyle: { color: '#4A7CFF' } },
    { value: g.B || 0, name: 'B 级', itemStyle: { color: '#F5A524' } },
    { value: g.C || 0, name: 'C 级', itemStyle: { color: '#EF4B4B' } },
    { value: unrated, name: '未评估', itemStyle: { color: '#39404E' } },
  ]
  const total = data.reduce((s, x) => s + x.value, 0)
  gradeChart.setOption({
    tooltip: { trigger: 'item', backgroundColor: '#171B25', borderColor: '#20242E',
      textStyle: { color: '#E6E9F0', fontSize: 11 } },
    legend: {
      right: 4, top: 'center', orient: 'vertical', itemWidth: 8, itemHeight: 8,
      textStyle: { color: '#98A1B2', fontSize: 11 },
    },
    series: [{
      type: 'pie', radius: ['56%', '76%'], center: ['34%', '50%'],
      itemStyle: { borderColor: '#12151D', borderWidth: 2 },
      label: {
        show: true, position: 'center',
        formatter: () => `{n|${total}}\n{l|已评估 ${total - unrated}}`,
        rich: {
          n: { color: '#E6E9F0', fontSize: 22, fontWeight: 700, lineHeight: 28 },
          l: { color: '#616A7A', fontSize: 10 },
        },
      },
      emphasis: { scale: true, scaleSize: 4 },
      data,
    }],
  })
}

function renderChannel() {
  if (!channelEl.value) return
  channelChart = channelChart || echarts.init(channelEl.value)
  const rows = (d.value.channel_dist || []).slice().reverse()
  channelChart.setOption({
    grid: { left: 66, right: 28, top: 8, bottom: 8 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' },
      backgroundColor: '#171B25', borderColor: '#20242E',
      textStyle: { color: '#E6E9F0', fontSize: 11 } },
    xAxis: {
      type: 'value', axisLabel: { color: '#616A7A', fontSize: 10 },
      splitLine: { lineStyle: { color: '#1B1F28' } }, axisLine: { show: false },
    },
    yAxis: {
      type: 'category', data: rows.map((r) => r.name),
      axisLabel: { color: '#98A1B2', fontSize: 11 },
      axisLine: { show: false }, axisTick: { show: false },
    },
    series: [{
      type: 'bar', data: rows.map((r) => r.count), barWidth: 11,
      itemStyle: { color: '#4A7CFF', borderRadius: [0, 3, 3, 0] },
      label: { show: true, position: 'right', color: '#98A1B2', fontSize: 10 },
    }],
  })
}

function onResize() {
  gradeChart && gradeChart.resize()
  channelChart && channelChart.resize()
}

onMounted(async () => {
  try {
    const res = await axios.get('/api/v1/dashboard/overview')
    d.value = res.data.data
    await nextTick()
    renderGrade()
    renderChannel()
  } catch (e) {
    // 接口异常时保持空态
  } finally {
    loading.value = false
  }
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  gradeChart && gradeChart.dispose()
  channelChart && channelChart.dispose()
})
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 14px; }

/* hero */
.hero {
  display: flex; align-items: center; justify-content: space-between;
  padding: 22px 24px;
  border-radius: var(--radius);
  background: radial-gradient(120% 160% at 0% 0%, #1B2550 0%, #12151D 55%, #12151D 100%);
  border: 1px solid #232A45;
}
.hero-left h2 { font-size: 20px; font-weight: 700; letter-spacing: .3px; }
.hero-left p { margin-top: 6px; font-size: 12px; color: var(--tx-2); }
.hero-stats { display: flex; gap: 30px; }

/* V2.9 月度报告入口 */
.rep-entry {
  display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: 12px 16px; border-radius: var(--radius-sm);
  background: linear-gradient(90deg, rgba(124, 92, 255, .12), rgba(74, 124, 255, .06));
  border: 1px solid rgba(124, 92, 255, .28);
}
.re-left { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.re-left b { font-size: 13px; color: #C9BFFF; }
.re-left span { font-size: 12px; color: var(--tx-2); }
.rep-entry .btn { text-decoration: none; }
.hs { display: flex; flex-direction: column; align-items: center; gap: 4px; }
.hs b { font-size: 20px; font-weight: 700; color: #fff; }
.hs span { font-size: 11px; color: var(--tx-2); }

/* KPI */
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
.kpi {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 16px 18px;
}
.kpi-label { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--tx-2); }
.kdot { width: 5px; height: 5px; border-radius: 50%; background: var(--brand); }
.kpi-value { margin: 10px 0 6px; font-size: 26px; font-weight: 700; letter-spacing: .5px; }
.kpi-note { font-size: 11px; color: var(--tx-3); }

/* strip */
.strip {
  display: flex; flex-wrap: wrap; gap: 8px 22px;
  padding: 10px 16px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  border-radius: var(--radius-sm);
  font-size: 11.5px; color: var(--tx-3);
}
.strip b { color: var(--tx-1); font-weight: 600; }

/* funnel */
.card-title .dim { margin-left: 8px; font-weight: 400; font-size: 11px; }
.funnel { display: flex; align-items: stretch; gap: 0; }
.fstage {
  flex: 1; min-width: 0;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
}
.fs-name { font-size: 11.5px; color: var(--tx-2); }
.fs-num { margin-top: 6px; font-size: 21px; font-weight: 700; }
.arrow {
  flex: 0 0 54px;
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 3px; color: var(--brand);
}
.arrow span { font-size: 10px; color: var(--tx-3); }
.arrow svg { width: 26px; height: 10px; }

/* charts */
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.chart { height: 210px; width: 100%; }

/* position table */
.ptable { width: 100%; }
.pt-head, .pt-row {
  display: grid;
  grid-template-columns: 2.2fr repeat(7, .8fr);
  align-items: center; gap: 4px;
  padding: 9px 6px;
}
.pt-head {
  font-size: 11px; color: var(--tx-3);
  border-bottom: 1px solid var(--line);
}
.pt-row { font-size: 12.5px; border-bottom: 1px solid var(--line-soft); }
.pt-row:last-child { border-bottom: none; }
.pt-row:hover { background: var(--bg-card-2); }
.pt-title { font-weight: 600; }
.pt-empty { padding: 22px; text-align: center; color: var(--tx-3); font-size: 12px; }
.gap-on { color: var(--yellow); font-weight: 600; }

/* foot */
.foot-card { padding: 12px 18px; }
.foot-line { display: flex; align-items: center; gap: 10px; font-size: 12px; }
.ok { color: var(--green); font-size: 15px; }
</style>
