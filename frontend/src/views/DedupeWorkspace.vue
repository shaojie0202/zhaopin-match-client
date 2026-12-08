<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">简历筛重</div>
        <div class="page-sub">简历进入系统后首先筛重：姓名、电话、邮箱任一项一致即列为疑似重复，比对后交人工处理。系统不会自动删除任何简历。</div>
      </div>
      <div class="head-actions">
        <el-tag type="warning" size="large">待处理 {{ groups.length }} 组</el-tag>
        <el-button :loading="crossing" @click="runCrossCheck">与已入库比对</el-button>
        <el-button :icon="Refresh" :loading="scanning" @click="runScan">补扫历史简历</el-button>
      </div>
    </div>

    <div v-if="loading" class="center-box"><el-skeleton :rows="4" animated /></div>

    <template v-else>
      <el-empty v-if="!groups.length" description="没有待处理的疑似重复简历" />

      <div v-for="group in groups" :key="group.id" class="group-card">
        <div class="group-head">
          <div class="group-title">
            <span class="gid">重复组 #{{ group.id }}</span>
            <el-tag size="small" :type="group.source === 'import' ? 'primary' : 'info'">
              {{ group.source === 'import' ? '入库自动筛重' : '手动扫描' }}
            </el-tag>
            <el-tag size="small" type="warning">{{ group.resumes.length }} 份简历</el-tag>
            <span v-if="matchedFields(group)" class="hit">命中：{{ matchedFields(group) }}</span>
          </div>
          <span class="time">{{ group.created_at }}</span>
        </div>

        <!-- 逐字段比对分析 -->
        <div v-if="group.analysis" class="analysis">
          <div class="analysis-title">比对分析</div>
          <div class="compare-table">
            <div class="compare-row compare-header">
              <span class="cw-name">字段</span>
              <span v-for="item in group.analysis.items" :key="item.resume_id" class="cw-val">
                {{ item.name }}
              </span>
            </div>
            <div v-for="field in compareFields(group)" :key="field" class="compare-row">
              <span class="cw-name">{{ field }}</span>
              <span
                v-for="item in group.analysis.items"
                :key="item.resume_id"
                class="cw-val"
                :class="{ hit: fieldValue(group, item.resume_id, field)?.matched }"
              >
                {{ fieldValue(group, item.resume_id, field)?.value || '—' }}
                <el-tag v-if="fieldValue(group, item.resume_id, field)?.matched" type="danger" size="small" effect="plain">一致</el-tag>
              </span>
            </div>
          </div>
          <div class="analysis-note">
            <div><b>建议：</b>{{ group.analysis.recommend_reason }}</div>
            <div v-if="diffText(group)"><b>差异：</b>{{ diffText(group) }}</div>
          </div>
        </div>

        <!-- 人工选择保留份 -->
        <div class="resume-list">
          <div
            v-for="item in group.resumes"
            :key="item.id"
            class="resume-row"
            :class="{ picked: keepMap[group.id] === item.id }"
            @click="keepMap[group.id] = item.id"
          >
            <el-radio v-model="keepMap[group.id]" :value="item.id" @change="keepMap[group.id] = item.id">
              <span class="rname">{{ item.name }}</span>
            </el-radio>
            <span class="rmeta">{{ item.phone || '—' }} · {{ item.email || '—' }}</span>
            <span class="rmeta">{{ item.education || '学历未知' }} · {{ item.experience_years ?? 0 }} 年</span>
            <el-tag size="small" :type="tagType(item.library)">{{ item.library || '待筛重' }}</el-tag>
            <span v-if="item.jd_title" class="rjd">{{ item.jd_title }}</span>
            <span v-else class="rjd warn">未关联岗位</span>
            <span class="rfile">{{ item.file_name }}</span>
          </div>
        </div>

        <div class="group-foot">
          <div v-if="needsJd(group)" class="jd-pick">
            <span class="required">*</span> 为保留份指定岗位：
            <el-select v-model="jdMap[group.id]" placeholder="选择岗位" filterable style="width: 240px">
              <el-option v-for="p in positions" :key="p.id" :label="p.title" :value="p.id" />
            </el-select>
          </div>
          <el-input
            v-model="noteMap[group.id]"
            placeholder="处理说明（可选）"
            style="width: 220px"
            size="small"
          />
          <el-button
            type="primary"
            :loading="submitting === group.id"
            :disabled="!keepMap[group.id] || (needsJd(group) && !jdMap[group.id])"
            @click="confirm(group)"
          >
            {{ (needsJd(group) && !jdMap[group.id]) ? '请先为保留份指定岗位' : '确认保留并进入岗位暂存库' }}
          </el-button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { dedupeApi, jdApi, taskApi } from '../api'

