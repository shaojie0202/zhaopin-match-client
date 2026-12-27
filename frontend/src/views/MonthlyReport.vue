<template>
  <div class="page fade-up">
    <!-- 工具条 -->
    <section class="rp-bar">
      <div class="rp-pick">
        <span class="rp-lb">报告月份</span>
        <select class="rp-sel" v-model="month" @change="onMonthChange">
          <option v-for="m in months" :key="m.value" :value="m.value">
            {{ m.label }}（{{ m.resumes }} 份简历）
          </option>
        </select>
        <span class="dim" v-if="payload">上次生成 {{ payload.ai.generated_at }}</span>
      </div>
      <div class="rp-acts">
        <button class="btn btn-primary" :disabled="busy" @click="generate">
          {{ busy ? '生成中…' : (hasReport ? '重新生成' : '一键生成报告') }}
        </button>
        <button class="btn" :disabled="!hasReport" @click="copyAll">复制全文</button>
        <button class="btn" :disabled="!hasReport" @click="printRp">打印 / 存 PDF</button>
      </div>
    </section>

    <!-- 生成中（后台任务，切页不断） -->
    <section v-if="busy" class="card gen">
      <div class="gen-ring"><i></i></div>
      <div class="gen-tx">
        <b>{{ phase || '正在生成…' }}<span class="gen-pct" v-if="pct">{{ pct }}%</span></b>
        <span class="dim">
          后台生成，切到别的页面不会中断，回到本页自动接上；已用时 {{ elapsed }} 秒
        </span>
        <div class="gen-bar"><i :style="{ width: pct + '%' }"></i></div>
      </div>
      <button class="btn btn-sm" @click="cancel">取消</button>
    </section>

    <!-- 生成失败 / 已取消 -->
    <section v-else-if="taskError" class="card gen fail">
      <div class="gen-tx">
        <b>本次生成未成功</b>
        <span class="err">{{ taskError }}</span>
        <span class="dim">可先看下方规则版数据底稿，或到「模型设置」检查模型是否可用后重试。</span>
      </div>
      <button class="btn btn-sm" @click="generate">重试</button>
    </section>

    <!-- 生成完成提示（含离开期间跑完的） -->
    <section v-else-if="note" class="card gen done">
      <div class="gen-tx">
        <b>报告已生成</b>
        <span class="dim">{{ note }}</span>
      </div>
      <button class="btn btn-sm" @click="note = ''">知道了</button>
    </section>

    <!-- 空状态 -->
    <section v-else-if="!hasReport" class="card empty">
      <b>{{ periodLabel }}还没有生成过报告</b>
      <p>点右上角「一键生成报告」，系统会先统计本月简历、判档、岗位、渠道、面试数据，
        再交给模型写成一份可直接汇报的月度分析（含问题判断与下月动作）。</p>
      <p class="dim">报告生成后会保存在本机，下次打开直接阅读，不必重复生成。</p>
    </section>

    <!-- 报告正文 -->
    <article v-if="hasReport" class="report" ref="reportEl">
      <header class="rp-head">
        <div class="rp-title-row">
          <h2>{{ base.period.label }} 招聘月度报告</h2>
          <span class="rp-badge" v-if="payload.ai.engine">
            {{ payload.ai.engine.model }}
          </span>
        </div>
        <p class="rp-meta">
          生成时间 {{ payload.ai.generated_at }} · 正文 {{ payload.ai.word_count }} 字 ·
          数据截至 {{ base.period.label }}末
        </p>
        <p class="rp-verdict" :class="'v-' + base.verdict.tone">{{ base.verdict.text }}</p>
      </header>

      <section class="rp-sec" v-for="(s, i) in payload.ai.sections" :key="i">
        <h3><span class="no">{{ i + 1 }}</span>{{ s.title }}</h3>
        <p class="rp-body">{{ s.body }}</p>
      </section>

      <!-- 数据底稿 -->
      <section class="rp-appendix">
        <h3 class="ap-title">附：本月数据底稿<span class="dim">（正文数字均取自此处）</span></h3>

        <div class="ap-kpis">
          <div class="ap-k" v-for="k in kpiCards" :key="k.label">
            <b>{{ k.value }}</b><span>{{ k.label }}</span>
          </div>
        </div>

        <div class="ap-block">
          <h4>招聘漏斗</h4>
          <div class="ap-funnel">
            <div class="af-row" v-for="f in base.funnel" :key="f.stage">
              <span class="af-name">{{ f.stage }}</span>
              <span class="af-bar"><i :style="{ width: barW(f.count) }"></i></span>
              <span class="af-num">{{ f.count }}<em v-if="f.convert !== null">{{ f.convert }}%</em></span>
            </div>
          </div>
        </div>

        <div class="ap-block" v-if="base.positions.length">
          <h4>分岗位</h4>
          <table class="ap-table">
            <thead>
              <tr><th>岗位</th><th>需求</th><th>简历</th><th>A 以上</th><th>缺口</th><th>平均分</th><th>面试</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in base.positions" :key="p.id">
                <td>{{ p.title }}</td>
                <td>{{ p.headcount }}</td>
                <td>{{ p.resumes }}</td>
                <td>{{ p.a_plus }}</td>
                <td :class="{ bad: p.gap > 0 }">{{ p.gap }}</td>
                <td>{{ p.avg_score ?? '—' }}</td>
                <td>{{ p.interviews }}</td>
                <td>{{ p.status }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="ap-block" v-if="base.channels.length">
          <h4>渠道来源</h4>
          <table class="ap-table">
            <thead><tr>
              <th>渠道</th><th>简历</th><th>占比</th><th>重复</th><th>A 以上</th>
              <th>平均分</th><th>入库</th>
            </tr></thead>
            <tbody>
              <tr v-for="c in base.channels" :key="c.channel">
                <td>{{ c.channel }}</td>
                <td>{{ c.count }}</td>
                <td>{{ c.share }}%</td>
                <td>{{ c.duplicates ?? 0 }}</td>
                <td>{{ c.a_plus }}</td>
                <td>{{ c.avg_score ?? '—' }}</td>
                <td>{{ c.to_lib ?? 0 }}<span class="dim" v-if="c.lib_rate != null"> · {{ c.lib_rate }}%</span></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="ap-block">
          <h4>面试与环比</h4>
          <p class="ap-line">
            本月面试 <b>{{ base.interviews.total }}</b> 场<template v-if="base.interviews.total">，
            {{ base.interviews.by_status.map(s => s.name + ' ' + s.count).join('、') }}
            <template v-if="base.interviews.pass_rate !== null">，通过率 {{ base.interviews.pass_rate }}%</template>
            </template>
          </p>
          <p class="ap-line dim" v-if="!base.mom.has_data">上月无数据，不做环比</p>
          <p class="ap-line dim" v-else>
            对比 {{ base.mom.month }}：新增简历 {{ base.mom.resumes_new.prev }} → {{ base.mom.resumes_new.cur }}，
            S/A 级 {{ base.mom.s_plus_a.prev }} → {{ base.mom.s_plus_a.cur }}，
            面试 {{ base.mom.interviews.prev }} → {{ base.mom.interviews.cur }}
          </p>
        </div>

        <div class="ap-block" v-if="base.findings.length">
          <h4>规则体检（模型撰写前的机器判定）</h4>
          <div class="ap-find" v-for="(f, i) in base.findings" :key="i" :class="'f-' + f.level">
            <span class="ap-tag">{{ LBL[f.level] }}</span>
            <span class="ap-ft">{{ f.title }}</span>
          </div>
        </div>
      </section>

      <footer class="rp-foot">{{ base.data_note }}</footer>
    </article>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { reportApi, taskApi } from '../api'

const LBL = { risk: '需处理', warn: '关注', info: '提示', good: '正常' }

const months = ref([])
const month = ref('')
const payload = ref(null)
const base = ref(null)

const busy = ref(false)
const pct = ref(0)
const phase = ref('')
const elapsed = ref(0)
const taskError = ref('')
const note = ref('')
const reportEl = ref(null)

let timer = null        // 用时秒表
let poller = null       // 轮询定时器
let startedAt = 0       // 任务起始（epoch 秒），来自 status.started_at
let taskId = ''
let taskMonth = ''

const hasReport = computed(() => !!(payload.value && payload.value.ai && payload.value.ai.ok))
const periodLabel = computed(() => base.value?.period?.label || '')

const kpiCards = computed(() => {
  const k = base.value?.kpi
  if (!k) return []
  return [
    { label: '新增简历', value: k.resumes_new },
    { label: '有效简历', value: k.resumes_valid },
    { label: `重复 ${k.dup_rate}%`, value: k.duplicates },
    { label: 'S/A 级', value: k.s_plus_a },
    { label: '进入候选人库', value: k.to_candidate_lib },
    { label: '需求 / 面试', value: `${k.headcount_total} / ${k.interviews}` },
  ]
})

function barW(n) {
  const max = Math.max(...(base.value?.funnel || []).map(f => f.count), 1)
  return Math.max(4, Math.round(n * 100 / max)) + '%'
}

async function loadMonths() {
  const r = await reportApi.months()
  months.value = r.data || []
  if (!month.value) month.value = months.value[0]?.value || ''
}

async function loadFor(value) {
  if (!value) return
  const [b, s] = await Promise.all([reportApi.monthly(value), reportApi.saved(value)])
  base.value = b.data
  payload.value = s.data || null
}

async function onMonthChange() {
  payload.value = null
  base.value = null
  await loadFor(month.value)
  // 切换月份时，正在跑的是另一个月的任务（若有），不必接管，也不清状态
}

// ---- 后台任务：建任务 → 轮询进度 → 完成后回读落盘结果 ----
function tickStart(fromSec) {
  startedAt = fromSec || Date.now() / 1000
  const refresh = () => {
    elapsed.value = Math.max(0, Math.round(Date.now() / 1000 - startedAt))
  }
  if (timer) clearInterval(timer)
  refresh()
  timer = setInterval(refresh, 1000)
}
function tickStop() {
  if (timer) clearInterval(timer)
  timer = null
}
function pollStop() {
  if (poller) clearTimeout(poller)
  poller = null
}

async function poll(id) {
  let t = {}
  try {
    t = (await reportApi.generateStatus(id)).data || {}
  } catch (e) {
    pollStop()
    tickStop()
    busy.value = false
    taskError.value = '读取进度失败：' + (e?.response?.data?.message || e?.message || '服务不可达')
    return
  }
  pct.value = Number(t.progress || 0)
  if (t.message) phase.value = t.message

  if (t.status === 'running' || t.status === 'pending') {
    if (!timer && t.started_at) tickStart(t.started_at)
    poller = setTimeout(() => poll(id), 1200)
    return
  }

  pollStop()
  tickStop()
  busy.value = false

  if (t.status === 'completed') {
    const d = t.result || {}
    if ((d.month || taskMonth) === month.value) {
      await loadFor(month.value)
      note.value = `「${d.month || taskMonth}」${d.section_count || 0} 节 · ${d.word_count || 0} 字`
        + `，已保存在本机，可直接复制或打印`
        + (d.save_error ? `｜${d.save_error}` : '')
    } else {
      note.value = `「${d.month || taskMonth}」报告已生成，切回该月份即可查看`
    }
    ElMessage.success('报告已生成')
  } else {
    taskError.value = t.error || '生成失败'
    ElMessage.error(taskError.value)
  }
}

async function generate() {
  if (busy.value) return
  taskError.value = ''
  note.value = ''
  busy.value = true
  pct.value = 3
  phase.value = '正在创建生成任务'
  startedAt = 0
  tickStart(Date.now() / 1000)
  try {
    const r = await reportApi.generate(month.value)
    const d = r.data || {}
    taskId = d.task_id
    taskMonth = d.month || month.value
    if (d.reused) phase.value = '接上该月份正在进行的任务'
    poll(taskId)
  } catch (e) {
    tickStop()
    busy.value = false
    taskError.value = '创建任务失败：' + (e?.response?.data?.message || e?.message || '未知错误')
    ElMessage.error(taskError.value)
  }
}

async function cancel() {
  if (!taskId) return
  try {
    await reportApi.cancelGenerate(taskId)
    ElMessage.info('已请求取消，当前这次模型调用结束后会丢弃结果、不保存')
  } catch (e) {
    ElMessage.error('取消失败：' + (e?.response?.data?.message || e?.message || '未知错误'))
  }
}

// 回到页面时接上仍在跑的任务（切页不中断，进度与用时接着算）
async function attachRunning() {
  try {
    const res = await taskApi.running('monthly_report')
    const list = (res.data || []).filter(t => (t.params || {}).month === month.value)
    if (!list.length) return
    const live = list.filter(t => t.status === 'running' || t.status === 'pending')
    // 任务列表按创建时间升序，取最后一条即最新
    const hit = live.length ? live[live.length - 1] : list[list.length - 1]

    if (hit.status === 'running' || hit.status === 'pending') {
      taskId = hit.task_id
      taskMonth = (hit.params || {}).month || month.value
      busy.value = true
      pct.value = Number(hit.progress || 0)
      phase.value = hit.message || ''
      startedAt = 0
      poll(taskId)
      return
    }
    if (hit.status === 'completed' && (hit.result || {}).month === month.value) {
      const d = hit.result || {}
      await loadFor(month.value)
      note.value = `离开期间已完成生成：「${d.month}」${d.section_count || 0} 节 · ${d.word_count || 0} 字`
    } else if (hit.status === 'failed' && hit.error && hit.error !== 'interrupted') {
      taskError.value = hit.error
    }
  } catch { /* 没有运行中的任务属正常 */ }
}

function textAll() {
  if (!hasReport.value) return ''
  const p = payload.value
  const L = [`【${base.value.period.label} 招聘月度报告】`,
    `生成时间 ${p.ai.generated_at} · 模型 ${p.ai.engine?.model || '—'}`,
    `结论：${base.value.verdict.text}`, '']
  for (const s of p.ai.sections) {
    L.push(`## ${s.title}`, s.body, '')
  }
  const k = base.value.kpi
  L.push('## 附：本月数据底稿')
  L.push(`新增简历 ${k.resumes_new}｜有效 ${k.resumes_valid}｜重复 ${k.duplicates}（${k.dup_rate}%）｜`
    + `S/A ${k.s_plus_a}｜候选人库 ${k.to_candidate_lib}｜需求 ${k.headcount_total}｜面试 ${k.interviews}`)
  for (const x of base.value.positions) {
    L.push(`· ${x.title}：需求 ${x.headcount}｜简历 ${x.resumes}｜A 以上 ${x.a_plus}｜缺口 ${x.gap}｜${x.status}`)
  }
  L.push('', base.value.data_note)
  return L.join('\n')
}

async function copyAll() {
  const t = textAll()
  try {
    await navigator.clipboard.writeText(t)
    ElMessage.success('已复制报告全文')
  } catch {
    const ta = document.createElement('textarea')
    ta.value = t
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
    ElMessage.success('已复制报告全文')
  }
}

function printRp() {
  window.print()
}

onMounted(async () => {
  await loadMonths()
  await loadFor(month.value)
  await attachRunning()
})
onUnmounted(() => {
  tickStop()
  pollStop()
})
</script>

<style scoped>
.rp-bar {
  display: flex; align-items: center; justify-content: space-between;
  gap: 12px; margin-bottom: 14px; flex-wrap: wrap;
}
.rp-pick { display: flex; align-items: center; gap: 10px; }
.rp-lb { font-size: 12.5px; color: var(--tx-2); }
.rp-sel {
  height: 30px; padding: 0 10px; border-radius: 8px;
  background: var(--bg-card-2); color: var(--tx-1);
  border: 1px solid var(--line); font-size: 13px; outline: none;
}
.rp-acts { display: flex; gap: 8px; }

.gen { display: flex; align-items: center; gap: 16px; padding: 22px 20px; }
.gen.fail { justify-content: space-between; border-color: rgba(239, 75, 75, .35); }
.gen.done { justify-content: space-between; border-color: rgba(46, 213, 115, .35); }
.gen-tx { display: flex; flex-direction: column; gap: 4px; font-size: 13px; flex: 1; min-width: 0; }
.gen-tx .err { color: var(--red); font-size: 12.5px; }
.gen-tx b { display: flex; align-items: baseline; gap: 8px; }
.gen-pct { font-size: 11.5px; color: var(--brand); font-weight: 400; }
.gen-bar {
  height: 5px; border-radius: 4px; margin-top: 6px;
  background: var(--bg-inset); overflow: hidden; max-width: 460px;
}
.gen-bar i {
  display: block; height: 100%; transition: width .4s ease;
  background: linear-gradient(90deg, var(--brand), var(--purple));
}
.gen-ring {
  width: 30px; height: 30px; border-radius: 50%;
  border: 2px solid var(--line); border-top-color: var(--brand);
  animation: spin 0.9s linear infinite; flex: none;
}
@keyframes spin { to { transform: rotate(360deg); } }

.empty b { display: block; font-size: 14px; margin-bottom: 8px; }
.empty p { font-size: 13px; color: var(--tx-2); line-height: 1.75; margin: 4px 0; }

/* 报告正文 */
.report {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 24px 26px 18px;
}
.rp-head { border-bottom: 1px solid var(--line-soft); padding-bottom: 14px; margin-bottom: 6px; }
.rp-title-row { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.rp-title-row h2 { font-size: 19px; letter-spacing: .3px; }
.rp-badge {
  font-size: 11px; padding: 2px 8px; border-radius: 20px;
  color: var(--purple); background: var(--purple-soft); border: 1px solid rgba(124, 92, 255, .3);
}
.rp-meta { font-size: 12px; color: var(--tx-3); margin-top: 6px; }
.rp-verdict {
  margin-top: 10px; font-size: 13px; padding: 8px 12px; border-radius: 8px;
  border-left: 3px solid var(--brand); background: var(--brand-soft); color: #B8C8FF;
}
.rp-verdict.v-risk { border-color: var(--red); background: var(--red-soft); color: #FFB4B4; }
.rp-verdict.v-warn { border-color: var(--yellow); background: var(--yellow-soft); color: #FFD79A; }
.rp-verdict.v-good { border-color: var(--green); background: var(--green-soft); color: #A6F0C6; }

.rp-sec { padding: 16px 0; border-bottom: 1px dashed var(--line-soft); }
.rp-sec h3 { font-size: 14.5px; display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.rp-sec h3 .no {
  width: 18px; height: 18px; border-radius: 5px; flex: none;
  background: var(--brand-soft); color: #7FA6FF; font-size: 11px;
  display: inline-flex; align-items: center; justify-content: center;
}
.rp-body {
  font-size: 13.5px; line-height: 1.95; color: var(--tx-1);
  white-space: pre-wrap; word-break: break-word;
}

/* 附录 */
.rp-appendix { padding-top: 18px; }
.ap-title { font-size: 13px; color: var(--tx-2); margin-bottom: 12px; display: flex; gap: 8px; align-items: baseline; }
.ap-title .dim { font-size: 11.5px; }
.ap-kpis {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));
  gap: 8px; margin-bottom: 16px;
}
.ap-k {
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  border-radius: 9px; padding: 9px 10px;
}
.ap-k b { display: block; font-size: 17px; color: var(--tx-1); }
.ap-k span { font-size: 11px; color: var(--tx-3); }

.ap-block { margin-bottom: 16px; }
.ap-block h4 { font-size: 12.5px; color: var(--tx-2); margin-bottom: 8px; }

.ap-funnel { display: flex; flex-direction: column; gap: 6px; }
.af-row { display: grid; grid-template-columns: 88px 1fr 92px; align-items: center; gap: 10px; }
.af-name { font-size: 12px; color: var(--tx-2); }
.af-bar { height: 7px; background: var(--bg-inset); border-radius: 4px; overflow: hidden; display: block; }
.af-bar i { display: block; height: 100%; background: linear-gradient(90deg, var(--brand), var(--purple)); }
.af-num { font-size: 12px; color: var(--tx-1); text-align: right; }
.af-num em { font-style: normal; color: var(--tx-3); margin-left: 6px; font-size: 11px; }

.ap-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.ap-table th {
  text-align: left; color: var(--tx-3); font-weight: 500;
  padding: 6px 8px; border-bottom: 1px solid var(--line-soft);
}
.ap-table td { padding: 6px 8px; border-bottom: 1px solid var(--line-soft); color: var(--tx-1); }
.ap-table td.bad { color: var(--red); }

.ap-line { font-size: 12.5px; color: var(--tx-1); line-height: 1.9; }
.ap-find { display: flex; gap: 8px; align-items: baseline; font-size: 12px; padding: 4px 0; }
.ap-tag {
  font-size: 10.5px; padding: 1px 6px; border-radius: 5px; flex: none;
  border: 1px solid var(--line); color: var(--tx-2);
}
.f-risk .ap-tag { color: var(--red); border-color: rgba(239, 75, 75, .4); background: var(--red-soft); }
.f-warn .ap-tag { color: var(--yellow); border-color: rgba(245, 165, 36, .4); background: var(--yellow-soft); }
.f-info .ap-tag { color: var(--tx-2); }
.f-good .ap-tag { color: var(--green); border-color: rgba(46, 213, 115, .4); background: var(--green-soft); }
.ap-ft { color: var(--tx-1); }

.rp-foot { margin-top: 10px; font-size: 11px; color: var(--tx-3); line-height: 1.7; }
</style>

<style>
/* 打印：隐去工作台外壳，转成浅色便于存档与打印 */
@media print {
  .side, .topbar, .rp-bar, .gen, .empty { display: none !important; }
  .main { padding: 0 !important; background: #fff !important; }
  body { background: #fff !important; }
  .report {
    background: #fff !important; border: none !important;
    color: #111 !important; padding: 0 !important;
  }
  .report h2, .report h3, .report h4, .report .rp-body,
  .report .ap-table td, .report .ap-k b, .report .af-num { color: #111 !important; }
  .report .rp-meta, .report .rp-foot, .report .dim,
  .report .af-name, .report .ap-table th, .report .ap-k span { color: #555 !important; }
  .report .rp-verdict { border-left-color: #333 !important; background: #f2f2f2 !important; color: #111 !important; }
  .ap-k { border: 1px solid #ddd !important; background: #fff !important; }
  .af-bar { background: #eee !important; }
  .af-bar i { background: #555 !important; }
  .rp-sec { break-inside: avoid; }
  .ap-block { break-inside: avoid; }
}
</style>
