<template>
  <div class="page fade-up">
    <div class="qb-wrap">
      <!-- 左：岗位列表（题库按岗位独立） -->
      <aside class="qb-side">
        <div class="qb-side-head">
          <span>岗位题库</span>
          <b>{{ positions.length }}</b>
        </div>
        <div class="qb-side-list">
          <div
            v-for="p in positions"
            :key="p.id"
            class="qb-jd"
            :class="{ on: p.id === jdId }"
            @click="pick(p.id)"
          >
            <div class="qb-jd-t">{{ p.title }}</div>
            <div class="qb-jd-s">
              <span v-if="p.question_count">{{ p.question_count }} 题</span>
              <span v-else class="dim">未生成</span>
              <span v-if="!p.has_jd" class="qb-jd-warn">无 JD</span>
            </div>
          </div>
          <div v-if="!positions.length" class="qb-empty">还没有岗位，先到「职位管理」新建</div>
        </div>
      </aside>

      <!-- 右：题库主体 -->
      <div class="qb-main">
        <section class="qb-bar">
          <div class="qb-bar-l">
            <div class="qb-title">
              {{ detail?.jd?.title || '选择左侧岗位' }}
              <span v-if="counts.total" class="pill pill-soft">{{ counts.total }} 题 · 满分 {{ counts.max_score }}</span>
            </div>
            <div class="dim qb-sub">
              题库按岗位自动生成：出题依据只取本岗位 JD，
              每题都带考察点、参考答案要点、三档评分标准与追问，可直接拿去面。
            </div>
          </div>
          <div class="qb-bar-r">
            <select class="qb-sel" v-model.number="count">
              <option v-for="n in [4, 6, 8, 10, 12]" :key="n" :value="n">{{ n }} 题</option>
            </select>
            <label class="qb-chk" title="关掉则只出规则版题目，不调用模型（秒出，但答案与评分标准较模板化）">
              <input type="checkbox" v-model="useLlm" /> 用模型写答案
            </label>
            <label class="qb-chk" title="勾上会清掉该岗位下系统生成过的题重新出；人工改过的题永远保留">
              <input type="checkbox" v-model="replace" /> 重建
            </label>
            <button class="btn btn-primary" :disabled="!jdId || busy || !detail?.jd?.text" @click="generate">
              {{ busy ? '生成中…' : (counts.total ? '重新生成' : '自动生成题库') }}
            </button>
            <button class="btn btn-sm" :disabled="!counts.total" @click="copyAll">复制全文</button>
            <button class="btn btn-sm" :disabled="!counts.total" @click="printReq">打印</button>
            <button class="btn btn-sm" :disabled="!jdId" @click="openCreate">+ 加一题</button>
          </div>
        </section>

        <!-- 生成进度：任务在服务端跑，切页不中断，回来接着显示 -->
        <section v-if="busy" class="card qb-gen">
          <div class="qb-ring"><i></i></div>
          <div class="qb-gen-tx">
            <b>{{ phase }}</b>
            <span class="dim">
              本地 7B 模型分批出题（每批 4 题），整份约 1–3 分钟；已用时 {{ elapsed }} 秒。
              <strong class="qb-hint">可以切到别的页面，任务不会中断</strong>，回来会接着显示进度。
            </span>
            <div class="qb-prog"><i :style="{ width: Math.max(pct, 3) + '%' }"></i></div>
          </div>
          <button class="btn btn-sm qb-cancel" @click="cancelGenerate">取消</button>
        </section>

        <!-- 生成结果提示 -->
        <section v-else-if="genNote" class="card qb-note" :class="{ warn: genWarn }">
          <span>{{ genNote }}</span>
          <button class="btn btn-sm" @click="genNote = ''">知道了</button>
        </section>

        <!-- 无 JD -->
        <section v-if="jdId && detail && !detail.jd.text" class="card qb-empty-card">
          <b>这个岗位还没有 JD 正文</b>
          <p>题库是从 JD 的岗位职责与任职要求里出的，先到「职位管理」把 JD 补全再来生成。</p>
        </section>

        <!-- 空状态 -->
        <section v-else-if="jdId && !counts.total" class="card qb-empty-card">
          <b>还没有题库</b>
          <p>点「自动生成题库」：系统先把 JD 拆成考察条目，再让模型为每条写题干、参考答案与评分标准。</p>
          <p class="dim">没有模型也能用——关掉「用模型写答案」会秒出一套规则版题库，参考答案与评分标准较模板化，可手动补。</p>
        </section>

        <!-- 题目卡片 -->
        <section v-for="(it, idx) in items" :key="it.id" class="qb-card card">
          <div class="qb-card-head">
            <span class="qb-no">{{ idx + 1 }}</span>
            <span class="qb-cat" :class="catCls(it.category)">{{ it.category }}</span>
            <span class="qb-diff" :class="{ hard: it.difficulty === '挑战', easy: it.difficulty === '基础' }">
              {{ it.difficulty }}
            </span>
            <span class="qb-focus" v-if="it.focus">{{ it.focus }}</span>
            <span class="qb-src" :class="'src-' + it.source">{{ srcLabel(it.source) }}</span>
            <div class="qb-acts">
              <button class="btn btn-sm" @click="openEdit(it)">编辑</button>
              <button class="btn btn-sm" @click="copyOne(it)">复制</button>
              <button class="btn btn-sm btn-danger" @click="remove(it)">删除</button>
            </div>
          </div>

          <div class="qb-q">{{ it.question }}</div>

          <div class="qb-basis" v-if="it.jd_basis">
            <span class="qb-lb">JD 依据</span>
            <span class="qb-basis-tx">{{ it.jd_basis }}</span>
          </div>

          <div class="qb-sect">
            <div class="qb-lb">参考答案要点</div>
            <ul class="qb-points">
              <li v-for="(p, i) in it.ref_answer.key_points" :key="i">{{ p }}</li>
              <li v-if="!it.ref_answer.key_points.length" class="dim">暂无要点，点「编辑」补充</li>
            </ul>
            <div class="qb-sample" v-if="it.ref_answer.sample">
              <span class="qb-lb">参考答法</span>
              <span>{{ it.ref_answer.sample }}</span>
            </div>
          </div>

          <div class="qb-sect">
            <div class="qb-lb">评分标准</div>
            <div class="qb-rubric">
              <div
                v-for="r in it.rubric"
                :key="r.level"
                class="qb-rub"
                :class="'rub-' + r.score"
              >
                <span class="qb-rub-lv">{{ r.level }}</span>
                <span class="qb-rub-sc">{{ r.score }} 分</span>
                <span class="qb-rub-d">{{ r.desc }}</span>
              </div>
            </div>
          </div>

          <div class="qb-probe" v-if="it.probe.length">
            <span class="qb-lb">追问</span>
            <span v-for="(p, i) in it.probe" :key="i" class="qb-chip">{{ p }}</span>
          </div>
        </section>
      </div>
    </div>

    <!-- 新增 / 编辑 -->
    <el-dialog v-model="dialog" :title="form.id ? '编辑题目' : '新增题目'" width="760px" top="5vh">
      <div class="form">
        <div class="fr2">
          <div class="fr">
            <label>类别</label>
            <el-select v-model="form.category" style="width: 100%">
              <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
            </el-select>
          </div>
          <div class="fr">
            <label>难度</label>
            <el-select v-model="form.difficulty" style="width: 100%">
              <el-option v-for="d in difficulties" :key="d" :label="d" :value="d" />
            </el-select>
          </div>
        </div>
        <div class="fr">
          <label>题干 *</label>
          <el-input v-model="form.question" type="textarea" :rows="3" placeholder="面试官照着念的一句话" />
        </div>
        <div class="fr">
          <label>考察点</label>
          <el-input v-model="form.focus" placeholder="这道题在验什么，如「SQL Server 索引优化深度」" />
        </div>
        <div class="fr">
          <label>JD 依据</label>
          <el-input v-model="form.jd_basis" placeholder="对应 JD 原文的那一条" />
        </div>
        <div class="fr">
          <label>参考答案要点（每行一条）</label>
          <el-input v-model="form.pointsText" type="textarea" :rows="3" />
        </div>
        <div class="fr">
          <label>参考答法</label>
          <el-input v-model="form.sample" type="textarea" :rows="2" placeholder="一段示范什么叫答得好" />
        </div>
        <div class="fr">
          <label>评分标准（优秀 5 / 合格 3 / 不合格 1，写可观察行为）</label>
          <div class="rub-edit" v-for="r in form.rubric" :key="r.level">
            <span class="rub-edit-lv">{{ r.level }}（{{ r.score }} 分）</span>
            <el-input v-model="r.desc" type="textarea" :rows="1" />
          </div>
        </div>
        <div class="fr">
          <label>追问（每行一条）</label>
          <el-input v-model="form.probeText" type="textarea" :rows="2" />
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="dialog = false">取消</button>
        <button class="btn btn-primary" :disabled="saving || !form.question.trim()" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { questionApi, taskApi } from '../api'

