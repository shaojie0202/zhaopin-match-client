<template>
  <div class="page fade-up">
    <!-- 左：候选人列表 -->
    <aside class="list">
      <div class="list-head">
        <span>候选人评审</span>
        <span class="dim">{{ list.length }} 人</span>
      </div>
      <div class="list-body">
        <div v-if="!list.length" class="list-empty">暂无候选人</div>
        <div
          v-for="c in list"
          :key="c.id"
          class="li"
          :class="{ on: c.id === currentId }"
          @click="select(c.id)"
        >
          <div class="li-top">
            <span class="pill" :class="pillCls(c.grade)">{{ c.grade || '未评估' }}</span>
            <span class="li-score" :class="scoreCls(c.score)">{{ c.score ?? '—' }}</span>
          </div>
          <div class="li-name">{{ c.name }}</div>
          <div class="li-sum">{{ c.summary || c.position }}</div>
        </div>
      </div>
    </aside>

    <!-- 右：详情 -->
    <div class="detail" v-loading="loading">
      <template v-if="detail">
        <div class="rv-head">
          <div>
            <h3>{{ detail.name }}</h3>
            <p>{{ detail.position }} · {{ detail.stage }}
              <span v-if="detail.education"> · {{ detail.education }}</span>
              <span v-if="detail.experience_years"> · {{ detail.experience_years }} 年</span>
            </p>
          </div>
          <span class="pill" :class="pillCls(detail.grade)">{{ detail.grade || '未评估' }} 级</span>
        </div>

        <!-- AI 初筛 · BARS 行为锚定判档 -->
        <section class="card ai-card" v-loading="reeval">
          <div class="ai-top">
            <span class="pill pill-purple">BARS 判档</span>
            <b class="ai-score" :class="scoreCls(detail.score)">{{ detail.score ?? '—' }}</b>
            <span class="dim">分</span>
            <span class="pill" :class="pillCls(detail.grade)">{{ detail.grade || '未评估' }} 级</span>
            <span v-if="bars.confidence != null" class="conf-badge" :class="confCls(bars.confidence)">
              置信度 {{ bars.confidence }}
            </span>
            <span class="eng-badge">{{ engineLabel }}</span>
            <span v-if="bars.needs_review" class="review-flag">需人工复核</span>
            <button v-if="detail.jd_id" class="rebar" :disabled="reeval" @click="reevaluate">
              {{ reeval ? '模型复核中…' : '按 BARS 重新判档' }}
            </button>
            <span v-if="detail.review_note" class="pill" style="margin-left:auto">
              人工结论：{{ detail.review_note }}
            </span>
          </div>

          <!-- 硬门槛 -->
          <div v-if="gate.checks?.length" class="gate" :class="{ bad: gate.veto }">
            <span class="gate-title">
              {{ gate.veto ? '硬门槛一票否决' : (gate.passed ? '硬门槛通过' : '硬门槛存疑') }}
            </span>
            <div class="gate-items">
              <span
                v-for="c in gate.checks"
                :key="c.item"
                class="gi"
                :class="c.ok === true ? 'ok' : (c.ok === false ? 'no' : 'unk')"
              >
                {{ c.item }}：{{ c.actual }}
                <i v-if="c.required && c.item !== c.required">要求 {{ c.required }}</i>
              </span>
            </div>
          </div>

          <!-- 五维 × L0–L3 -->
          <div class="bars-grid" v-if="detail.dimensions.length">
            <div class="bg-row head">
              <span>维度</span><span>档位</span><span>权重</span><span>判档依据（可溯源）</span>
            </div>
            <div class="bg-row" v-for="d in detail.dimensions" :key="d.key">
              <div class="bg-name">
                <span>{{ d.label }}</span>
                <i>{{ d.question }}</i>
              </div>
              <span class="lv" :class="'lv-' + d.level">{{ d.level === 'NA' ? '未判档' : d.level }}</span>
              <span class="bg-w">{{ d.weight }}%</span>
              <div class="bg-body">
                <div class="bg-why">{{ d.rationale }}</div>
                <div class="bg-anchor" v-if="d.anchor">锚点：{{ d.anchor }}</div>
                <div class="bg-ev">
                  <div
                    v-for="(e, i) in shownEv(d)"
                    :key="i"
                    class="ev"
                    :class="{ lvllm: d.evidence_source === 'llm' }"
                  >“{{ e }}”</div>
                </div>
                <div class="bg-foot">
                  <button v-if="d.evidence.length > 2" class="ev-more" @click="toggleEv(d.key)">
                    {{ expanded[d.key] ? '收起证据' : `展开 ${d.evidence.length - 2} 条证据` }}
                  </button>
                  <span v-if="d.diverged" class="div-tag">
                    规则判 {{ d.level_rule }}，模型判 {{ d.level }}
                  </span>
                  <span v-else-if="d.diverged_big" class="div-tag">
                    模型判 {{ d.llm_level_rejected }} 与规则差 ≥2 档，保留规则档
                  </span>
                  <span v-else-if="d.llm_level_rejected" class="div-tag">
                    模型判 {{ d.llm_level_rejected }} 无原文证据，已回退规则档
                  </span>
                </div>
              </div>
            </div>
          </div>
          <div v-else class="dims-empty">
            该候选人尚未关联岗位，无法按评分卡判档。
            去「职位管理」给候选人关联岗位后，再回来评审。
          </div>

          <!-- 置信度三信号 -->
          <div class="conf-row" v-if="signals">
            <div class="cf">
              <b>{{ signals.consistency }}</b><span>档位一致性 · 50%</span>
            </div>
            <div class="cf">
              <b>{{ signals.evidence }}</b><span>证据覆盖度 · 30%</span>
            </div>
            <div class="cf">
              <b>{{ signals.hard_certainty }}</b><span>硬门槛确定性 · 20%</span>
            </div>
            <div class="cf">
              <b>{{ bars.confidence }}</b><span>综合置信度</span>
            </div>
          </div>

          <div class="flags" v-if="bars.flags?.length">
            <span v-for="(f, i) in bars.flags" :key="i" class="flag">{{ f }}</span>
          </div>

          <!-- 扣分项：分数是怎么被扣掉的（V2.11） -->
          <div class="ded" v-if="deductions.length">
            <div class="ded-head">
              <span class="ded-title">扣分项</span>
              <span class="dim">
                五维共失 {{ deductionsRaw.dim_lost_total }} 分
                <template v-if="cappedScore">（原应为 {{ cappedScore }}，封顶后实得 {{ bars.score }}）</template>
                ；逐项对回维度与原文证据，不是另算一套分
              </span>
            </div>
            <div class="ded-row" v-for="(d, i) in deductions" :key="i" :class="'sev-' + d.severity">
              <span class="ded-lb">{{ d.label }}</span>
              <span class="ded-lost" v-if="d.kind === 'dim'">−{{ d.lost_points }}</span>
              <span class="ded-lost cap" v-else>封顶</span>
              <span class="ded-rx">{{ d.reason }}</span>
              <span class="ded-cap" v-if="d.cap_note">{{ d.cap_note }}</span>
            </div>
          </div>

          <!-- 人工扣分项：系统看不出来的风险，由招聘负责人记录 -->
          <div class="ded manual">
            <div class="ded-head">
              <span class="ded-title">人工扣分项</span>
              <span class="dim">只作评审记录，不改动自动判档</span>
              <button class="ded-add" @click="addDed">+ 添加</button>
            </div>
            <div class="ded-row" v-for="(d, i) in (detail.manual_deductions || [])" :key="'m' + i">
              <span class="ded-lb">{{ d.title }}</span>
              <span class="ded-rx">{{ d.reason || '—' }}</span>
              <button class="ded-x" title="删除" @click="removeDed(i)">×</button>
            </div>
            <div v-if="!(detail.manual_deductions || []).length" class="dim small">
              系统判档看不出来的风险（离职原因存疑、行业口碑待核、薪资预期反复）记在这里，面试时一并核。
            </div>
          </div>

          <div class="llm-note" v-if="bars.llm_note">
            模型复核意见：{{ bars.llm_note }}
          </div>
          <div class="llm-note warn" v-if="bars.llm_error">
            {{ bars.llm_error }}
          </div>
          <div class="legend">
            <span class="lv lv-L3">L3 100</span>
            <span class="lv lv-L2">L2 80</span>
            <span class="lv lv-L1">L1 60</span>
            <span class="lv lv-L0">L0 35</span>
            <span class="lv lv-NA">未判档 70（中性，不计奖惩）</span>
            <span class="dim">适配分 = Σ 档位分 × 维度权重；S≥85 / A≥75 / B≥60 / C&lt;60</span>
          </div>
        </section>

        <!-- 复试提纲 · 按候选人汇总疑点 / 问题 / 验证项 -->
        <section class="card guide-card" v-loading="guideLoading">
          <div class="card-title">
            <span class="dot"></span>复试提纲
            <span v-if="guide" class="g-ready" :class="'gr-' + guide.tone">{{ guide.readiness }}</span>
            <button
              v-if="guide && ((guide.keypoints && guide.keypoints.length) || guide.doubts.length)"
              class="g-copy"
              @click="copyGuide"
            >复制全文</button>
          </div>

          <template v-if="guide">
            <p class="g-head">{{ guide.headline }}</p>
            <p class="g-minor" v-if="guide.counts && guide.counts.minor_divergence">
              另有 {{ guide.counts.minor_divergence }} 处一档内分歧，属正常波动，不单独追问
            </p>

            <!-- 关键面试点：岗位 JD × 简历原文 逐条交叉提取 -->
            <div class="g-block" v-if="guide.keypoints && guide.keypoints.length">
              <div class="g-label">
                关键面试点<span class="g-n">{{ guide.keypoints.length }}</span>
                <span class="g-hint">岗位要求 × 简历原文，逐条对照</span>
              </div>
              <div
                class="g-kp"
                v-for="k in guide.keypoints"
                :key="k.id"
                :class="{ 'kp-gap': k.gap }"
              >
                <div class="kp-top">
                  <span class="kp-kind" :class="'kk-' + k.kind">{{ k.kind_label }}</span>
                  <span class="kp-title">{{ k.title }}</span>
                </div>
                <div class="kp-basis">
                  <div class="kb-row">
                    <span class="kb-tag">岗位</span>
                    <span class="kb-txt">{{ k.jd_basis || basisHint(k) }}</span>
                  </div>
                  <div class="kb-row">
                    <span class="kb-tag kb-r">简历</span>
                    <span class="kb-txt" :class="{ 'kb-miss': !k.resume_basis }">
                      {{ k.resume_basis || '简历里找不到对应描述' }}
                    </span>
                  </div>
                </div>
                <div class="kp-ask"><span class="kp-q">问</span>{{ k.ask }}</div>
                <div class="kp-probe" v-if="k.probe && k.probe.length">
                  <span class="kp-pt">追问</span>
                  <span class="pp" v-for="(p, i) in k.probe" :key="i">{{ p }}</span>
                </div>
                <div class="kp-std">
                  <span class="ok">答得好 · {{ k.good }}</span>
                  <span class="no">要警惕 · {{ k.risk }}</span>
                </div>
              </div>
            </div>

            <div class="g-block" v-if="guide.doubts.length">
              <div class="g-label">疑点<span class="g-n">{{ guide.doubts.length }}</span></div>
              <div class="g-doubt" v-for="d in guide.doubts" :key="d.id">
                <span class="g-sev" :class="'sev-' + d.severity">{{ d.severity_label }}</span>
                <div class="g-dbody">
                  <div class="g-dtitle">{{ d.title }}</div>
                  <div class="g-ddetail">{{ d.detail }}</div>
                </div>
              </div>
            </div>

            <div class="g-block" v-if="guide.questions.length">
              <div class="g-label">候选问题<span class="g-n">{{ guide.questions.length }}</span></div>
              <div class="g-q" v-for="(q, i) in guide.questions" :key="q.id">
                <span class="g-qn">{{ i + 1 }}</span>
                <div>
                  <div class="g-qtext">{{ q.question }}</div>
                  <div class="g-listen" v-if="q.listen_for">听什么 · {{ q.listen_for }}</div>
                </div>
              </div>
            </div>

            <div class="g-block" v-if="guide.verifications.length">
              <div class="g-label">需要验证的项<span class="g-n">{{ guide.verifications.length }}</span></div>
              <div class="g-ver" v-for="v in guide.verifications" :key="v.id">
                <span class="g-vbadge" :class="{ 'vb-block': v.blocking }">
                  {{ v.blocking ? '阻断' : '核验' }}
                </span>
                <div>
                  <div class="g-vitem">{{ v.item }}</div>
                  <div class="g-vhow">{{ v.how }}</div>
                </div>
              </div>
            </div>

            <p
              v-if="!guide.doubts.length && !(guide.keypoints && guide.keypoints.length)"
              class="g-clear"
            >{{ guide.readiness }}</p>
          </template>
          <p v-else-if="!guideLoading" class="g-null">
            该候选人尚未关联岗位，取不到岗位 JD，无法提取关键面试点
          </p>
        </section>

        <!-- 基本信息 -->
        <section class="card">
          <div class="card-title"><span class="dot"></span>基本信息</div>
          <div class="info-grid">
            <div><span class="k">学历</span><span class="v">{{ detail.education || '—' }}</span></div>
            <div><span class="k">专业</span><span class="v">{{ detail.major || '—' }}</span></div>
            <div><span class="k">工作年限</span><span class="v">{{ detail.experience_years || '—' }}</span></div>
            <div><span class="k">行业</span><span class="v">{{ detail.industry || '—' }}</span></div>
            <div><span class="k">期望薪资</span><span class="v">{{ detail.expected_salary || '—' }}</span></div>
            <div><span class="k">期望地点</span><span class="v">{{ detail.expected_location || '—' }}</span></div>
          </div>
          <div class="skills" v-if="detail.skills.length">
            <span v-for="s in detail.skills" :key="s" class="sk">{{ s }}</span>
          </div>
        </section>

        <!-- 简历原文 -->
        <section class="card">
          <div class="card-title"><span class="dot"></span>简历原文</div>
          <pre class="raw">{{ detail.raw_text || '（无原文）' }}</pre>
        </section>

        <!-- 结论 -->
        <section class="card decide">
          <div class="card-title"><span class="dot"></span>你的结论</div>
          <div class="dec-btns">
            <button class="dec pass" :class="{ on: conclusion === '通过' }" @click="conclusion = '通过'">通过</button>
            <button class="dec reject" :class="{ on: conclusion === '不通过' }" @click="conclusion = '不通过'">不通过</button>
          </div>
          <button
            class="btn btn-primary confirm"
            :disabled="!conclusion || saving"
            @click="submit"
          >
            {{ saving ? '保存中…' : '确认并看下一位 →' }}
          </button>
        </section>
      </template>
      <div v-else-if="!loading" class="empty">从左侧选择一位候选人</div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { deductionApi } from '../api'

