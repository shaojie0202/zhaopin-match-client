<template>
  <div>
    <div class="page-title">简历匹配</div>

    <!-- JD↔简历 匹配 -->
    <div class="card">
      <div class="section-header">
        <h3>岗位 JD ↔ 简历库匹配</h3>
        <span class="section-desc">从简历库中找出最匹配岗位的候选人</span>
      </div>
      <div class="match-controls">
        <el-select v-model="selectedJD" placeholder="选择岗位 JD" style="width: 300px" filterable>
          <el-option v-for="jd in jds" :key="jd.id" :label="jd.title" :value="jd.id" />
        </el-select>
        <el-button type="primary" :icon="Search" :loading="matching" @click="runMatch" :disabled="!selectedJD">
          开始匹配
        </el-button>
        <el-button v-if="matchTaskId" :icon="Download" @click="exportReport">导出报告</el-button>
      </div>

      <div v-if="matching || matchMessage" class="progress-area">
        <el-progress :percentage="matchProgress" />
        <div class="progress-msg">{{ matchMessage }}</div>
      </div>

      <div v-if="results.length" class="results-area">
        <el-alert
          v-if="matchCollected !== null"
          type="info"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          :title="`本次共 ${results.length} 份简历参与匹配，其中 ${matchCollected} 份达到 60 分及以上，已自动归集到该岗位的候选人列表；低于 60 分的仍可在下方查看评分与理由。`"
        />
        <el-table :data="results" stripe style="width: 100%">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div v-if="row.dimensions" class="dim-detail">
                <div class="dim-title">
                  BARS 行为锚定判档 · 总分 {{ row.score }}
                  <span v-if="row.grade" class="pill" :class="pillCls(row.grade)">{{ row.grade }} 级</span>
                  <span v-if="row.level_summary" class="dim-levels">档位 {{ row.level_summary }}</span>
                  <span v-if="row.confidence != null" class="dim-conf">置信度 {{ row.confidence }}</span>
                  <span v-if="row.engine" class="dim-conf">引擎 {{ row.engine }}</span>
                </div>
                <div v-for="(dim, key) in row.dimensions" :key="key" class="dim-row">
                  <span class="dim-name">{{ dim.label }}</span>
                  <el-tag v-if="dim.level" size="small" :type="levelTagType(dim.level)" effect="plain">{{ dim.level }}</el-tag>
                  <span class="dim-weight">权重 {{ dim.weight }}%</span>
                  <el-progress :percentage="dim.score" :stroke-width="6" :color="scoreColor(dim.score)" style="flex:1;max-width:200px" />
                  <span class="dim-score">{{ dim.score }}</span>
                  <el-tag v-if="dim.missing" size="small" type="warning" effect="plain">数据缺失·按中性分</el-tag>
                  <span class="dim-reason">{{ dim.reason }}</span>
                  <ul v-if="dim.evidence && dim.evidence.length" class="dim-evidence">
                    <li v-for="(ev, i) in dim.evidence" :key="i">{{ ev }}</li>
                  </ul>
                </div>
                <div v-if="row.flags && row.flags.length" class="dim-flags">
                  <el-tag v-for="(f, i) in row.flags" :key="i" size="small" type="warning" effect="plain" style="margin-right:4px">{{ f }}</el-tag>
                </div>
              </div>
              <div v-else class="dim-detail">该结果由旧版算法生成，无维度明细。</div>
            </template>
          </el-table-column>
          <el-table-column prop="rank" label="排名" width="70" />
          <el-table-column prop="name" label="姓名" width="90" />
          <el-table-column label="等级" width="70">
            <template #default="{ row }">
              <span v-if="row.grade" class="pill" :class="pillCls(row.grade)">{{ row.grade }}</span>
              <span v-else style="color:#94a3b8">-</span>
            </template>
          </el-table-column>
          <el-table-column label="加权总分" width="130">
            <template #default="{ row }">
              <div class="score-cell">
                <el-progress :percentage="row.score" :color="scoreColor(row.score)" :stroke-width="8" style="width:70px" />
                <span>{{ row.score }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="命中技能" min-width="150">
            <template #default="{ row }">
              <el-tag v-for="s in row.matched_skills.slice(0,3)" :key="s" size="small" type="success" style="margin-right:4px">{{ s }}</el-tag>
              <span v-if="!row.matched_skills.length" style="color:#94a3b8">-</span>
            </template>
          </el-table-column>
          <el-table-column label="行业" width="90">
            <template #default="{ row }"><span>{{ row.industry || '-' }}</span></template>
          </el-table-column>
          <el-table-column label="学历/年限" width="100">
            <template #default="{ row }"><span>{{ row.education || '-' }} / {{ row.experience_years ?? '-' }}年</span></template>
          </el-table-column>
          <el-table-column label="薪资/地点" width="130">
            <template #default="{ row }"><span>{{ row.expected_salary || '-' }} · {{ row.expected_location || '-' }}</span></template>
          </el-table-column>
          <el-table-column label="AI 匹配理由" min-width="260">
            <template #default="{ row }">
              <span class="reason-text">{{ row.reason }}</span>
            </template>
          </el-table-column>
        </el-table>
        <div class="expand-tip">提示：点击每行左侧箭头可展开查看 BARS 档位、五维得分明细与原文证据。</div>
      </div>
      <el-empty v-else-if="!matching" description="选择岗位并开始匹配" />
    </div>

    <!-- 简历↔简历 相似查找 -->
    <div class="card" style="margin-top: 20px">
      <div class="section-header">
        <h3>简历 ↔ 简历相似查找</h3>
        <span class="section-desc">找出与指定简历相似的其他简历</span>
      </div>
      <div class="match-controls">
        <el-select v-model="selectedResume" placeholder="选择源简历" style="width: 300px" filterable>
          <el-option v-for="r in resumes" :key="r.id" :label="`${r.name || r.file_name}`" :value="r.id" />
        </el-select>
        <el-button :icon="Search" @click="runSimilar" :disabled="!selectedResume">查找相似</el-button>
      </div>
      <div v-if="similarResults.length" style="margin-top:16px">
        <el-table :data="similarResults" stripe>
          <el-table-column prop="name" label="姓名" width="120" />
          <el-table-column label="相似度" width="140">
            <template #default="{ row }">
              <el-progress :percentage="row.score" :stroke-width="8" style="width:90px" />
            </template>
          </el-table-column>
          <el-table-column prop="education" label="学历" width="90" />
          <el-table-column prop="experience_years" label="年限" width="80" />
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Search, Download } from '@element-plus/icons-vue'
import { jdApi, resumeApi, matchApi, taskApi, exportApi } from '../api'

