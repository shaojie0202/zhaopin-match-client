<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">岗位暂存库</div>
        <div class="page-sub">人工筛重放行的简历按岗位进入这里。由人工点「AI 筛选」后按该岗位 JD 五维打分，S/A 进候选人库、B 进人才库、C 进甄别库。</div>
      </div>
      <router-link to="/dedupe">
        <el-button :icon="Filter">去处理待筛重简历</el-button>
      </router-link>
    </div>

    <div class="stats">
      <div class="stat"><span>暂存简历</span><b>{{ summary.total }}</b></div>
      <div class="stat"><span>候选人库 S/A</span><b class="ok">{{ counts['候选人库'] || 0 }}</b></div>
      <div class="stat"><span>人才库 B</span><b>{{ counts['人才库'] || 0 }}</b></div>
      <div class="stat"><span>甄别库 C</span><b class="warn">{{ counts['甄别库'] || 0 }}</b></div>
      <div class="stat"><span>待筛重</span><b class="info">{{ counts['待筛重'] || 0 }}</b></div>
    </div>

    <div class="card">
      <div class="toolbar">
        <div class="left">
          <el-select v-model="jdId" placeholder="全部岗位" filterable clearable style="width: 230px" @change="load">
            <el-option v-for="p in summary.positions" :key="p.jd_id" :label="`${p.title}（暂存 ${p.count}）`" :value="p.jd_id" />
          </el-select>
          <span class="dim">当前显示 {{ items.length }} 份</span>
        </div>
        <div class="right">
          <el-button
            v-if="selectedJd"
            type="primary"
            :icon="MagicStick"
            :loading="isRunning(task)"
            :disabled="!items.length || isRunning(task)"
            @click="start"
          >
            {{ isRunning(task) ? `筛选中 ${task.progress}%` : 'AI 筛选本岗位暂存库' }}
          </el-button>
          <el-tooltip v-else content="请先选择一个岗位" placement="top">
            <span><el-button type="primary" :icon="MagicStick" disabled>AI 筛选本岗位暂存库</el-button></span>
          </el-tooltip>
        </div>
      </div>

      <div v-if="task && (isRunning(task) || task.counts)" class="taskbar">
        <el-progress :percentage="task.progress || 0" :status="task.status === 'failed' ? 'exception' : undefined" />
        <div class="taskmsg">{{ task.message }}</div>
        <div v-if="task.counts && !isRunning(task)" class="counts">
          <el-tag type="success">S {{ task.counts.S || 0 }}</el-tag>
          <el-tag type="success">A {{ task.counts.A || 0 }}</el-tag>
          <el-tag>B {{ task.counts.B || 0 }}</el-tag>
          <el-tag type="warning">C {{ task.counts.C || 0 }}</el-tag>
        </div>
      </div>

      <el-table :data="items" stripe style="width: 100%" v-loading="loading">
        <el-table-column prop="name" label="姓名" width="130" />
        <el-table-column label="岗位" min-width="140">
          <template #default="{ row }"><span class="blue">{{ row.jd_title || '未指定' }}</span></template>
        </el-table-column>
        <el-table-column prop="education" label="学历" width="90" />
        <el-table-column prop="experience_years" label="年限" width="80" />
        <el-table-column label="技能" min-width="200">
          <template #default="{ row }">
            <el-tag v-for="s in (row.skills || []).slice(0, 4)" :key="s" size="small" effect="plain" class="skill">{{ s }}</el-tag>
            <span v-if="!row.skills?.length" class="dim">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="source_channel" label="来源" width="120" />
        <el-table-column label="等级" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.grade" :type="gradeType(row.grade)" size="small">{{ row.grade }}</el-tag>
            <span v-else class="dim">未评估</span>
          </template>
        </el-table-column>
        <el-table-column label="匹配分" width="90">
          <template #default="{ row }">{{ row.match_score ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">{{ (row.created_at || '').slice(0, 16) }}</template>
        </el-table-column>
      </el-table>

      <div class="empty-hint" v-if="!items.length && !loading">
        该岗位暂存库暂无简历。简历经人工筛重确认后会自动进入这里。
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { MagicStick, Filter } from '@element-plus/icons-vue'
import { stagingApi } from '../api'
import { startScreen, runningForJd, isRunning, matchTasks } from '../store/tasks'

const route = useRoute()
const loading = ref(false)
const items = ref([])
const summary = ref({ total: 0, positions: [] })
const counts = ref({})
const jdId = ref(route.query.jd_id ? Number(route.query.jd_id) : null)

const selectedJd = computed(() => {
  if (!jdId.value) return null
  const p = summary.value.positions?.find(x => x.jd_id === jdId.value)
  return p ? { id: p.jd_id, title: p.title } : null
})

const task = computed(() => jdId.value ? runningForJd(jdId.value, 'screen_jd') : null)

async function load() {
  loading.value = true
  try {
    const [list, sum, libs] = await Promise.all([
      stagingApi.list(jdId.value ? { jd_id: jdId.value } : {}),
      stagingApi.summary(),
      stagingApi.libraryCounts(),
    ])
    items.value = list.data.items || []
    summary.value = sum.data
    counts.value = libs.data.counts || {}
  } finally {
    loading.value = false
  }
}

async function start() {
  if (!selectedJd.value) return
  await startScreen(selectedJd.value)
}

function gradeType(g) {
  return g === 'S' || g === 'A' ? 'success' : g === 'B' ? '' : 'warning'
}

function onRefresh() { load() }

onMounted(() => {
  load()
  window.addEventListener('app:refresh', onRefresh)
})
onUnmounted(() => window.removeEventListener('app:refresh', onRefresh))
</script>

<style scoped>
.page { padding: 4px 2px 40px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; margin-bottom: 16px; }
.page-title { font-size: 20px; font-weight: 600; color: var(--tx-1); }
.page-sub { font-size: 13px; color: var(--tx-3); margin-top: 6px; max-width: 850px; line-height: 1.6; }
.stats { display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
.stat { background: var(--bg-card); border: 1px solid var(--bd); border-radius: 9px; padding: 12px 18px; min-width: 130px; display: flex; flex-direction: column; gap: 6px; }
.stat span { font-size: 12px; color: var(--tx-3); }
.stat b { font-size: 22px; color: var(--tx-1); }
.stat b.ok { color: var(--success, #67c23a); }
.stat b.warn { color: var(--warning, #e6a23c); }
.stat b.info { color: var(--blue, #4a7cff); }
.card { background: var(--bg-card); border: 1px solid var(--bd); border-radius: 10px; padding: 16px; }
.toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; flex-wrap: wrap; }
.left, .right { display: flex; align-items: center; gap: 10px; }
.dim { color: var(--tx-3); font-size: 12px; }
.blue { color: var(--blue, #4a7cff); }
.skill { margin-right: 4px; }
.taskbar { background: var(--bg-card-2); border-radius: 8px; padding: 12px 14px; margin-bottom: 14px; }
.taskmsg { font-size: 12px; color: var(--tx-3); margin-top: 6px; }
.counts { display: flex; gap: 8px; margin-top: 10px; }
.empty-hint { text-align: center; color: var(--tx-3); font-size: 13px; padding: 28px 0; }
</style>