const route = useRoute()
const router = useRouter()
const list = ref([])
const detail = ref(null)
const loading = ref(false)
const saving = ref(false)
const reeval = ref(false)
const expanded = ref({})
const conclusion = ref('')
const currentId = ref(Number(route.params.id) || 0)
const guide = ref(null)
const guideLoading = ref(false)

const bars = computed(() => detail.value?.bars || {})
const gate = computed(() => bars.value.hard_gate || {})
const signals = computed(() => bars.value.confidence_signals || null)
const deductionsRaw = computed(() => bars.value.deductions || { items: [], dim_lost_total: 0 })
const deductions = computed(() => deductionsRaw.value.items || [])
// 有硬门槛/数据不足这类封顶约束时，五维失分算出来的原始分 ≠ 实际得分，要讲清哪一步被压了
const cappedScore = computed(() => {
  const raw = Math.round((100 - (deductionsRaw.value.dim_lost_total || 0)) * 10) / 10
  const got = bars.value.score
  return (got != null && raw - got >= 0.5) ? raw : null
})
const engineLabel = computed(() => ({
  rule: '规则判档', hybrid: '规则 + 模型复核', llm: '模型判档',
}[bars.value.engine] || '规则判档'))

function confCls(v) {
  if (v == null) return ''
  if (v >= 85) return 'cf-good'
  if (v >= 70) return 'cf-mid'
  return 'cf-bad'
}
function shownEv(d) {
  return expanded.value[d.key] ? d.evidence : d.evidence.slice(0, 2)
}
function toggleEv(key) {
  expanded.value = { ...expanded.value, [key]: !expanded.value[key] }
}