const loading = ref(true)
const scanning = ref(false)
const crossing = ref(false)
const groups = ref([])
const positions = ref([])
const keepMap = reactive({})
const jdMap = reactive({})
const noteMap = reactive({})
const submitting = ref(null)

async function load() {
  loading.value = true
  try {
    const [g, p] = await Promise.all([dedupeApi.pending(), jdApi.list()])
    groups.value = g.data.groups || []
    positions.value = p.data.items || p.data || []
    for (const group of groups.value) {
      if (!keepMap[group.id]) {
        const rec = group.analysis?.recommend
        const found = group.resumes.find(r => r.id === rec)
        keepMap[group.id] = found?.id || group.resumes[0]?.id
      }
    }
  } finally {
    loading.value = false
  }
}

function compareFields(group) {
  const first = group.analysis?.comparisons?.[0]
  return (first?.fields || []).map(f => f.field)
}

function fieldValue(group, resumeId, field) {
  let matched = false
  for (const c of group.analysis?.comparisons || []) {
    const f = (c.fields || []).find(x => x.field === field)
    if (!f) continue
    if (f.matched) matched = true
    if (c.left_id === resumeId) return { value: f.left, matched }
    if (c.right_id === resumeId) return { value: f.right, matched }
  }
  const item = group.analysis?.items?.find(i => i.resume_id === resumeId)
  const key = field === '姓名' ? 'name' : field === '电话' ? 'phone' : 'email'
  return { value: item?.[key], matched }
}

function matchedFields(group) {
  const set = new Set()
  for (const c of group.analysis?.comparisons || []) {
    for (const f of c.matched_fields || []) set.add(f)
  }
  if (!set.size) {
    for (const r of group.resumes) if (r.match_field) set.add(r.match_field)
  }
  return [...set].join('、')
}

function diffText(group) {
  const parts = []
  for (const c of group.analysis?.comparisons || []) {
    const d = c.differences || []
    if (d.length) parts.push(d.join('；'))
  }
  return [...new Set(parts)].slice(0, 2).join(' | ')
}

function tagType(library) {
  if (library === '重复丢弃') return 'info'
  if (library === '暂存库') return 'primary'
  if (library === '候选人库') return 'success'
  if (library === '甄别库') return 'danger'
  return 'warning'
}

function needsJd(group) {
  const kept = group.resumes.find(r => r.id === keepMap[group.id])
  return !kept?.jd_id
}

async function confirm(group) {
  const kept = group.resumes.find(r => r.id === keepMap[group.id])
  if (!kept) return
  try {
    await ElMessageBox.confirm(
      `确认保留「${kept.name}」并进入「${kept.jd_title || positions.find(p => p.id === jdMap[group.id])?.title}」暂存库？\n其余 ${group.resumes.length - 1} 份将标记为重复丢弃，不物理删除。`,
      '人工筛重确认',
      { type: 'warning' }
    )
  } catch (e) { return }
  submitting.value = group.id
  try {
    // 只在有值时才带字段：note 传 null 会触发后端 422（原先前端固定传 null，确认必失败且无提示）
    const payload = { keep_resume_id: kept.id }
    const jd = jdMap[group.id] || kept.jd_id
    if (jd) payload.jd_id = jd
    const note = (noteMap[group.id] || '').trim()
    if (note) payload.note = note
    await dedupeApi.confirmGroup(group.id, payload)
    ElMessage.success('处理成功，保留份已进入岗位暂存库')
    groups.value = groups.value.filter(g => g.id !== group.id)
    window.dispatchEvent(new CustomEvent('app:refresh'))
  } catch (e) {
    ElMessage.error(errText(e, '处理失败，请重试'))
    await load()
  } finally {
    submitting.value = null
  }
}