const route = useRoute()

const positions = ref([])
const jdId = ref(null)
const detail = ref(null)
const items = ref([])
const categories = ref([])
const difficulties = ref([])
const counts = ref({ total: 0, max_score: 0, by_category: {} })

const count = ref(8)
const useLlm = ref(true)
const replace = ref(false)
const busy = ref(false)
const phase = ref('')
const elapsed = ref(0)
const pct = ref(0)
const taskId = ref('')
const genNote = ref('')
const genWarn = ref(false)
let timer = null
let poller = null
let startedAt = 0

const dialog = ref(false)
const saving = ref(false)
const form = ref(blank())

const CAT_CLS = {
  专业深度: 'c-blue', 职责落地: 'c-purple', 项目复盘: 'c-green',
  业绩核实: 'c-yellow', 协作软性: 'c-pink', 动机稳定: 'c-gray',
  情景应变: 'c-orange', 加分项: 'c-teal',
}

function catCls(c) { return CAT_CLS[c] || 'c-gray' }
function srcLabel(s) {
  return { llm: '模型生成', rule: '规则生成', manual: '人工编辑' }[s] || s
}

function blank() {
  return {
    id: null, category: '专业深度', difficulty: '进阶', question: '', focus: '',
    jd_basis: '', pointsText: '', sample: '', probeText: '',
    rubric: [
      { level: '优秀', score: 5, desc: '' },
      { level: '合格', score: 3, desc: '' },
      { level: '不合格', score: 1, desc: '' },
    ],
  }
}

