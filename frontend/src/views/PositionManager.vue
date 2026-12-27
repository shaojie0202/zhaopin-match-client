<template>
  <div class="page fade-up">
    <div class="head-row">
      <div class="dim">
        共 {{ jds.length }} 个职位 · 匹配达 60 分（B 级起）的简历会自动归集到对应职位
      </div>
      <button class="btn btn-primary btn-sm" @click="openCreate">+ 新建职位</button>
    </div>

    <div v-if="!jds.length" class="empty-card">还没有职位，点击右上角「新建职位」开始</div>

    <div class="jd-grid">
      <div class="jd-card" v-for="j in jds" :key="j.id" @click="openDetail(j)">
        <div class="jd-top">
          <h4>{{ j.title }}</h4>
          <span class="pill">{{ j.headcount || 1 }} 人</span>
        </div>
        <div class="jd-tags" v-if="(j.tags || []).length">
          <span v-for="t in j.tags" :key="t" class="sk">{{ t }}</span>
        </div>
        <p class="jd-desc">{{ (j.text || '').slice(0, 68) }}{{ (j.text || '').length > 68 ? '…' : '' }}</p>
        <div class="jd-weights">
          <span>硬性 {{ j.weight_hard }}%</span>
          <span>技能 {{ j.weight_skill }}%</span>
          <span>行业 {{ j.weight_industry }}%</span>
          <span>稳定 {{ j.weight_stability }}%</span>
          <span>薪资地点 {{ j.weight_salary_location }}%</span>
        </div>
        <div class="jd-cond">
          <span v-if="j.min_education">学历 ≥ {{ j.min_education }}</span>
          <span v-if="j.min_years">年限 ≥ {{ j.min_years }} 年</span>
          <span v-if="j.target_industry">行业 {{ j.target_industry }}</span>
          <span v-if="j.work_location">地点 {{ j.work_location }}</span>
          <span v-if="!j.min_education && !j.min_years && !j.target_industry" class="dim">未设硬性条件</span>
        </div>
        <div class="jd-foot" @click.stop>
          <span class="cand-count" @click="openDetail(j)">
            候选人 <b>{{ j.candidate_count || 0 }}</b>
          </span>
          <span class="stage-count" :title="`暂存库 ${stagingOf(j.id)} 份`">暂存 <b>{{ stagingOf(j.id) }}</b></span>
          <button class="btn btn-sm" @click="openEdit(j)">编辑</button>
          <button class="btn btn-sm" title="本岗位的面试题库：题目 + 参考答案 + 评分标准" @click="openBank(j)">题库</button>
          <button
            class="btn btn-sm"
            :disabled="!!matchingOf(j.id)"
            title="用简历库里的全部简历与本岗位做匹配，60 分及以上的自动归集到本岗位"
            @click="runLibraryMatch(j)"
          >
            {{ matchingOf(j.id) ? `匹配中 ${matchingOf(j.id).progress || 0}%` : '匹配简历库' }}
          </button>
          <button
            class="btn btn-sm btn-primary"
            :disabled="!!runningOf(j.id) || !stagingOf(j.id)"
            @click="runMatch(j)"
          >
            {{ runningOf(j.id) ? `筛选中 ${runningOf(j.id).progress || 0}%` : 'AI 筛选暂存库' }}
          </button>
          <button class="btn btn-sm" @click="remove(j)">删除</button>
        </div>
      </div>
    </div>

    <!-- 编辑对话框 -->
    <el-dialog v-model="dialog" :title="form.id ? '编辑职位' : '新建职位'" width="680px" top="6vh">
      <div class="form">
        <div class="fr">
          <label>职位名称 *</label>
          <div class="title-row">
            <el-input v-model="form.title" placeholder="如 Python 后端工程师" style="flex: 1" />
            <button class="btn btn-sm gen-btn" :disabled="genLoading" @click="generateJD">
              <span v-if="genLoading" class="mini-spin"></span>
              {{ genLoading ? '生成中…' : 'AI 生成 JD' }}
            </button>
          </div>
          <span class="tip">填好名称后点「AI 生成 JD」，自动写出通用的岗位职责与任职要求，可再修改</span>
        </div>
        <div class="fr">
          <label>JD 正文 *</label>
          <el-input v-model="form.text" type="textarea" :rows="7" placeholder="岗位职责与要求" />
        </div>
        <div class="fr2">
          <div class="fr">
            <label>需求人数</label>
            <el-input-number v-model="form.headcount" :min="1" :max="99" style="width: 100%" />
          </div>
          <div class="fr">
            <label>标签（逗号分隔）</label>
            <el-input v-model="form.tagsText" placeholder="技术, 后端" />
          </div>
        </div>

        <div class="sec-title">五维权重</div>
        <div class="w-row" v-for="w in weightDefs" :key="w.key">
          <span class="w-label">{{ w.label }}</span>
          <el-slider v-model="form[w.key]" :max="100" :step="5" show-stops style="flex: 1; margin: 0 14px" />
          <span class="w-val">{{ form[w.key] }}%</span>
        </div>

        <div class="sec-title">硬性条件（不填则该维度不计分）</div>
        <div class="fr2">
          <div class="fr">
            <label>最低学历</label>
            <el-select v-model="form.min_education" clearable placeholder="不限" style="width: 100%">
              <el-option v-for="e in ['大专', '本科', '硕士', '博士']" :key="e" :label="e" :value="e" />
            </el-select>
          </div>
          <div class="fr">
            <label>最低年限</label>
            <el-input-number v-model="form.min_years" :min="0" :max="30" style="width: 100%" />
          </div>
        </div>
        <div class="fr2">
          <div class="fr">
            <label>要求专业</label>
            <el-input v-model="form.required_major" placeholder="如 计算机" />
          </div>
          <div class="fr">
            <label>要求证书（逗号分隔）</label>
            <el-input v-model="form.certText" placeholder="如 PMP" />
          </div>
        </div>
        <div class="fr2">
          <div class="fr">
            <label>目标行业</label>
            <el-input v-model="form.target_industry" placeholder="如 互联网" />
          </div>
          <div class="fr">
            <label>工作地点</label>
            <el-input v-model="form.work_location" placeholder="如 南阳" />
          </div>
        </div>
        <div class="fr">
          <label>薪资范围</label>
          <el-input v-model="form.salary_range" placeholder="如 15-25K" />
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="dialog = false">取消</button>
        <button class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存' }}</button>
      </template>
    </el-dialog>

    <!-- 职位详情：候选人归集 + 本岗位匹配 -->
    <el-drawer v-model="drawer" :title="current.title || '职位详情'" size="560px" :with-header="true">
      <div v-if="current.id" class="drawer-body">
        <div class="d-sec">
          <div class="d-sec-head">
            <span class="d-sec-title">岗位 JD</span>
            <span class="dim">需求 {{ current.headcount || 1 }} 人</span>
          </div>
          <pre class="jd-full">{{ current.text }}</pre>
        </div>

        <div class="d-sec">
          <div class="d-sec-head">
            <span class="d-sec-title">岗位暂存库与 AI 筛选</span>
            <span class="dim">暂存 {{ stagingOf(current.id) }} 份</span>
          </div>
          <div class="d-note">
            人工筛重放行的简历按岗位进入暂存库。点「AI 筛选」后按本岗位 JD 五维打分，
            S/A 进候选人库、B 进人才库、C 进甄别库。后台运行，切页面不中断。
          </div>
          <div v-if="drawerTask" class="d-progress">
            <el-progress :percentage="drawerTask.progress || 0" :stroke-width="6" />
            <div class="d-progress-tx">
              {{ drawerTask.message || '筛选中…' }} · 可在后台运行，切换到其他页面不会中断
            </div>
          </div>
          <div class="d-actions">
            <button class="btn btn-primary btn-sm" :disabled="!!drawerTask || !stagingOf(current.id)" @click="runMatch(current)">
              {{ drawerTask ? '筛选中…' : 'AI 筛选本岗位暂存库' }}
            </button>
            <button
              class="btn btn-sm"
              :disabled="!!drawerMatchTask"
              title="用简历库里的全部简历与本岗位做匹配，60 分及以上的自动归集到本岗位"
              @click="runLibraryMatch(current)"
            >
              {{ drawerMatchTask ? `匹配中 ${drawerMatchTask.progress || 0}%` : '匹配简历库' }}
            </button>
            <button class="btn btn-sm" @click="$router.push(`/staging?jd_id=${current.id}`)">打开暂存库</button>
            <button class="btn btn-sm" @click="openBank(current)">面试题库</button>
            <button class="btn btn-sm" @click="openEdit(current)">编辑职位</button>
          </div>
        </div>

        <div class="d-sec">
          <div class="d-sec-head">
            <span class="d-sec-title">已归集候选人</span>
            <span class="dim">{{ candidates.length }} 人</span>
          </div>
          <div v-if="!candidates.length" class="d-empty">
            还没有候选人归集到本职位。可以先在「简历匹配」里对本岗位发起匹配（≥60 分自动归集并入库），
            或将简历筛重放行到本岗位暂存库后点「AI 筛选本岗位暂存库」。
          </div>
          <div v-else class="cand-list">
            <div class="cand-row" v-for="c in candidates" :key="c.id" @click="openReview(c.id)">
              <div class="cr-main">
                <span class="cr-name">{{ c.name }}</span>
                <span class="pill" :class="pillCls(c.grade)">{{ c.grade || '未评估' }}</span>
                <span v-if="c.library" class="pill pill-purple">{{ c.library }}</span>
                <span class="cr-stage">{{ c.stage }}</span>
              </div>
              <div class="cr-sub">
                <span>{{ c.education || '—' }} · {{ c.experience_years ?? '—' }}年</span>
                <span v-if="c.industry">· {{ c.industry }}</span>
                <span v-if="c.bars_levels" class="cr-levels" title="BARS 五维档位：硬性/技能/行业/稳定/薪资地点">档位 {{ c.bars_levels }}</span>
                <span v-if="c.bars_confidence != null">· 置信度 {{ c.bars_confidence }}</span>
                <span v-if="c.skills && c.skills.length" class="cr-skills">
                  {{ c.skills.slice(0, 3).join(' / ') }}
                </span>
                <span v-if="c.below_threshold" class="cr-legacy" title="旧规则下全部归集产生的低分挂靠，重新匹配会按 60 分阈值校正">旧规则归集</span>
              </div>
              <span class="cr-score" :class="scoreCls(c.score)">{{ c.score ?? '—' }}</span>
            </div>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import { matchTasks, runningForJd, startScreen, startMatch } from '../store/tasks'