// ---------- 人工扣分项（V2.11） ----------
async function addDed() {
  if (!detail.value?.id) return
  let title = ''
  try {
    const r = await ElMessageBox.prompt(
      '这条扣分项是什么？如「上一段离职原因存疑」「同行业口碑待核」',
      '添加人工扣分项',
      { inputPlaceholder: '扣分项名称', confirmButtonText: '下一步', cancelButtonText: '取消',
        inputValidator: v => (v || '').trim().length >= 2 || '至少写 2 个字' }
    )
    title = (r.value || '').trim()
  } catch { return }
  let reason = ''
  try {
    const r2 = await ElMessageBox.prompt(
      '依据或具体事实，面试时一并核实（可留空）', '补充依据',
      { inputPlaceholder: '如「面试中回避离职原因」「简历前后任职时间对不上」',
        confirmButtonText: '保存', cancelButtonText: '跳过' }
    )
    reason = (r2.value || '').trim()
  } catch { reason = '' }
  const res = await deductionApi.add(detail.value.id, { title, reason })
  detail.value.manual_deductions = res.data.manual_deductions || []
  ElMessage.success('已记录扣分项')
}

async function removeDed(index) {
  if (!detail.value?.id) return
  const res = await deductionApi.remove(detail.value.id, index)
  detail.value.manual_deductions = res.data.manual_deductions || []
}
async function reevaluate() {
  if (!detail.value?.id || reeval.value) return
  reeval.value = true
  try {
    const res = await axios.post(`/api/v1/bars/${detail.value.id}/evaluate`)
    const d = res.data.data
    ElMessage.success(`已按 BARS 重新判档：${d.score} 分 / ${d.grade} 级`)
    await select(currentId.value)
  } catch (e) {
    ElMessage.error('重新判档失败，已保留原结果')
  } finally {
    reeval.value = false
  }
}