async function loadPositions() {
  const res = await questionApi.positions()
  positions.value = res.data || []
  if (!jdId.value) {
    const prefer = Number(route.query.jd_id)
    const hit = positions.value.find(p => p.id === prefer)
    jdId.value = (hit || positions.value[0] || {}).id || null
  }
}

async function loadDetail() {
  if (!jdId.value) return
  const res = await questionApi.list(jdId.value)
  detail.value = res.data
  items.value = res.data.items || []
  counts.value = res.data.counts || { total: 0, max_score: 0, by_category: {} }
  categories.value = res.data.categories || []
  difficulties.value = res.data.difficulties || []
}

function pick(id) {
  if (id === jdId.value) return
  // 换岗位：本页先脱离跟踪，原岗位的任务仍在服务端继续跑，切回来会重新接上
  stopPolling()
  tickStop()
  busy.value = false
  taskId.value = ''
  jdId.value = id
}

watch(jdId, async () => {
  await loadDetail()
  await attachRunning()
})

onMounted(async () => {
  await loadPositions()
  await loadDetail()
  await attachRunning()
})

function tickStart(fromMs) {
  // 统一用毫秒存起始时刻；接续已有任务时传 started_at*1000
  startedAt = fromMs || Date.now()
  const refresh = () => {
    elapsed.value = Math.max(0, Math.round((Date.now() - startedAt) / 1000))
  }
  refresh()
  timer = setInterval(refresh, 1000)
}
function tickStop() {
  if (timer) clearInterval(timer)
  timer = null
}