const jds = ref([])
const resumes = ref([])
const selectedJD = ref(null)
const selectedResume = ref(null)
const matching = ref(false)
const matchProgress = ref(0)
const matchMessage = ref('')
const matchTaskId = ref(null)
const results = ref([])
const matchCollected = ref(null)
const similarResults = ref([])

function scoreColor(score) {
  if (score >= 80) return '#16a34a'
  if (score >= 60) return '#ea580c'
  return '#94a3b8'
}

/** BARS 档位配色：L3 最好，L0 最差，NA 表示无证据未判档 */
function levelTagType(level) {
  if (level === 'L3') return 'success'
  if (level === 'L2') return 'primary'
  if (level === 'L1') return 'warning'
  if (level === 'L0') return 'danger'
  return 'info'
}

function pillCls(g) {
  return { S: 'pill-s', A: 'pill-a', B: 'pill-b', C: 'pill-c' }[g] || ''
}

async function runMatch() {
  if (!selectedJD.value) {
    ElMessage.warning('请先选择岗位 JD')
    return
  }
  matching.value = true
  results.value = []
  matchProgress.value = 0
  matchMessage.value = '正在创建匹配任务…'
  matchCollected.value = null
  try {
    const res = await matchApi.matchJD(selectedJD.value)
    matchTaskId.value = res.data.task_id
    startPolling()
  } catch (e) {
    matching.value = false
    matchMessage.value = ''
    ElMessage.error(errText(e, '匹配任务创建失败'))
  }
}

/** 轮询任务进度；出错要说人话，不能像以前那样静默停止（用户看到的就是"没反应"） */
function startPolling() {
  const timer = setInterval(async () => {
    try {
      const task = await taskApi.get(matchTaskId.value)
      matchProgress.value = task.data.progress
      matchMessage.value = task.data.message
      if (task.data.status === 'completed' || task.data.status === 'failed') {
        clearInterval(timer)
        matching.value = false
        if (task.data.status === 'failed') {
          ElMessage.error(task.data.error || '匹配失败，可重新发起')
          matchMessage.value = task.data.error || '匹配失败'
        } else {
          const resp = await matchApi.getResults(matchTaskId.value)
          results.value = resp.data.results || []
          matchCollected.value = (task.data.result || {}).collected ?? null
          ElMessage.success(`匹配完成，共 ${results.value.length} 份简历`)
        }
      }
    } catch (e) {
      clearInterval(timer)
      matching.value = false
      matchMessage.value = ''
      ElMessage.error(errText(e, '匹配任务已中断，可重新发起匹配'))
    }
  }, 1500)
}