import { stagingApi } from '../api'

const router = useRouter()
const jds = ref([])
const stagingCounts = ref({})
const dialog = ref(false)
const saving = ref(false)
const genLoading = ref(false)
const collectThreshold = ref(60)

// 职位详情抽屉
const drawer = ref(false)
const current = ref({})
const candidates = ref([])

const weightDefs = [
  { key: 'weight_hard', label: '硬性条件' },
  { key: 'weight_skill', label: '技能匹配' },
  { key: 'weight_industry', label: '行业经验' },
  { key: 'weight_stability', label: '工作稳定性' },
  { key: 'weight_salary_location', label: '薪资地点' },
]

function blank() {
  return {
    id: null, title: '', text: '', tagsText: '', certText: '',
    headcount: 1,
    weight_hard: 20, weight_skill: 35, weight_industry: 15,
    weight_stability: 10, weight_salary_location: 20,
    min_education: '', min_years: 0, required_major: '',
    target_industry: '', salary_range: '', work_location: '',
  }
}
const form = ref(blank())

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

// 卡片上的实时筛选进度（来自全局任务中心，切页面不丢）
function runningOf(jdId) {
  return runningForJd(jdId, 'screen_jd')
}
// 「匹配简历库」进度（JD ↔ 简历库匹配）
function matchingOf(jdId) {
  return runningForJd(jdId, 'match_jd')
}
const drawerTask = computed(() => (current.value.id ? runningForJd(current.value.id, 'screen_jd') : null))
const drawerMatchTask = computed(() => (current.value.id ? runningForJd(current.value.id, 'match_jd') : null))
function stagingOf(jdId) {
  return stagingCounts.value[jdId] || 0
}