// 轮询任务进度：页面卸载只停轮询，任务在服务端继续跑
async function beginPolling(id) {
  taskId.value = id
  busy.value = true
  genNote.value = ''
  genWarn.value = false
  try {
    const res = await questionApi.generateStatus(id)
    const t = res.data || {}
    if (t.started_at) tickStart(t.started_at * 1000)
    applyStage(t)
  } catch { /* 首次读取失败不影响后续轮询 */ }

  if (poller) clearInterval(poller)
  poller = setInterval(async () => {
    try {
      const res = await questionApi.generateStatus(taskId.value)
      applyStage(res.data || {})
    } catch (e) {
      // 404 / 服务异常：停止轮询，提示可重新生成
      stopPolling()
      busy.value = false
      tickStop()
      genNote.value = '进度读取失败，任务可能已结束：' + (e?.message || '未知错误')
      genWarn.value = true
    }
  }, 2000)
}

function applyStage(t) {
  if (t.status === 'pending' || t.status === 'running') {
    pct.value = t.progress || 0
    phase.value = t.message || '生成中…'
    return
  }
  stopPolling()
  tickStop()
  busy.value = false
  if (t.status === 'completed') {
    pct.value = 100
    showResult(t.result || {})
    loadPositions()
    loadDetail()
  } else {
    genNote.value = '生成失败：' + (t.error || t.message || '未知错误')
    genWarn.value = true
  }
}

function showResult(d) {
  genNote.value = `已生成 ${d.generated ?? 0} 题：新增 ${d.added ?? 0}，复用 ${d.skipped ?? 0}，`
    + `当前库内共 ${d.total ?? 0} 题`
    + (d.engine === 'llm' ? '（模型撰写）' : d.engine === 'hybrid' ? '（模型为主，部分规则补齐）' : '（规则生成）')
    + (d.note ? `｜${d.note}` : '')
  genWarn.value = d.engine !== 'llm' || !!d.note
}

function stopPolling() {
  if (poller) clearInterval(poller)
  poller = null
}

// 回到页面时接上仍在跑的任务（切页不中断，进度与用时接着算）
async function attachRunning() {
  try {
    const res = await taskApi.running('question_bank')
    const mine = (res.data || []).filter(t => (t.params || {}).jd_id === jdId.value)
    // 接口会把"刚结束"的任务也带回来，先挑运行中的（取最新一条）
    const running = mine.filter(t => t.status === 'running' || t.status === 'pending').pop()
    if (running) {
      await beginPolling(running.task_id)
      return
    }
    // 离开期间已经跑完的：把结果直接显示出来，否则回来只看到旧列表，像白跑一趟
    const done = mine.filter(t => t.status === 'completed').pop()
    if (done && done.result && !genNote.value) showResult(done.result)
    const bad = mine.filter(t => t.status === 'failed').pop()
    if (bad && !genNote.value) {
      genNote.value = '生成失败：' + (bad.error || bad.message || '未知错误')
      genWarn.value = true
    }
  } catch { /* 没有运行中的任务属正常 */ }
}

onUnmounted(() => {
  stopPolling()
  tickStop()
})