function pillCls(g) {
  return { S: 'pill-s', A: 'pill-a', B: 'pill-b', C: 'pill-c' }[g] || ''
}
function scoreCls(s) {
  if (s == null) return 'dim'
  if (s >= 85) return 'sc-s'
  if (s >= 75) return 'sc-a'
  if (s >= 60) return 'sc-b'
  return 'sc-c'
}
function barCls(s) {
  if (s >= 85) return 'b-s'
  if (s >= 75) return 'b-a'
  if (s >= 60) return 'b-b'
  return 'b-c'
}

async function loadList() {
  const res = await axios.get('/api/v1/candidates/board')
  const cols = res.data.data.columns
  const order = ['待评估', '初试', '复试', '背调', '待发 Offer', 'Offer / 入职', '已入职']
  list.value = order.flatMap((k) => {
    const col = cols.find((c) => c.label === k)
    return col ? col.cards : []
  })
}

async function loadGuide(id) {
  guideLoading.value = true
  try {
    const res = await axios.get(`/api/v1/bars/${id}/guide`)
    guide.value = res.data.data
  } catch (e) {
    guide.value = null
  } finally {
    guideLoading.value = false
  }
}

// JD 没点名的点（项目 / 业绩），说明依据来自简历侧，需要核实而不是核对
function basisHint(k) {
  if (k.kind === 'project') return '岗位 JD 未点名 · 简历自述的项目经历'
  if (k.kind === 'achievement') return '岗位 JD 未点名 · 简历自述的量化结果'
  return '简历侧亮点，岗位 JD 未点名'
}

