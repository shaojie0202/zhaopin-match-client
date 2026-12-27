<template>
  <div class="page fade-up">
    <div class="main-col">
      <!-- 批量上传 -->
      <section class="card">
        <div class="card-title"><span class="dot"></span>批量上传解析</div>
        <div class="up-row">
          <div class="up-field">
            <label>来源渠道</label>
            <el-select v-model="channel" size="small" style="width: 150px">
              <el-option v-for="c in channels" :key="c" :label="c" :value="c" />
            </el-select>
          </div>
          <div class="up-field">
            <label>关联岗位</label>
            <el-select v-model="jdId" size="small" clearable placeholder="不指定" style="width: 180px">
              <el-option v-for="j in jds" :key="j.id" :label="j.title" :value="j.id" />
            </el-select>
          </div>
          <label class="btn btn-primary upload-btn">
            {{ uploading ? '上传中…' : '选择文件' }}
            <input type="file" multiple accept=".pdf,.docx" hidden @change="onFile" />
          </label>
        </div>
        <div class="up-tip">
          支持 PDF / Word（扫描版自动 OCR），可多选，单个 ≤20MB。
          上传后先筛重（姓名 / 电话 / 邮箱任一项一致即列为疑似重复），交人工确认；
          确认后进入所选岗位暂存库，再由人工触发 AI 筛选并分级入库。
        </div>
      </section>

      <!-- 工具行 -->
      <div class="tools-row">
        <button class="btn btn-sm" :disabled="reparsing" @click="reparse">
          {{ reparsing ? '正在重新评估…' : '重新评估' }}
        </button>
        <span class="dim">把历史简历按当前 AI 标准重跑一遍，补齐行业/薪资/地点等字段</span>
      </div>
      <div class="tools-row">
        <button class="btn btn-sm" :disabled="detecting" @click="detectSources">
          {{ detecting ? '正在识别…' : '识别来源' }}
        </button>
        <span class="dim">按文件名与页眉痕迹自动判定简历来自哪个招聘网站，人工指定过的不会被覆盖</span>
      </div>

      <!-- 流程说明 -->
      <section class="card rule-card">
        <div class="card-title"><span class="dot"></span>入库流程（人工闸门）</div>
        <div class="rule-list">
          <div class="rule"><span class="pill pill-b">1 筛重</span> 姓名 / 电话 / 邮箱任一项一致即疑似重复，逐字段比对后交人工</div>
          <div class="rule"><span class="pill pill-a">2 暂存</span> 人工保留份进入所选岗位暂存库，重复份只标记不删除</div>
          <div class="rule"><span class="pill pill-s">3 筛选</span> 人工点「AI 筛选」后按 BARS 判档：S/A 进候选人库、B 进人才库、C 进甄别库</div>
          <div class="rule"><span class="pill pill-purple">4 匹配</span> 在「简历匹配」里对岗位发起匹配，≥60 分的自动归集到该职位并按等级同步入库</div>
        </div>
      </section>

      <!-- 简历列表 -->
      <section class="card">
        <div class="card-title">
          <span class="dot"></span>简历列表
          <span class="dim">共 {{ total }} 份</span>
          <button
            v-if="selected.length" class="btn btn-sm btn-danger" style="margin-left: 8px"
            @click="removeSelected"
          >删除选中（{{ selected.length }}）</button>
          <el-input
            v-model="keyword" size="small" placeholder="按姓名 / 技能筛选"
            clearable style="width: 200px; margin-left: auto"
          />
        </div>
        <el-table
          :data="filtered" style="width: 100%"
          @row-click="openReview" @selection-change="onSelect"
        >
          <el-table-column type="selection" width="42" />
          <el-table-column prop="name" label="姓名" width="96" />
          <el-table-column label="分数" width="60">
            <template #default="{ row }">
              <b :class="scoreCls(row.match_score)">{{ row.match_score ?? '—' }}</b>
            </template>
          </el-table-column>
          <el-table-column label="等级" width="66">
            <template #default="{ row }">
              <span class="pill" :class="pillCls(row.grade)">{{ row.grade || '未评估' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="BARS 档位" width="118">
            <template #default="{ row }">
              <el-tooltip v-if="row.bars_levels" placement="top"
                :content="`硬性 / 技能 / 行业 / 稳定 / 薪资地点；置信度 ${row.bars_confidence ?? '-'}${row.bars_engine ? ' · 引擎 ' + row.bars_engine : ''}`">
                <span class="bars-levels">{{ row.bars_levels }}</span>
              </el-tooltip>
              <span v-else class="dim">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="stage" label="阶段" width="86" />
          <el-table-column label="库归属" width="96">
            <template #default="{ row }">
              <span class="lib-tag" :class="libCls(row.library)">{{ row.library || '待筛重' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="所属岗位" min-width="110">
            <template #default="{ row }">
              <span v-if="row.jd_title" class="jd-tag">{{ row.jd_title }}</span>
              <span v-else class="dim">未归集</span>
            </template>
          </el-table-column>
          <el-table-column prop="education" label="学历" width="62" />
          <el-table-column prop="experience_years" label="年限" width="58" />
          <el-table-column label="技能" min-width="140">
            <template #default="{ row }">
              <span v-for="s in (row.skills || []).slice(0, 2)" :key="s" class="sk">{{ s }}</span>
              <span v-if="!(row.skills || []).length" class="dim">—</span>
            </template>
          </el-table-column>
          <el-table-column label="来源" width="126">
            <template #default="{ row }">
              <el-tooltip
                placement="top"
                :content="tipOf(row)"
                :show-after="300"
              >
                <span class="src-cell" @click.stop="openSource(row)">
                  <span class="src-name" :class="srcCls(row)">{{ row.source_channel || '未标注' }}</span>
                  <span class="src-flag" :class="srcCls(row)">{{ srcLabel(row) }}</span>
                </span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="122">
            <template #default="{ row }">
              <button class="btn btn-sm" @click.stop="$router.push(`/review/${row.id}`)">评审</button>
              <button class="btn btn-sm btn-danger" @click.stop="removeOne(row)">删除</button>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </div>

    <!-- 右侧栏 -->
    <aside class="side-col">
      <section class="card">
        <div class="card-title"><span class="dot"></span>各库分布</div>
        <div v-for="l in libList" :key="l.name" class="flow-row">
          <span class="lib-tag" :class="libCls(l.name)">{{ l.name }}</span>
          <span class="fr-label"></span><b>{{ l.count }}</b>
        </div>
        <div class="side-note">
          待筛重的简历需在筛重工作台人工确认；确认后才会进入岗位暂存库。
        </div>
        <button class="btn" style="width: 100%; margin-top: 10px" @click="$router.push('/dedupe')">去处理待筛重简历</button>
      </section>

      <section class="card">
        <div class="card-title"><span class="dot"></span>待分配岗位</div>
        <p class="side-note" style="margin-bottom: 10px">
          {{ dist.unassigned }} 份简历尚未关联岗位。筛重处理时需补选岗位才能放行。
        </p>
        <button class="btn" style="width: 100%" @click="$router.push('/positions')">+ 新建职位</button>
      </section>
    </aside>

    <!-- 人工指定来源 -->
    <el-dialog v-model="srcEdit.visible" title="指定简历来源" width="420px">
      <p class="dlg-tip" v-if="srcEdit.row">
        {{ srcEdit.row.name || srcEdit.row.file_name }}
        <span class="dim">· 原来源：{{ srcEdit.row.source_channel || '未标注' }}</span>
      </p>
      <p class="dlg-evi" v-if="srcEdit.row?.source_evidence">
        识别依据：{{ srcEdit.row.source_evidence }}
      </p>
      <p class="dlg-evi" v-else>未从文件名或页眉中识别到来源痕迹，请手动选择。</p>
      <el-select v-model="srcEdit.value" size="default" style="width: 100%" placeholder="选择来源">
        <el-option v-for="c in channels.filter(x => x !== '自动识别')" :key="c" :label="c" :value="c" />
      </el-select>
      <p class="dlg-tip dim" style="margin-top: 10px">
        保存后该简历来源被锁定，之后批量识别不会覆盖。
      </p>
      <template #footer>
        <button class="btn btn-sm" @click="srcEdit.visible = false">取消</button>
        <button class="btn btn-sm btn-primary" style="margin-left: 8px" @click="saveSource">保存</button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import { resumeApi, stagingApi } from '../api'

const router = useRouter()
const channel = ref('自动识别')
const channels = [
  '自动识别', '智联招聘', 'BOSS直聘', '猎聘', '前程无忧', '58同城',
  '拉勾', '脉脉', '实习僧', '应届生求职网', '内推', '校招', '猎头', '自投', '批量导入',
]
const detecting = ref(false)
const srcEdit = ref({ visible: false, row: null, value: '' })
const jdId = ref(null)
const jds = ref([])
const uploading = ref(false)
const reparsing = ref(false)
const items = ref([])
const total = ref(0)
const keyword = ref('')
const selected = ref([])
const dist = ref({ s_a: 0, b: 0, c: 0, total: 0, unassigned: 0 })
const libCounts = ref({})

const libList = computed(() => Object.entries(libCounts.value).map(([name, count]) => ({ name, count })))

function libCls(name) {
  return {
    '待筛重': 'pill-b',
    '暂存库': 'pill-a',
    '候选人库': 'pill-s',
    '人才库': 'pill-a',
    '甄别库': 'pill-c',
    '重复丢弃': 'pill-c',
  }[name] || ''
}

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  if (!k) return items.value
  return items.value.filter(
    (r) => (r.name || '').toLowerCase().includes(k)
      || (r.skills || []).some((s) => String(s).toLowerCase().includes(k))
  )
})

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

async function load() {
  const [r1, r2, r3, r4] = await Promise.all([
    axios.get('/api/v1/resumes', { params: { page: 1, page_size: 100 } }),
    axios.get('/api/v1/distribute'),
    axios.get('/api/v1/jds'),
    stagingApi.libraryCounts(),
  ])
  items.value = r1.data.data.items || []
  total.value = r1.data.data.total || 0
  dist.value = r2.data.data
  jds.value = r3.data.data || []
  libCounts.value = r4.data.counts || {}
}

// ---- 删除简历（单条 / 批量）----
function openReview(row, column) {
  // 勾选复选框时不要顺手跳进评审页
  if (column && column.type === 'selection') return
  router.push(`/review/${row.id}`)
}

function onSelect(rows) {
  selected.value = rows || []
}

function nameList(rows) {
  const names = rows.map(r => r.name || `#${r.id}`)
  return names.length > 6 ? `${names.slice(0, 6).join('、')} 等 ${names.length} 份` : names.join('、')
}

async function doDelete(rows) {
  if (!rows.length) return
  const ids = rows.map(r => r.id)
  // 先预检：有面试安排的简历不再直接拒删，改为在确认框里讲清「会连带删掉哪几场面试」
  let preview = { deletable: ids, blocked: [], interview_total: 0 }
  try {
    preview = (await resumeApi.deletePreview(ids)).data || preview
  } catch { /* 预检失败就交给后端再挡一次 */ }

  const deletable = preview.deletable || []
  const blocked = preview.blocked || []
  const all = [...deletable, ...blocked.map(b => b.id)]
  if (!all.length) {
    ElMessage.warning(preview.missing?.length ? '这些简历已不存在' : '没有可删除的简历')
    return
  }
  const needForce = blocked.length > 0

  let tip = `将删除 ${all.length} 份简历（${nameList(rows.filter(r => all.includes(r.id)))}）。`
    + '同时清除简历原件、匹配结果与去重记录，删除后无法恢复。'
  if (needForce) {
    const detail = blocked.map((b) => {
      const ivs = (b.interviews || []).map(i => `${i.scheduled_at} ${i.round}`).join('、')
      return ivs ? `${b.name}（${ivs}）` : b.name
    }).join('；')
    tip += `其中 ${blocked.length} 份已有面试安排，会连带删除 ${preview.interview_total || 0} 条面试记录：${detail}。`
  }

  try {
    await ElMessageBox.confirm(tip, needForce ? '确认删除（含面试记录）' : '确认删除简历', {
      confirmButtonText: needForce ? '一并删除' : '确认删除',
      cancelButtonText: '取消',
      confirmButtonClass: 'el-button--danger',
      type: 'warning',
    })
  } catch { return }

  try {
    const res = await resumeApi.batchDelete(all, needForce)
    ElMessage.success(res.data?.message || `已删除 ${all.length} 份简历`)
    selected.value = []
    await load()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || e?.response?.data?.message || '删除失败')
  }
}

function removeOne(row) { doDelete([row]) }
function removeSelected() { doDelete(selected.value) }

async function onFile(e) {
  const files = Array.from(e.target.files || [])
  if (!files.length) return
  const fd = new FormData()
  files.forEach((f) => fd.append('files', f))
  fd.append('source_channel', channel.value)
  if (jdId.value) fd.append('jd_id', jdId.value)
  uploading.value = true
  try {
    const resp = await axios.post('/api/v1/resumes/import', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    const taskId = resp.data?.data?.task_id
    ElMessage.success(`已提交 ${files.length} 份简历，正在解析入库…`)
    if (taskId) watchImport(taskId)
    else setTimeout(load, 8000)
  } catch (err) {
    ElMessage.error(err?.response?.data?.message || '上传失败')
  } finally {
    uploading.value = false
    e.target.value = ''
  }
}

/** 跟踪导入任务：结束后说清楚"导入几份、跳过几份、检出几处重复" */
function watchImport(taskId) {
  const timer = setInterval(async () => {
    try {
      const r = await axios.get(`/api/v1/tasks/${taskId}`)
      const t = r.data?.data
      if (!t) return
      if (t.status === 'completed') {
        clearInterval(timer)
        const res = t.result || {}
        const skipped = res.skipped || 0
        ElMessage.success({
          message: (res.message || `导入 ${res.imported || 0} 份`)
            + (skipped ? `（跳过 ${skipped} 份已入库的同一文件）` : '')
            + '，入库后先筛重，可在「简历筛重」查看待处理组',
          duration: 6000,
        })
        load()
      } else if (t.status === 'failed') {
        clearInterval(timer)
        ElMessage.error(t.error || '导入任务中断，可重新导入未完成的部分')
        load()
      }
    } catch (e) {
      clearInterval(timer)
    }
  }, 1500)
}

async function reparse() {
  reparsing.value = true
  try {
    await axios.post('/api/v1/resumes/reparse')
    ElMessage.success('重新评估任务已提交，完成后会自动出现在列表里')
    setTimeout(load, 6000)
  } catch (err) {
    ElMessage.error('提交失败')
  } finally {
    reparsing.value = false
  }
}

async function detectSources() {
  detecting.value = true
  try {
    const r = await axios.post('/api/v1/resumes/sources/detect', { overwrite: true })
    const d = r.data.data
    const dist = (d.dist || []).map(x => `${x.channel} ${x.count}`).join('、')
    ElMessage.success({
      message: `识别 ${d.scanned} 份，更新 ${d.changed} 份；分布：${dist}`
        + (d.unidentified ? `；${d.unidentified} 份无痕迹需人工指定` : ''),
      duration: 6000,
    })
    await load()
  } catch (err) {
    ElMessage.error(err?.response?.data?.message || '识别失败')
  } finally {
    detecting.value = false
  }
}

function openSource(row) {
  srcEdit.value = { visible: true, row, value: row.source_channel || '自动识别' }
}

async function saveSource() {
  const { row, value } = srcEdit.value
  if (!row || !value) return
  try {
    await axios.patch(`/api/v1/resumes/${row.id}/source`, { channel: value })
    ElMessage.success('来源已更新，并锁定不再被自动识别覆盖')
    srcEdit.value.visible = false
    await load()
  } catch (err) {
    ElMessage.error(err?.response?.data?.message || '保存失败')
  }
}

function srcCls(row) {
  if (!row.source_channel || row.source_channel === '未标注') return 'src-none'
  return row.source_locked ? 'src-manual' : 'src-auto'
}

function srcLabel(row) {
  if (row.source_locked) return '人工'
  if (row.source_confidence >= 60) return '自动'
  return '待定'
}

function tipOf(row) {
  const base = row.source_evidence || '未识别到来源痕迹，点击可手动指定'
  if (row.source_locked) return base + '（人工指定，已锁定）'
  return row.source_confidence ? `${base}（置信度 ${row.source_confidence}）` : base
}

onMounted(load)
</script>

<style scoped>
.page { display: grid; grid-template-columns: 1fr 246px; gap: 14px; align-items: start; }
.main-col { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.side-col { display: flex; flex-direction: column; gap: 12px; }

.up-row { display: flex; align-items: flex-end; gap: 14px; flex-wrap: wrap; }
.up-field label { display: block; font-size: 11px; color: var(--tx-3); margin-bottom: 5px; }
.upload-btn { height: 32px; display: inline-flex; align-items: center; }
.up-tip { margin-top: 12px; font-size: 11.5px; color: var(--tx-3); line-height: 1.7; }

.tools-row { display: flex; align-items: center; gap: 10px; }

.rule-list { display: flex; flex-direction: column; gap: 9px; }
.rule { display: flex; align-items: center; gap: 9px; font-size: 12px; color: var(--tx-2); }

.flow-row {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 0; border-bottom: 1px solid var(--line-soft);
  font-size: 12px;
}
.flow-row:last-of-type { border-bottom: none; }
.fr-label { color: var(--tx-2); }
.flow-row b { margin-left: auto; font-size: 14px; }
.side-note { font-size: 11px; color: var(--tx-3); line-height: 1.7; margin-top: 10px; }

.sk {
  font-size: 10px; color: var(--tx-2);
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  padding: 1px 6px; border-radius: 4px; margin-right: 4px;
}
.jd-tag {
  font-size: 10.5px; color: #9CBCFF;
  background: rgba(74, 124, 255, .12);
  border: 1px solid rgba(74, 124, 255, .28);
  padding: 1px 7px; border-radius: 4px;
}
.sc-s { color: var(--green); }
.sc-a { color: #7FA6FF; }
.sc-b { color: var(--yellow); }
.sc-c { color: var(--red); }
.lib-tag {
  font-size: 10.5px; padding: 1px 7px; border-radius: 4px; white-space: nowrap;
  color: var(--tx-2); background: var(--bg-inset); border: 1px solid var(--line-soft);
}
.bars-levels {
  font-size: 10.5px; color: var(--tx-2); white-space: nowrap;
  font-variant-numeric: tabular-nums; cursor: default;
}
.src-cell { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; white-space: nowrap; }
.src-name { font-size: 12px; white-space: nowrap; }
.src-flag {
  font-size: 9.5px; padding: 0 4px; border-radius: 3px;
  border: 1px solid currentColor; opacity: .75; white-space: nowrap;
}
.src-auto { color: #7FA6FF; }
.src-manual { color: var(--green); }
.src-none { color: var(--tx-3); }
.dlg-tip { font-size: 12.5px; color: var(--tx-1); margin-bottom: 6px; }
.dlg-evi {
  font-size: 11.5px; color: var(--tx-3); line-height: 1.7;
  background: var(--bg-inset); border-radius: 6px; padding: 8px 10px; margin-bottom: 10px;
}
</style>

<style scoped>
/* 删除按钮：破坏性操作用红色，避免和「评审」混在一起误点 */
.btn-danger { color: var(--red); }
.btn-danger:hover { border-color: var(--red); background: var(--red-soft); }
</style>
