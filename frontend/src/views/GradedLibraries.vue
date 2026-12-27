<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">{{ currentMeta.title }}</div>
        <div class="page-sub">{{ currentMeta.sub }}</div>
      </div>
      <div class="head-actions">
        <el-button :icon="Box" @click="$router.push('/staging')">岗位暂存库</el-button>
      </div>
    </div>

    <div class="card">
      <el-tabs v-model="active" @tab-change="onTab">
        <el-tab-pane v-for="tab in tabs" :key="tab.name" :name="tab.name">
          <template #label>
            <span>{{ tab.label }} <b class="tab-count">{{ tab.count }}</b></span>
          </template>
        </el-tab-pane>
      </el-tabs>

      <div class="toolbar">
        <el-select v-model="jdId" placeholder="全部在招职位" filterable clearable style="width: 240px" @change="load">
          <el-option v-for="p in positions" :key="p.jd_id" :label="p.title" :value="p.jd_id" />
        </el-select>
        <span class="dim">共 {{ total }} 人 · 按职位归集</span>
        <el-button
          v-if="selected.length"
          type="primary"
          size="small"
          @click="openTransfer"
        >转移选中（{{ selected.length }}）</el-button>
      </div>

      <!-- 按职位分组展示 -->
      <div v-for="group in grouped" :key="group.jd_id" class="jd-group">
        <div class="jd-group-head">
          <span class="jd-name">{{ group.title }}</span>
          <span class="jd-count">{{ group.items.length }} 人</span>
        </div>
        <el-table
          :data="group.items"
          stripe
          style="width: 100%"
          v-loading="loading"
          @selection-change="rows => onSelect(group.jd_id, rows)"
        >
          <el-table-column type="selection" width="42" />
          <el-table-column label="等级" width="70">
            <template #default="{ row }"><el-tag :type="gradeType(row.grade)" size="small">{{ row.grade || '—' }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="name" label="姓名" width="120" />
          <el-table-column label="匹配分" width="80">
            <template #default="{ row }">{{ row.match_score ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="置信度" width="126">
            <template #default="{ row }">
              <span class="conf" :class="confCls(row.bars_confidence)">
                {{ row.bars_confidence ?? '—' }}
              </span>
              <el-tooltip
                v-if="row.bars_needs_review"
                content="置信度偏低或档位有分歧，建议人工复核"
                placement="top"
              >
                <el-tag type="warning" size="small" effect="plain" class="mini">复核</el-tag>
              </el-tooltip>
              <el-tooltip v-if="row.bars_veto" content="学历或工作年限明确不达标，触发硬门槛一票否决" placement="top">
                <el-tag type="danger" size="small" effect="plain" class="mini">否决</el-tag>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="档位" width="150">
            <template #default="{ row }">
              <span v-if="row.bars_levels" class="levels">{{ row.bars_levels }}</span>
              <span v-else class="dim">未判档</span>
            </template>
          </el-table-column>
          <el-table-column prop="education" label="学历" width="80" />
          <el-table-column prop="experience_years" label="年限" width="70" />
          <el-table-column label="技能" min-width="180">
            <template #default="{ row }">
              <el-tag v-for="s in (row.skills || []).slice(0, 3)" :key="s" size="small" effect="plain" class="skill">{{ s }}</el-tag>
              <span v-if="!row.skills?.length" class="dim">—</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="oneTransfer(row)">转移</el-button>
              <router-link :to="`/review/${row.id}`"><el-button link type="primary" size="small">评审</el-button></router-link>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="empty-hint" v-if="!items.length && !loading">
        {{ currentMeta.title }}暂无简历。完成岗位暂存库的 AI 筛选后会自动分流到这里。
      </div>
    </div>

    <!-- 转移弹窗：选目标库 + 目标职位 -->
    <el-dialog v-model="transferVisible" title="跨库转移" width="480px">
      <div class="t-info">将 <b>{{ transferRows.length }}</b> 份简历转移到：</div>
      <el-form label-width="90px" class="t-form">
        <el-form-item label="目标库">
          <el-radio-group v-model="transfer.target_library">
            <el-radio v-for="t in tabs" :key="t.name" :value="t.name">{{ t.label }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="目标职位">
          <el-select v-model="transfer.target_jd_id" placeholder="保持原职位不变" filterable clearable style="width: 100%">
            <el-option v-for="p in positions" :key="p.jd_id" :label="p.title" :value="p.jd_id" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="transfer.note" type="textarea" :rows="2" placeholder="可选，记录转移原因" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="transferVisible = false">取消</el-button>
        <el-button type="primary" :loading="transferring" @click="doTransfer">确认转移</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Box } from '@element-plus/icons-vue'
import { stagingApi } from '../api'

const route = useRoute()
const router = useRouter()