async function generate() {
  if (!jdId.value) return
  if (replace.value) {
    try {
      await ElMessageBox.confirm(
        '「重建」会清掉该岗位下系统生成过的题并重新出题，人工编辑过的题会保留。继续吗？',
        '重建题库', { confirmButtonText: '继续', cancelButtonText: '取消' }
      )
    } catch { return }
  }
  busy.value = true
  genNote.value = ''
  genWarn.value = false
  pct.value = 0
  phase.value = '正在创建生成任务…'
  try {
    const res = await questionApi.generate(jdId.value, count.value, useLlm.value, replace.value)
    const d = res.data || {}
    if (d.reused) ElMessage.success('该岗位已在生成中，已接上原任务')
    await beginPolling(d.task_id)
  } catch (e) {
    busy.value = false
    genNote.value = '生成失败：' + (e?.response?.data?.message || e.message || '未知错误')
    genWarn.value = true
  }
}

async function cancelGenerate() {
  if (!taskId.value) return
  try {
    await questionApi.cancelGenerate(taskId.value)
    phase.value = '正在取消，等当前这题出完…'
    ElMessage.success('已请求取消，已生成的题会保留')
  } catch (e) {
    ElMessage.error('取消失败：' + (e?.message || '未知错误'))
  }
}

function openCreate() {
  form.value = blank()
  dialog.value = true
}

function openEdit(it) {
  form.value = {
    id: it.id,
    category: it.category,
    difficulty: it.difficulty,
    question: it.question,
    focus: it.focus || '',
    jd_basis: it.jd_basis || '',
    pointsText: (it.ref_answer.key_points || []).join('\n'),
    sample: it.ref_answer.sample || '',
    probeText: (it.probe || []).join('\n'),
    rubric: (it.rubric || []).map(r => ({ ...r })),
  }
  if (form.value.rubric.length !== 3) {
    form.value.rubric = blank().rubric
  }
  dialog.value = true
}

async function save() {
  if (!form.value.question.trim()) return
  const payload = {
    jd_id: jdId.value,
    category: form.value.category,
    difficulty: form.value.difficulty,
    question: form.value.question.trim(),
    focus: form.value.focus.trim() || null,
    jd_basis: form.value.jd_basis.trim() || null,
    ref_answer: {
      key_points: form.value.pointsText.split('\n').map(s => s.trim()).filter(Boolean),
      sample: form.value.sample.trim(),
    },
    rubric: form.value.rubric,
    probe: form.value.probeText.split('\n').map(s => s.trim()).filter(Boolean),
  }
  saving.value = true
  try {
    if (form.value.id) {
      await questionApi.update(form.value.id, payload)
    } else {
      await questionApi.create(payload)
    }
    dialog.value = false
    await loadPositions()
    await loadDetail()
    ElMessage.success('已保存')
  } finally {
    saving.value = false
  }
}