async function load() {
  const [res, sum] = await Promise.all([
    axios.get('/api/v1/jds'),
    stagingApi.summary(),
  ])
  jds.value = res.data.data || []
  stagingCounts.value = Object.fromEntries(
    (sum.data.positions || []).map(p => [p.jd_id, p.count])
  )
}

async function loadCandidates(jdId) {
  try {
    const res = await axios.get(`/api/v1/jds/${jdId}/candidates`)
    candidates.value = res.data.data.candidates || []
    collectThreshold.value = res.data.data.collect_threshold ?? 60
  } catch (e) {
    candidates.value = []
  }
}

function openCreate() {
  form.value = blank()
  dialog.value = true
}

function openEdit(j) {
  form.value = {
    ...blank(),
    ...j,
    tagsText: (j.tags || []).join(', '),
    certText: (j.required_certificates || []).join(', '),
  }
  drawer.value = false
  dialog.value = true
}

function openDetail(j) {
  current.value = { ...j }
  candidates.value = []
  drawer.value = true
  loadCandidates(j.id)
}

function openReview(id) {
  router.push(`/review/${id}`)
}

// 本岗位的面试题库（V2.11）
function openBank(j) {
  drawer.value = false
  router.push(`/question-bank?jd_id=${j.id}`)
}

// ---------- AI 生成 JD ----------
async function generateJD() {
  const title = (form.value.title || '').trim()
  if (!title) {
    ElMessage.warning('请先填写职位名称')
    return
  }
  if ((form.value.text || '').trim()) {
    try {
      await ElMessageBox.confirm(
        '正文已有内容，AI 生成的草稿会覆盖，是否继续？',
        '覆盖确认',
        { type: 'warning', confirmButtonText: '覆盖生成', cancelButtonText: '取消' },
      )
    } catch (e) {
      return
    }
  }
  genLoading.value = true
  try {
    const res = await axios.post('/api/v1/jds/generate-draft', { title })
    const d = res.data.data || {}
    form.value.text = d.text || form.value.text
    // 只补空字段，不动用户已填的内容
    if (d.tags && d.tags.length && !form.value.tagsText) form.value.tagsText = d.tags.join(', ')
    if (d.min_education && !form.value.min_education) form.value.min_education = d.min_education
    if (d.min_years && !form.value.min_years) form.value.min_years = d.min_years
    if (d.required_major && !form.value.required_major) form.value.required_major = d.required_major
    if (d.target_industry && !form.value.target_industry) form.value.target_industry = d.target_industry
    if (d.salary_range && !form.value.salary_range) form.value.salary_range = d.salary_range
    ElMessage.success('已生成通用 JD，请核对后保存')
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '生成失败，请确认本地大模型已启动')
  } finally {
    genLoading.value = false
  }
}