/** 进入页面时接上上一次匹配（应用重启后任务结果仍在库里，不该凭空消失） */
async function attachExisting() {
  try {
    const res = await taskApi.running('match_jd')
    const list = res.data || []
    if (!list.length) return
    const running = list.filter(t => t.status === 'running' || t.status === 'pending')
    const done = list.filter(t => t.status === 'completed')
    const pick = (running.length ? running : done)
      .sort((a, b) => (b.created_at || 0) - (a.created_at || 0))[0]
    if (!pick) return
    matchTaskId.value = pick.task_id
    matchProgress.value = pick.progress || 0
    matchMessage.value = pick.message || ''
    if (pick.status === 'running' || pick.status === 'pending') {
      matching.value = true
      startPolling()
    } else if (pick.status === 'completed') {
      const resp = await matchApi.getResults(pick.task_id)
      results.value = resp.data.results || []
      matchCollected.value = (pick.result || {}).collected ?? null
      if (pick.params?.jd_id) selectedJD.value = pick.params.jd_id
      matchMessage.value = `已恢复上一次匹配结果（${pick.params?.jd_title || ''}）`
    }
  } catch (e) {
    // 恢复失败不打扰用户，直接按新任务处理
  }
}

/** 把后端错误体（字符串 / FastAPI 校验数组）压成一句人话 */
function errText(e, fallback) {
  const d = e?.response?.data?.detail ?? e?.detail
  if (typeof d === 'string' && d) return d
  if (Array.isArray(d) && d.length) {
    return d.map(x => `${(x.loc || []).slice(1).join('.') || '参数'}：${x.msg || ''}`).join('；')
  }
  return e?.response?.data?.message || e?.message || fallback
}

async function runSimilar() {
  try {
    const res = await matchApi.findSimilar(selectedResume.value)
    similarResults.value = res.data
    ElMessage.success(`找到 ${res.data.length} 份相似简历`)
  } catch (e) {
    // handled
  }
}

async function exportReport() {
  try {
    const res = await exportApi.matching(matchTaskId.value, 'xlsx')
    downloadBlob(res, '匹配报告.xlsx')
  } catch (e) {
    ElMessage.error('导出失败')
  }
}

function downloadBlob(res, filename) {
  const blob = new Blob([res], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(async () => {
  // page_size 上限为 100（与后端 Query(le=100) 保持一致），超出会触发 422
  const [jdRes, resumeRes] = await Promise.all([jdApi.list(), resumeApi.list({ page: 1, page_size: 100 })])
  jds.value = jdRes.data
  resumes.value = resumeRes.data.items
  await attachExisting()
})
</script>

<style scoped>
.section-header { display: flex; align-items: baseline; gap: 12px; margin-bottom: 16px; }
.section-header h3 { font-size: 16px; color: #1e293b; }
.section-desc { font-size: 13px; color: #94a3b8; }
.match-controls { display: flex; gap: 12px; }
.progress-area { margin-top: 20px; }
.progress-msg { font-size: 12px; color: #64748b; margin-top: 8px; }
.results-area { margin-top: 20px; }
.score-cell { display: flex; align-items: center; gap: 8px; font-weight: 600; color: #334155; }
.reason-text { font-size: 12px; color: #475569; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.dim-detail { padding: 12px 20px; background: #f8fafc; }
.dim-title { font-size: 13px; font-weight: 600; color: #1e293b; margin-bottom: 10px; }
.dim-row { display: flex; align-items: center; gap: 12px; padding: 5px 0; flex-wrap: wrap; font-size: 12px; }
.dim-name { font-weight: 600; color: #334155; width: 72px; }
.dim-weight { color: #94a3b8; width: 60px; }
.dim-score { font-weight: 600; color: #334155; width: 36px; }
.dim-reason { color: #64748b; flex-basis: 100%; padding-left: 84px; font-size: 11px; }
.dim-levels, .dim-conf { color: #94a3b8; font-size: 11px; font-weight: 500; }
.dim-evidence {
  flex-basis: 100%; margin: 2px 0 0 84px; padding-left: 16px;
  color: #94a3b8; font-size: 11px; line-height: 1.7;
}
.dim-evidence li { list-style: none; position: relative; }
.dim-evidence li::before {
  content: '·'; position: absolute; left: -12px; color: #cbd5e1;
}
.dim-flags { margin-top: 10px; padding-left: 84px; }
.expand-tip { font-size: 12px; color: #94a3b8; margin-top: 8px; }
</style>