/** 把后端的各种错误体（字符串 / FastAPI 校验数组）压成一句人话 */
function errText(e, fallback) {
  const d = e?.response?.data?.detail ?? e?.detail
  if (typeof d === 'string' && d) return d
  if (Array.isArray(d) && d.length) {
    return d.map(x => `${(x.loc || []).slice(1).join('.') || '参数'}：${x.msg || ''}`).join('；')
  }
  return e?.response?.data?.message || e?.message || fallback
}

async function runCrossCheck() {
  crossing.value = true
  try {
    const res = await dedupeApi.crossCheck()
    const d = res.data.data || {}
    ElMessage.success(d.message || `比对完成，新增 ${d.groups_created || 0} 组`)
    load()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '比对失败')
  } finally {
    crossing.value = false
  }
}

async function runScan() {
  scanning.value = true
  try {
    const res = await dedupeApi.scan()
    const taskId = res.data.task_id
    const timer = setInterval(async () => {
      try {
        const task = await taskApi.get(taskId)
        if (task.data.status === 'completed' || task.data.status === 'failed') {
          clearInterval(timer)
          scanning.value = false
          ElMessage.success('补扫完成，正在加载结果')
          load()
        }
      } catch (e) {
        clearInterval(timer)
        scanning.value = false
      }
    }, 1000)
  } catch (e) {
    scanning.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.page { padding: 4px 2px 40px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; margin-bottom: 18px; }
.page-title { font-size: 20px; font-weight: 600; color: var(--tx-1); }
.page-sub { font-size: 13px; color: var(--tx-3); margin-top: 6px; max-width: 760px; line-height: 1.6; }
.head-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
.center-box { padding: 40px; }
.group-card { border: 1px solid var(--bd); border-radius: 10px; background: var(--bg-card); padding: 16px 18px; margin-bottom: 16px; }
.group-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--bd); }
.group-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.gid { font-weight: 600; color: var(--tx-1); }
.hit { font-size: 12px; color: var(--tx-3); }
.time { font-size: 12px; color: var(--tx-3); }
.analysis { background: var(--bg-card-2); border-radius: 8px; padding: 12px 14px; margin: 14px 0; }
.analysis-title { font-size: 13px; font-weight: 600; color: var(--tx-2); margin-bottom: 10px; }
.compare-table { border: 1px solid var(--bd); border-radius: 6px; overflow: hidden; }
.compare-row { display: flex; border-bottom: 1px solid var(--bd); font-size: 12px; }
.compare-row:last-child { border-bottom: none; }
.compare-header { background: var(--bg-card); color: var(--tx-2); font-weight: 600; }
.cw-name { width: 74px; flex-shrink: 0; padding: 8px 10px; color: var(--tx-2); }
.cw-val { flex: 1; padding: 8px 10px; display: flex; align-items: center; gap: 6px; color: var(--tx-1); min-width: 0; }
.cw-val.hit { color: var(--danger, #f56c6c); font-weight: 600; }
.analysis-note { font-size: 12px; color: var(--tx-3); line-height: 1.7; margin-top: 10px; }
.analysis-note b { color: var(--tx-2); }
.resume-list { display: flex; flex-direction: column; gap: 5px; }
.resume-row { display: flex; align-items: center; gap: 12px; padding: 9px 12px; border: 1px solid var(--bd); border-radius: 7px; cursor: pointer; font-size: 13px; flex-wrap: wrap; }
.resume-row.picked { border-color: var(--blue, #4a7cff); background: var(--bg-card-2); }
.rname { font-weight: 600; color: var(--tx-1); }
.rmeta { color: var(--tx-3); font-size: 12px; }
.rjd { margin-left: auto; font-size: 12px; color: var(--tx-2); }
.rjd.warn { color: var(--danger, #f56c6c); }
.rfile { font-size: 11px; color: var(--tx-3); max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.group-foot { display: flex; align-items: center; gap: 10px; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--bd); flex-wrap: wrap; }
.jd-pick { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--tx-2); }
.required { color: var(--danger, #f56c6c); }
</style>