async function save() {
  if (!form.value.title || !form.value.text) {
    ElMessage.warning('职位名称和 JD 正文必填')
    return
  }
  saving.value = true
  try {
    const payload = {
      ...form.value,
      tags: form.value.tagsText ? form.value.tagsText.split(/[,，]/).map((s) => s.trim()).filter(Boolean) : [],
      required_certificates: form.value.certText ? form.value.certText.split(/[,，]/).map((s) => s.trim()).filter(Boolean) : [],
    }
    delete payload.tagsText
    delete payload.certText
    delete payload.candidate_count
    if (payload.id) {
      await axios.put(`/api/v1/jds/${payload.id}`, payload)
    } else {
      delete payload.id
      await axios.post('/api/v1/jds', payload)
    }
    ElMessage.success('已保存')
    dialog.value = false
    await load()
    if (drawer.value && current.value.id) {
      const fresh = jds.value.find((x) => x.id === current.value.id)
      if (fresh) current.value = { ...fresh }
    }
  } catch (e) {
    ElMessage.error('保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(j) {
  try {
    await ElMessageBox.confirm(`确定删除职位「${j.title}」？`, '确认删除', { type: 'warning' })
  } catch (e) {
    return
  }
  await axios.delete(`/api/v1/jds/${j.id}`)
  ElMessage.success('已删除')
  if (current.value.id === j.id) drawer.value = false
  await load()
}

// ---------- 暂存库 AI 筛选 ----------
async function runMatch(j) {
  if (runningOf(j.id)) {
    ElMessage.info('该岗位正在筛选中')
    return
  }
  if (!stagingOf(j.id)) {
    ElMessage.info({
      message: '该岗位暂存库暂无简历。请先在「简历筛重」把重复组里的保留份转入本岗位暂存库；'
        + '也可以直接点「匹配简历库」，用简历库里的全部简历与本岗位做匹配。',
      duration: 6000,
    })
    return
  }
  try {
    await startScreen(j)
    ElMessage.success('AI 筛选已在后台启动，可继续其它操作，完成后会通知你')
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '无法发起筛选')
  }
}

// ---------- 简历库 ↔ 岗位匹配 ----------
async function runLibraryMatch(j) {
  if (matchingOf(j.id)) {
    ElMessage.info('该岗位正在匹配中')
    return
  }
  try {
    await startMatch(j)
    ElMessage.success('匹配已在后台启动：正在按本岗位 JD 给简历库打分，60 分及以上会自动归集到本岗位')
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '无法发起匹配')
  }
}