function guideText() {  const g = guide.value
  if (!g) return ''
  const lines = [
    `${detail.value?.name || ''}${detail.value?.position ? ' · ' + detail.value.position : ''}`,
    g.readiness,
  ]
  if (g.keypoints && g.keypoints.length) {
    lines.push('', '【关键面试点】')
    g.keypoints.forEach((k, i) => {
      lines.push(`${i + 1}. [${k.kind_label}] ${k.title}`)
      lines.push(`   岗位：${k.jd_basis || '简历侧亮点，JD 未点名'}`)
      lines.push(`   简历：${k.resume_basis || '未体现，需当面确认'}`)
      lines.push(`   问：${k.ask}`)
      if (k.probe?.length) lines.push(`   追问：${k.probe.join('；')}`)
      lines.push(`   答得好：${k.good}`)
      lines.push(`   要警惕：${k.risk}`)
    })
  }
  if (g.doubts.length) {
    lines.push('', '【疑点】')
    g.doubts.forEach((d, i) => {
      lines.push(`${i + 1}. [${d.severity_label}] ${d.dimension_label}｜${d.title}`)
      lines.push(`   ${d.detail}`)
    })
  }
  if (g.questions.length) {
    lines.push('', '【候选问题】')
    g.questions.forEach((q, i) => {
      lines.push(`${i + 1}. ${q.question}`)
      if (q.listen_for) lines.push(`   听什么：${q.listen_for}`)
    })
  }
  if (g.verifications.length) {
    lines.push('', '【需要验证的项】')
    g.verifications.forEach((v, i) => {
      lines.push(`${i + 1}. ${v.item}${v.blocking ? '（阻断项）' : ''}`)
      lines.push(`   ${v.how}`)
    })
  }
  if (deductions.value.length) {
    lines.push('', '【扣分项】')
    deductions.value.forEach((d, i) => {
      const lost = d.kind === 'dim' ? `−${d.lost_points} 分` : '封顶约束'
      lines.push(`${i + 1}. [${lost}] ${d.label}：${d.reason}`)
      if (d.cap_note) lines.push(`   ${d.cap_note}`)
    })
  }
  if ((detail.value?.manual_deductions || []).length) {
    lines.push('', '【人工扣分项（需当面核实）】')
    detail.value.manual_deductions.forEach((d, i) => {
      lines.push(`${i + 1}. ${d.title}${d.reason ? '：' + d.reason : ''}`)
    })
  }
  return lines.join('\n')
}

async function copyGuide() {
  const text = guideText()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('复试提纲已复制到剪贴板')
  } catch (e) {
    ElMessage.warning('复制失败，请手动选中文本')
  }
}

async function select(id) {
  if (!id) return
  currentId.value = id
  conclusion.value = ''
  loading.value = true
  guide.value = null
  loadGuide(id)
  try {
    const res = await axios.get(`/api/v1/candidates/${id}/review`)
    detail.value = res.data.data
  } catch (e) {
    detail.value = null
  } finally {
    loading.value = false
  }
}

async function submit() {
  if (!conclusion.value || saving.value) return
  saving.value = true
  try {
    await axios.post(`/api/v1/candidates/${currentId.value}/review`, {
      conclusion: conclusion.value,
    })
    const idx = list.value.findIndex((c) => c.id === currentId.value)
    await loadList()
    const next = list.value[Math.min(idx, list.value.length - 1)]
    conclusion.value = ''
    if (next) await select(next.id)
    else router.push('/pipeline')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await loadList()
  if (currentId.value) await select(currentId.value)
  else if (list.value.length) await select(list.value[0].id)
})
</script>

<style scoped>
.page { display: grid; grid-template-columns: 268px 1fr; gap: 14px; align-items: start; }