const tabs = ref([
  { name: '候选人库', label: '拟面试库 · S/A', count: 0, path: '/library/interview',
    title: '拟面试库（S / A）', sub: 'AI 打分 S/A 级的简历自动进入这里，建议直接推进面试流程。可勾选后跨库转移到人才库或甄选库。' },
  { name: '人才库', label: '人才库 · B', count: 0, path: '/library/talent',
    title: '人才库（B 级）', sub: 'AI 打分 B 级的简历进入这里，作为备选人才储备。可勾选后跨库转移。' },
  { name: '甄别库', label: '甄选库 · C', count: 0, path: '/library/screening',
    title: '甄选库（C 级）', sub: 'AI 打分 C 级的简历进入这里，通常需要进一步甄别。可勾选后跨库转移。' },
])
const nameByPath = { '/library/interview': '候选人库', '/library/talent': '人才库', '/library/screening': '甄别库' }
const active = ref(nameByPath[route.path] || '候选人库')
const items = ref([])
const total = ref(0)
const positions = ref([])
const jdId = ref(null)
const loading = ref(false)
const selected = ref([])
const selectMap = ref({})

const currentMeta = computed(() => tabs.value.find(t => t.name === active.value) || tabs.value[0])

// 按在招职位分组
const grouped = computed(() => {
  const map = {}
  for (const r of items.value) {
    const key = r.jd_id || 0
    if (!map[key]) map[key] = { jd_id: key, title: r.jd_title || '未指定职位', items: [] }
    map[key].items.push(r)
  }
  return Object.values(map).sort((a, b) => (a.jd_id === 0 ? 1 : b.jd_id === 0 ? -1 : a.jd_id - b.jd_id))
})

async function load() {
  loading.value = true
  try {
    const params = jdId.value ? { jd_id: jdId.value } : {}
    const [list, libs, sum] = await Promise.all([
      stagingApi.library(active.value, params),
      stagingApi.libraryCounts(),
      stagingApi.summary(),
    ])
    items.value = list.data.items || []
    total.value = list.data.total || 0
    const counts = libs.data.counts || {}
    for (const t of tabs.value) t.count = counts[t.name] || 0
    positions.value = sum.data.positions || []
  } finally {
    loading.value = false
  }
}

function onTab(name) {
  const tab = tabs.value.find(t => t.name === name)
  if (tab && route.path !== tab.path) router.push(tab.path)
  else load()
}

watch(() => route.path, (p) => {
  const name = nameByPath[p]
  if (name && name !== active.value) { active.value = name; load() }
})

function gradeType(g) {
  return g === 'S' || g === 'A' ? 'success' : g === 'B' ? '' : 'warning'
}

function confCls(v) {
  if (v == null) return 'dim'
  if (v >= 85) return 'cf-good'
  if (v >= 70) return 'cf-mid'
  return 'cf-bad'
}

function onSelect(jdKey, rows) {
  selectMap.value[jdKey] = rows
  selected.value = Object.values(selectMap.value).flat()
}

// 转移弹窗
const transferVisible = ref(false)
const transferring = ref(false)
const transferRows = ref([])
const transfer = ref({ target_library: '人才库', target_jd_id: null, note: '' })

function openTransfer() {
  if (!selected.value.length) return
  transferRows.value = [...selected.value]
  transfer.value = { target_library: active.value, target_jd_id: jdId.value, note: '' }
  transferVisible.value = true
}
function oneTransfer(row) {
  transferRows.value = [row]
  transfer.value = { target_library: active.value, target_jd_id: row.jd_id, note: '' }
  transferVisible.value = true
}
async function doTransfer() {
  transferring.value = true
  try {
    const res = await stagingApi.transfer({
      resume_ids: transferRows.value.map(r => r.id),
      target_library: transfer.value.target_library,
      target_jd_id: transfer.value.target_jd_id || null,
      note: transfer.value.note || null,
    })
    ElMessage.success(res.data.message || '转移成功')
    transferVisible.value = false
    selected.value = []
    selectMap.value = {}
    load()
  } catch (e) {
    ElMessage.error(e?.response?.data?.message || '转移失败')
  } finally {
    transferring.value = false
  }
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
.card { background: var(--bg-card); border: 1px solid var(--bd); border-radius: 10px; padding: 16px; }
.tab-count { color: var(--tx-3); font-size: 12px; margin-left: 3px; }
.toolbar { display: flex; align-items: center; gap: 12px; margin: 10px 0 14px; flex-wrap: wrap; }
.dim { color: var(--tx-3); font-size: 12px; }
.skill { margin-right: 4px; }
.jd-group { margin-bottom: 18px; }
.jd-group-head { display: flex; align-items: center; gap: 10px; padding: 8px 10px; background: var(--bg-inset, var(--bg-card-2)); border-radius: 6px; margin-bottom: 6px; }
.jd-name { font-size: 13px; font-weight: 600; color: var(--tx-1); }
.jd-count { font-size: 11px; color: var(--tx-3); }
.empty-hint { text-align: center; color: var(--tx-3); font-size: 13px; padding: 28px 0; }
.t-info { font-size: 13px; color: var(--tx-2); margin-bottom: 14px; }
.t-form { margin-right: 10px; }
.conf { font-size: 12px; font-weight: 600; margin-right: 6px; }
.cf-good { color: var(--green, #2ED573); }
.cf-mid { color: var(--yellow, #F5A524); }
.cf-bad { color: var(--red, #EF4B4B); }
.mini { margin-right: 4px; }
.levels { font-size: 11px; color: var(--tx-2); letter-spacing: .5px; }
</style>