// 任务完成（或其它页面有变更）后刷新职位与候选人
function onRefresh() {
  load()
  if (drawer.value && current.value.id) loadCandidates(current.value.id)
}

onMounted(async () => {
  await load()
  window.addEventListener('app:refresh', onRefresh)
})

onUnmounted(() => {
  window.removeEventListener('app:refresh', onRefresh)
})
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 12px; }
.head-row { display: flex; align-items: center; justify-content: space-between; }
.empty-card {
  padding: 40px; text-align: center; color: var(--tx-3);
  border: 1px dashed var(--line); border-radius: var(--radius); font-size: 12.5px;
}
.jd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
.jd-card {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 16px;
  display: flex; flex-direction: column; gap: 9px;
  cursor: pointer; transition: .16s;
}
.jd-card:hover { border-color: #2E3850; transform: translateY(-1px); }
.jd-top { display: flex; align-items: center; justify-content: space-between; }
.jd-top h4 { font-size: 13.5px; font-weight: 600; }
.jd-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.sk {
  font-size: 10px; color: var(--tx-2);
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  padding: 1px 6px; border-radius: 4px;
}
.jd-desc { font-size: 11.5px; color: var(--tx-3); line-height: 1.6; }
.jd-weights { display: flex; flex-wrap: wrap; gap: 8px; font-size: 10.5px; color: #8FA6D8; }
.jd-cond {
  display: flex; flex-wrap: wrap; gap: 10px;
  font-size: 10.5px; color: var(--tx-3);
  padding-top: 8px; border-top: 1px solid var(--line-soft);
}
.jd-foot { display: flex; gap: 7px; margin-top: 4px; align-items: center; }
.cand-count {
  font-size: 11px; color: var(--tx-3); margin-right: auto;
  padding: 2px 7px; border-radius: 5px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
}
.cand-count b { color: var(--tx-1); }
.stage-count {
  font-size: 11px; color: var(--blue, #4a7cff); margin-right: 4px;
  padding: 2px 7px; border-radius: 5px;
  background: rgba(74, 124, 255, .1); border: 1px solid rgba(74, 124, 255, .25);
  white-space: nowrap;
}

.form { display: flex; flex-direction: column; gap: 12px; }
.fr { display: flex; flex-direction: column; gap: 5px; flex: 1; }
.fr label { font-size: 11px; color: var(--tx-3); }
.fr2 { display: flex; gap: 12px; }
.title-row { display: flex; gap: 8px; align-items: center; }
.gen-btn { flex: 0 0 auto; height: 32px; white-space: nowrap; }
.mini-spin {
  width: 10px; height: 10px; border-radius: 50%;
  border: 1.5px solid rgba(156, 188, 255, .3); border-top-color: #9CBCFF;
  animation: sp .8s linear infinite; display: inline-block;
}
@keyframes sp { to { transform: rotate(360deg); } }
.tip { font-size: 10.5px; color: var(--tx-3); line-height: 1.5; }
.sec-title {
  font-size: 12px; font-weight: 600; color: var(--tx-1);
  padding-top: 6px; margin-top: 2px; border-top: 1px solid var(--line-soft);
}
.w-row { display: flex; align-items: center; }
.w-label { font-size: 11.5px; color: var(--tx-2); width: 72px; }
.w-val { font-size: 11.5px; color: var(--tx-1); width: 38px; text-align: right; }

/* drawer */
.drawer-body { display: flex; flex-direction: column; gap: 18px; }
.d-sec {
  background: var(--bg-card); border: 1px solid var(--line-soft);
  border-radius: var(--radius); padding: 13px 14px;
  display: flex; flex-direction: column; gap: 10px;
}
.d-sec-head { display: flex; align-items: center; justify-content: space-between; }
.d-sec-title { font-size: 12.5px; font-weight: 600; color: var(--tx-1); }
.jd-full {
  font-size: 11.5px; color: var(--tx-2); line-height: 1.75;
  white-space: pre-wrap; word-break: break-word;
  max-height: 220px; overflow-y: auto;
  margin: 0; font-family: inherit;
}
.d-note { font-size: 11px; color: var(--tx-3); line-height: 1.6; }
.d-progress { display: flex; flex-direction: column; gap: 5px; }
.d-progress-tx { font-size: 10.5px; color: #8FA6D8; }
.d-actions { display: flex; gap: 8px; }
.d-empty {
  padding: 20px; text-align: center; font-size: 11.5px; color: var(--tx-3);
  border: 1px dashed var(--line-soft); border-radius: 8px; line-height: 1.7;
}
.cand-list { display: flex; flex-direction: column; gap: 6px; }
.cand-row {
  display: grid; grid-template-columns: 1fr auto; gap: 4px 10px;
  padding: 9px 11px; border-radius: 8px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  cursor: pointer; transition: .15s;
}
.cand-row:hover { border-color: #2E3850; }
.cr-main { display: flex; align-items: center; gap: 7px; }
.cr-name { font-size: 12.5px; font-weight: 600; color: var(--tx-1); }
.cr-stage { font-size: 10.5px; color: var(--tx-3); }
.cr-sub {
  grid-column: 1; display: flex; gap: 5px; flex-wrap: wrap;
  font-size: 10.5px; color: var(--tx-3);
}
.cr-skills { color: #8FA6D8; }
.cr-levels { color: #8FA6D8; font-variant-numeric: tabular-nums; }
.cr-legacy {
  color: var(--yellow); font-size: 10px;
  background: var(--yellow-soft); border: 1px solid rgba(245, 165, 36, .25);
  padding: 0 5px; border-radius: 3px;
}
.cr-score {
  grid-row: 1 / span 2; grid-column: 2; align-self: center;
  font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums;
}
.sc-s { color: var(--green); }
.sc-a { color: #7FA6FF; }
.sc-b { color: var(--yellow); }
.sc-c { color: var(--red); }
</style>