async function remove(it) {
  try {
    await ElMessageBox.confirm('删除后不可恢复，确定删除这道题吗？', '删除题目',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  await questionApi.remove(it.id)
  await loadPositions()
  await loadDetail()
}

function itemText(it, no) {
  const lines = [`${no}. [${it.category}/${it.difficulty}] ${it.question}`]
  if (it.focus) lines.push(`   考察点：${it.focus}`)
  if (it.jd_basis) lines.push(`   JD 依据：${it.jd_basis}`)
  lines.push('   参考答案要点：')
  ;(it.ref_answer.key_points || []).forEach(p => lines.push(`   · ${p}`))
  if (it.ref_answer.sample) lines.push(`   参考答法：${it.ref_answer.sample}`)
  lines.push('   评分标准：' + (it.rubric || []).map(r => `${r.score} 分（${r.level}）${r.desc}`).join('；'))
  if (it.probe && it.probe.length) lines.push('   追问：' + it.probe.map((p, i) => `${i + 1}) ${p}`).join(' '))
  return lines.join('\n')
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败，请手动选择文本')
  }
}

function copyOne(it) {
  const idx = items.value.indexOf(it)
  copyText(itemText(it, idx + 1))
}

function copyAll() {
  const head = `【${detail.value?.jd?.title || ''}】面试题库（共 ${items.value.length} 题）\n`
  copyText(head + items.value.map((it, i) => itemText(it, i + 1)).join('\n\n'))
}

function printReq() {
  window.print()
}
</script>

<style scoped>
.qb-wrap { display: grid; grid-template-columns: 218px 1fr; gap: 14px; align-items: start; }

/* 左侧岗位 */
.qb-side { background: var(--bg-card); border: 1px solid var(--line-soft); border-radius: var(--radius); overflow: hidden; }
.qb-side-head { display: flex; justify-content: space-between; align-items: center; padding: 12px 14px; border-bottom: 1px solid var(--line-soft); font-weight: 600; }
.qb-side-head b { color: var(--tx-3); font-weight: 500; }
.qb-side-list { max-height: calc(100vh - 210px); overflow-y: auto; padding: 6px; }
.qb-jd { padding: 9px 10px; border-radius: 8px; cursor: pointer; }
.qb-jd:hover { background: var(--bg-card-2); }
.qb-jd.on { background: var(--brand-soft); }
.qb-jd-t { font-size: 13px; color: var(--tx-1); line-height: 1.35; }
.qb-jd.on .qb-jd-t { color: var(--brand); font-weight: 600; }
.qb-jd-s { margin-top: 3px; font-size: 11px; color: var(--tx-3); display: flex; gap: 8px; }
.qb-jd-warn { color: var(--yellow); }
.qb-empty { padding: 16px 12px; color: var(--tx-3); font-size: 12px; line-height: 1.6; }

/* 工具条 */
.qb-main { min-width: 0; display: flex; flex-direction: column; gap: 12px; }
.qb-bar { display: flex; justify-content: space-between; gap: 14px; align-items: flex-start; flex-wrap: wrap;
  background: var(--bg-card); border: 1px solid var(--line-soft); border-radius: var(--radius); padding: 14px 16px; }
.qb-title { font-size: 16px; font-weight: 600; display: flex; align-items: center; gap: 10px; }
.qb-sub { font-size: 12px; margin-top: 6px; line-height: 1.6; max-width: 620px; }
.qb-bar-r { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.qb-sel { background: var(--bg-inset); color: var(--tx-1); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; font-size: 12px; }
.qb-chk { display: flex; align-items: center; gap: 5px; font-size: 12px; color: var(--tx-2); cursor: pointer; white-space: nowrap; }
.pill-soft { background: var(--bg-inset); color: var(--tx-2); font-weight: 500; }

/* 生成中 / 提示 */
.qb-gen { display: flex; align-items: center; gap: 14px; padding: 16px; }
.qb-ring { width: 26px; height: 26px; border-radius: 50%; border: 3px solid var(--brand-soft); border-top-color: var(--brand); animation: spin 0.9s linear infinite; flex: none; }
@keyframes spin { to { transform: rotate(360deg); } }
.qb-gen-tx { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; }
.qb-gen-tx b { font-size: 13px; }
.qb-gen-tx span { font-size: 12px; line-height: 1.6; }
.qb-hint { color: var(--brand); font-weight: 600; }
.qb-prog { height: 4px; border-radius: 2px; background: var(--brand-soft); overflow: hidden; margin-top: 6px; }
.qb-prog i { display: block; height: 100%; background: var(--brand); border-radius: 2px; transition: width 0.4s ease; }
.qb-cancel { flex: none; align-self: flex-start; }
.qb-note { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 16px;
  background: var(--green-soft); border: 1px solid var(--line-soft); border-radius: var(--radius); font-size: 12px; color: var(--green); }
.qb-note.warn { background: var(--yellow-soft); color: var(--yellow); }
.qb-empty-card { padding: 22px; text-align: center; color: var(--tx-2); }
.qb-empty-card b { font-size: 14px; }
.qb-empty-card p { font-size: 12px; line-height: 1.7; margin: 8px 0 0; }

/* 题目卡片 */
.qb-card { padding: 16px 18px; display: flex; flex-direction: column; gap: 11px; }
.qb-card-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.qb-no { width: 22px; height: 22px; border-radius: 6px; background: var(--bg-inset); color: var(--tx-2);
  font-size: 12px; display: flex; align-items: center; justify-content: center; flex: none; }
.qb-cat { font-size: 11px; padding: 2px 8px; border-radius: 999px; font-weight: 500; }
.c-blue { background: var(--brand-soft); color: var(--brand); }
.c-purple { background: var(--purple-soft); color: var(--purple); }
.c-green { background: var(--green-soft); color: var(--green); }
.c-yellow { background: var(--yellow-soft); color: var(--yellow); }
.c-pink { background: var(--red-soft); color: var(--red); }
.c-orange { background: var(--yellow-soft); color: var(--yellow); }
.c-teal { background: var(--green-soft); color: var(--green); }
.c-gray { background: var(--bg-inset); color: var(--tx-3); }
.qb-diff { font-size: 11px; color: var(--tx-3); border: 1px solid var(--line-soft); border-radius: 999px; padding: 1px 7px; }
.qb-diff.hard { color: var(--red); border-color: var(--red-soft); }
.qb-diff.easy { color: var(--green); border-color: var(--green-soft); }
.qb-focus { font-size: 12px; color: var(--tx-3); }
.qb-src { font-size: 11px; color: var(--tx-3); margin-left: auto; }
.qb-src.src-manual { color: var(--purple); }
.qb-acts { display: flex; gap: 6px; }
.qb-acts .btn { padding: 3px 9px; font-size: 11px; }
.qb-acts .btn-danger { color: var(--red); }
.qb-acts .btn-danger:hover { border-color: var(--red); }

.qb-q { font-size: 14px; line-height: 1.65; color: var(--tx-1); font-weight: 500; }
.qb-basis { display: flex; gap: 8px; font-size: 12px; color: var(--tx-2); background: var(--bg-inset);
  border-radius: 8px; padding: 8px 10px; line-height: 1.6; }
.qb-basis-tx { color: var(--tx-2); }
.qb-lb { color: var(--tx-3); font-size: 11px; flex: none; }
.qb-sect { display: flex; flex-direction: column; gap: 6px; }
.qb-points { margin: 0; padding-left: 18px; font-size: 12px; line-height: 1.8; color: var(--tx-2); }
.qb-sample { display: flex; gap: 8px; font-size: 12px; color: var(--tx-2); line-height: 1.7;
  border-left: 2px solid var(--line-soft); padding-left: 10px; }

.qb-rubric { display: flex; flex-direction: column; gap: 6px; }
.qb-rub { display: grid; grid-template-columns: 52px 46px 1fr; gap: 8px; align-items: start;
  font-size: 12px; padding: 7px 10px; border-radius: 8px; background: var(--bg-inset); line-height: 1.6; }
.qb-rub-lv { font-weight: 600; }
.qb-rub-sc { color: var(--tx-3); }
.rub-5 .qb-rub-lv { color: var(--green); }
.rub-3 .qb-rub-lv { color: var(--brand); }
.rub-1 .qb-rub-lv { color: var(--red); }
.qb-rub-d { color: var(--tx-2); }

.qb-probe { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; }
.qb-chip { background: var(--bg-inset); color: var(--tx-2); border-radius: 999px; padding: 2px 9px; font-size: 11px; }

.rub-edit { display: flex; gap: 8px; align-items: flex-start; margin-bottom: 6px; }
.rub-edit-lv { font-size: 12px; color: var(--tx-3); width: 92px; flex: none; padding-top: 7px; }

@media print {
  .qb-side, .qb-bar-r, .qb-acts, .qb-note { display: none !important; }
  .qb-wrap { grid-template-columns: 1fr; }
  .qb-card { break-inside: avoid; border: 1px solid #ccc; }
}
</style>