/* 左列表 */
.list {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); overflow: hidden;
  position: sticky; top: 0;
}
.list-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 13px 14px; font-size: 12.5px; font-weight: 600;
  border-bottom: 1px solid var(--line-soft);
}
.list-body { max-height: calc(100vh - 150px); overflow-y: auto; padding: 8px; }
.list-empty { padding: 24px; text-align: center; color: var(--tx-3); font-size: 12px; }
.li {
  padding: 10px 11px; border-radius: 9px; cursor: pointer;
  border: 1px solid transparent; margin-bottom: 5px;
}
.li:hover { background: var(--bg-card-2); }
.li.on { background: rgba(74, 124, 255, .1); border-color: rgba(74, 124, 255, .35); }
.li-top { display: flex; align-items: center; justify-content: space-between; }
.li-score { font-size: 12.5px; font-weight: 700; }
.li-name { margin-top: 6px; font-size: 12.5px; font-weight: 600; }
.li-sum {
  margin-top: 3px; font-size: 11px; color: var(--tx-3);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

/* 右详情 */
.detail { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.rv-head { display: flex; align-items: flex-start; justify-content: space-between; }
.rv-head h3 { font-size: 17px; font-weight: 700; }
.rv-head p { margin-top: 5px; font-size: 12px; color: var(--tx-2); }

.ai-card { border-color: #2A2440; background: linear-gradient(180deg, #16132400, #12151D); }
.ai-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ai-score { font-size: 24px; font-weight: 700; }
.conf-badge {
  font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 10px;
  border: 1px solid var(--line-soft); color: var(--tx-2);
}
.cf-good { color: var(--green); border-color: rgba(46, 213, 115, .45); background: var(--green-soft); }
.cf-mid { color: var(--yellow); border-color: rgba(245, 165, 36, .4); background: var(--yellow-soft); }
.cf-bad { color: var(--red); border-color: rgba(239, 75, 75, .4); background: var(--red-soft); }
.eng-badge {
  font-size: 10.5px; color: var(--tx-2); background: var(--bg-inset);
  border: 1px solid var(--line-soft); padding: 2px 7px; border-radius: 10px;
}
.review-flag {
  font-size: 10.5px; color: var(--yellow); background: var(--yellow-soft);
  border: 1px solid rgba(245, 165, 36, .4); padding: 2px 7px; border-radius: 10px;
}
.rebar {
  margin-left: auto; height: 26px; padding: 0 11px; border-radius: 7px;
  background: var(--purple-soft); border: 1px solid rgba(124, 92, 255, .45);
  color: #BFAEFF; font-size: 11.5px; cursor: pointer;
}
.rebar:disabled { opacity: .6; cursor: default; }

.gate {
  margin-top: 12px; padding: 9px 12px; border-radius: 9px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  display: flex; gap: 10px; flex-wrap: wrap; align-items: center;
}
.gate.bad { border-color: rgba(239, 75, 75, .45); background: var(--red-soft); }
.gate-title { font-size: 11.5px; font-weight: 600; color: var(--tx-1); }
.gate.bad .gate-title { color: var(--red); }
.gate-items { display: flex; gap: 7px; flex-wrap: wrap; }
.gi {
  font-size: 11px; color: var(--tx-2); padding: 2px 8px; border-radius: 6px;
  background: var(--bg-card); border: 1px solid var(--line-soft);
}
.gi i { font-style: normal; color: var(--tx-3); margin-left: 4px; }
.gi.ok { color: var(--green); border-color: rgba(46, 213, 115, .3); }
.gi.no { color: var(--red); border-color: rgba(239, 75, 75, .35); }
.gi.unk { color: var(--tx-3); }

.bars-grid { margin-top: 14px; border: 1px solid var(--line-soft); border-radius: 10px; overflow: hidden; }
.bg-row {
  display: grid; grid-template-columns: 148px 62px 50px 1fr; gap: 10px;
  padding: 10px 12px; border-top: 1px solid var(--line-soft); align-items: start;
}
.bg-row.head {
  border-top: none; background: var(--bg-inset);
  font-size: 10.5px; color: var(--tx-3); letter-spacing: .3px;
}
.bg-name { display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; color: var(--tx-1); }
.bg-name i { font-style: normal; font-size: 10px; color: var(--tx-3); line-height: 1.45; }
.lv {
  display: inline-block; text-align: center; font-size: 10.5px; font-weight: 700;
  padding: 2px 0; border-radius: 5px;
}
.lv-L3 { color: var(--green); background: var(--green-soft); }
.lv-L2 { color: #7FA6FF; background: var(--brand-soft); }
.lv-L1 { color: var(--yellow); background: var(--yellow-soft); }
.lv-L0 { color: var(--red); background: var(--red-soft); }
.lv-NA { color: var(--tx-3); background: var(--bg-inset); }
.bg-w { font-size: 11.5px; color: var(--tx-2); }
.bg-body { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.bg-why { font-size: 11.5px; color: var(--tx-1); }
.bg-anchor { font-size: 10.5px; color: var(--tx-3); line-height: 1.5; }
.bg-ev { display: flex; flex-direction: column; gap: 3px; }
.ev {
  font-size: 11px; color: var(--tx-2); line-height: 1.55;
  padding-left: 8px; border-left: 2px solid var(--line);
}
.ev.lvllm { border-left-color: var(--purple); color: var(--tx-1); }
.bg-foot { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.ev-more {
  background: none; border: none; color: var(--brand);
  font-size: 10.5px; cursor: pointer; padding: 0;
}
.div-tag { font-size: 10px; color: var(--yellow); }

.conf-row { margin-top: 12px; display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.cf {
  display: flex; flex-direction: column; gap: 3px; padding: 9px 11px;
  background: var(--bg-inset); border: 1px solid var(--line-soft); border-radius: 8px;
}
.cf b { font-size: 16px; }
.cf span { font-size: 10px; color: var(--tx-3); }

.flags { margin-top: 10px; display: flex; flex-direction: column; gap: 5px; }
.flag {
  font-size: 10.5px; color: var(--yellow); background: var(--yellow-soft);
  border-left: 2px solid var(--yellow); padding: 4px 8px; border-radius: 0 5px 5px 0;
}
.llm-note {
  margin-top: 10px; font-size: 11px; color: var(--tx-2); line-height: 1.6;
  padding: 8px 10px; background: var(--bg-inset); border-radius: 8px;
}
.llm-note.warn { color: var(--yellow); background: var(--yellow-soft); }

/* 扣分项（V2.11） */
.ded { margin-top: 12px; border: 1px solid var(--line-soft); border-radius: 9px; overflow: hidden; }
.ded.manual { border-style: dashed; }
.ded-head { display: flex; align-items: center; gap: 8px; padding: 8px 11px; background: var(--bg-card-2); }
.ded-title { font-size: 12px; font-weight: 600; color: var(--tx-1); }
.ded-head .dim { font-size: 10.5px; line-height: 1.5; }
.ded-add {
  margin-left: auto; background: transparent; border: 1px solid var(--line);
  color: var(--tx-2); border-radius: 6px; font-size: 11px; padding: 2px 8px; cursor: pointer;
}
.ded-add:hover { color: var(--brand); border-color: var(--brand); }
.ded-row {
  display: grid; grid-template-columns: 96px 56px 1fr; gap: 8px; align-items: start;
  padding: 7px 11px; font-size: 11.5px; line-height: 1.6; border-top: 1px solid var(--line-soft);
}
.ded.manual .ded-row { grid-template-columns: 130px 1fr 22px; }
.ded-lb { color: var(--tx-2); font-weight: 500; }
.ded-lost { color: var(--red); font-variant-numeric: tabular-nums; }
.ded-lost.cap { color: var(--yellow); font-size: 10.5px; }
.ded-rx { color: var(--tx-3); }
.ded-cap { grid-column: 3; color: var(--yellow); font-size: 10.5px; }
.ded-x {
  background: transparent; border: none; color: var(--tx-3); cursor: pointer;
  font-size: 13px; line-height: 1; padding: 0 4px;
}
.ded-x:hover { color: var(--red); }
.ded .small { padding: 7px 11px; font-size: 11px; line-height: 1.6; }
.legend { margin-top: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.legend .lv { width: 74px; }
.dims-empty { margin-top: 10px; font-size: 12px; color: var(--tx-3); line-height: 1.7; }

.info-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px 16px; }
.info-grid .k { display: block; font-size: 11px; color: var(--tx-3); margin-bottom: 3px; }
.info-grid .v { font-size: 12.5px; }
.skills { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 12px; }
.sk {
  font-size: 10.5px; color: var(--tx-2);
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  padding: 2px 7px; border-radius: 5px;
}

.raw {
  max-height: 260px; overflow-y: auto;
  font-size: 11.5px; line-height: 1.75; color: var(--tx-2);
  white-space: pre-wrap; word-break: break-word;
  font-family: inherit;
  background: var(--bg-inset); border-radius: 9px; padding: 12px;
}

.decide { display: flex; flex-direction: column; gap: 12px; }
.dec-btns { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.dec {
  height: 36px; border-radius: 9px; cursor: pointer;
  background: var(--bg-inset); border: 1px solid var(--line);
  color: var(--tx-2); font-size: 13px;
}
.dec.pass.on { background: var(--green-soft); border-color: rgba(46, 213, 115, .5); color: var(--green); }
.dec.reject.on { background: var(--red-soft); border-color: rgba(239, 75, 75, .5); color: var(--red); }
.confirm { width: 100%; height: 38px; justify-content: center; font-size: 13px; }
.empty { padding: 60px; text-align: center; color: var(--tx-3); }

.sc-s { color: var(--green); }
.sc-a { color: #7FA6FF; }
.sc-b { color: var(--yellow); }
.sc-c { color: var(--red); }

/* 复试提纲 */
.guide-card .card-title { display: flex; align-items: center; gap: 8px; }
.g-ready {
  margin-left: auto; font-size: 11px; padding: 2px 8px; border-radius: 5px;
  border: 1px solid var(--line); color: var(--tx-2); white-space: nowrap;
}
.gr-blocked { color: var(--red); border-color: rgba(239, 75, 75, .45); background: var(--red-soft); }
.gr-caution { color: var(--yellow); border-color: rgba(245, 165, 36, .4); background: var(--yellow-soft); }
.gr-clear { color: var(--green); border-color: rgba(46, 213, 115, .45); background: var(--green-soft); }
.g-copy {
  font-size: 11px; color: var(--tx-2); background: transparent;
  border: 1px solid var(--line); border-radius: 5px; padding: 3px 9px; cursor: pointer;
}
.g-copy:hover { color: var(--brand); border-color: var(--brand); }
.g-head { margin-top: 10px; font-size: 12px; color: var(--tx-2); line-height: 1.7; }
.g-minor { margin-top: 4px; font-size: 11px; color: var(--tx-3); line-height: 1.6; }
.g-block { margin-top: 16px; }
.g-label {
  display: flex; align-items: center; gap: 7px; margin-bottom: 8px;
  font-size: 12px; font-weight: 600; color: var(--tx-1);
}
.g-n {
  font-size: 10.5px; color: var(--tx-3); background: var(--bg-inset);
  border-radius: 4px; padding: 1px 6px;
}
.g-doubt {
  display: flex; gap: 9px; padding: 9px 10px; margin-bottom: 6px;
  background: var(--bg-inset); border-radius: 8px;
}
.g-sev {
  flex: none; width: 20px; height: 20px; line-height: 20px; text-align: center;
  border-radius: 5px; font-size: 10.5px; font-weight: 600;
}
.sev-high { color: var(--red); background: var(--red-soft); }
.sev-mid { color: var(--yellow); background: var(--yellow-soft); }
.sev-low { color: var(--tx-2); background: var(--bg-card-2); }
.g-dbody { min-width: 0; }
.g-dtitle { font-size: 12px; color: var(--tx-1); line-height: 1.6; }
.g-ddetail { margin-top: 3px; font-size: 11px; color: var(--tx-3); line-height: 1.65; }
.g-q { display: flex; gap: 9px; margin-bottom: 10px; }
.g-qn {
  flex: none; width: 20px; height: 20px; line-height: 20px; text-align: center;
  border-radius: 50%; font-size: 10.5px; color: var(--brand); background: var(--brand-soft);
}
.g-qtext { font-size: 12px; color: var(--tx-1); line-height: 1.7; }
.g-listen { margin-top: 3px; font-size: 11px; color: var(--tx-3); line-height: 1.6; }
.g-ver {
  display: flex; gap: 9px; padding: 8px 10px; margin-bottom: 6px;
  border: 1px solid var(--line-soft); border-radius: 8px;
}
.g-vbadge {
  flex: none; height: 18px; line-height: 14px; padding: 2px 6px; border-radius: 4px;
  font-size: 10px; color: var(--tx-2); background: var(--bg-card-2);
}
.vb-block { color: var(--red); background: var(--red-soft); }
.g-vitem { font-size: 12px; color: var(--tx-1); }
.g-vhow { margin-top: 3px; font-size: 11px; color: var(--tx-3); line-height: 1.65; }
.g-clear { margin-top: 10px; font-size: 12px; color: var(--green); }
.g-null { margin-top: 10px; font-size: 12px; color: var(--tx-3); }
.g-hint { font-size: 10.5px; font-weight: 400; color: var(--tx-3); margin-left: 2px; }

/* 关键面试点 */
.g-kp {
  padding: 10px 11px; margin-bottom: 8px; border-radius: 9px;
  background: var(--bg-inset); border-left: 3px solid var(--brand);
}
.g-kp.kp-gap { border-left-color: var(--yellow); }
.kp-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.kp-kind {
  flex: none; font-size: 10px; padding: 1px 7px; border-radius: 4px;
  color: var(--brand); background: var(--brand-soft);
}
.kk-gap { color: var(--yellow); background: var(--yellow-soft); }
.kk-achievement { color: var(--green); background: var(--green-soft); }
.kk-project { color: #7FA6FF; background: rgba(127, 166, 255, .14); }
.kk-soft { color: var(--tx-2); background: var(--bg-card-2); }
.kk-bonus { color: var(--tx-2); background: var(--bg-card-2); }
.kp-title { font-size: 12.5px; font-weight: 600; color: var(--tx-1); line-height: 1.55; }
.kp-basis { margin-top: 7px; display: flex; flex-direction: column; gap: 4px; }
.kb-row { display: flex; gap: 7px; align-items: flex-start; }
.kb-tag {
  flex: none; font-size: 10px; padding: 1px 6px; border-radius: 4px; margin-top: 1px;
  color: var(--tx-3); background: var(--bg-card-2);
}
.kb-r { color: #7FA6FF; background: rgba(127, 166, 255, .14); }
.kb-txt { font-size: 11.5px; color: var(--tx-2); line-height: 1.65; }
.kb-miss { color: var(--yellow); }
.kp-ask { margin-top: 8px; font-size: 12px; color: var(--tx-1); line-height: 1.7; }
.kp-q {
  display: inline-block; font-size: 10px; color: var(--brand); background: var(--brand-soft);
  border-radius: 4px; padding: 1px 6px; margin-right: 7px;
}
.kp-probe { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.kp-pt { font-size: 10.5px; color: var(--tx-3); }
.pp {
  font-size: 10.5px; color: var(--tx-2); background: var(--bg-card-2);
  border-radius: 10px; padding: 2px 8px; line-height: 1.5;
}
.kp-std {
  margin-top: 7px; padding-top: 7px; border-top: 1px dashed var(--line-soft);
  display: flex; flex-direction: column; gap: 3px;
}
.kp-std .ok { font-size: 11px; color: var(--green); line-height: 1.6; }
.kp-std .no { font-size: 11px; color: var(--red); line-height: 1.6; }
</style>
