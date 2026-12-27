<template>
  <div>
    <div class="page-title">简历库</div>
    <div class="card">
      <div class="toolbar">
        <el-upload
          class="upload-btn"
          :auto-upload="false"
          multiple
          accept=".pdf,.docx"
          :on-change="handleFileChange"
          :file-list="fileList"
        >
          <el-button type="primary" :icon="Upload">批量导入简历</el-button>
        </el-upload>
        <el-button type="success" :icon="UploadFilled" :loading="importing" @click="doImport" :disabled="!fileList.length">
          开始导入 ({{ fileList.length }})
        </el-button>
        <el-input v-model="keyword" placeholder="按姓名/技能筛选" style="width: 220px" clearable />
        <el-button @click="loadData" :icon="Refresh">刷新</el-button>
        <el-tooltip content="旧版导入的简历缺少行业/薪资/履历等字段，点击重新用AI抽取补齐（不删数据）">
          <el-button :icon="RefreshRight" :loading="reparsing" @click="doReparse">补齐新字段</el-button>
        </el-tooltip>
      </div>

      <el-progress v-if="importing" :percentage="importProgress" :format="p => `${p}%`" style="margin: 16px 0" />
      <div v-if="importing" class="progress-msg">{{ importMessage }}</div>
      <el-progress v-if="reparsing" :percentage="reparseProgress" :format="p => `${p}%`" style="margin: 16px 0" />
      <div v-if="reparsing" class="progress-msg">{{ reparseMessage }}</div>

      <el-table :data="filteredResumes" v-loading="loading" stripe style="width: 100%; margin-top: 16px">
        <el-table-column prop="name" label="姓名" width="100" />
        <el-table-column prop="phone" label="手机号" width="130" />
        <el-table-column prop="email" label="邮箱" min-width="180" />
        <el-table-column label="技能" min-width="200">
          <template #default="{ row }">
            <el-tag v-for="s in row.skills.slice(0, 4)" :key="s" size="small" style="margin-right: 4px">{{ s }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="experience_years" label="年限" width="70" />
        <el-table-column prop="education" label="学历" width="90" />
        <el-table-column label="解析状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.parse_status === 'success' ? 'success' : 'danger'" size="small">
              {{ row.parse_status === 'success' ? '成功' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="去重状态" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.duplicate_status !== 'normal'" type="warning" size="small">{{ row.duplicate_status }}</el-tag>
            <span v-else style="color:#94a3b8">正常</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="viewDetail(row)">详情</el-button>
            <el-button link type="danger" @click="deleteResume(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        :page-size="pageSize"
        :total="total"
        layout="total, prev, pager, next"
        style="margin-top: 16px; justify-content: flex-end"
        @current-change="loadData"
      />
    </div>

    <!-- 详情弹窗 -->
    <el-dialog v-model="detailVisible" title="简历详情" width="700px">
      <div v-if="currentResume">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="姓名">{{ currentResume.name || '-' }}</el-descriptions-item>
          <el-descriptions-item label="手机号">{{ currentResume.phone || '-' }}</el-descriptions-item>
          <el-descriptions-item label="邮箱">{{ currentResume.email || '-' }}</el-descriptions-item>
          <el-descriptions-item label="工作年限">{{ currentResume.experience_years || 0 }} 年</el-descriptions-item>
          <el-descriptions-item label="学历">{{ currentResume.education || '-' }}</el-descriptions-item>
          <el-descriptions-item label="技能">{{ (currentResume.skills || []).join('、') }}</el-descriptions-item>
          <el-descriptions-item label="简介" :span="2">{{ currentResume.summary || '-' }}</el-descriptions-item>
        </el-descriptions>
        <div style="margin-top:16px">
          <div class="section-label">原始文本</div>
          <pre class="raw-text">{{ currentResume.raw_text || '无' }}</pre>
        </div>
        <div style="margin-top:16px">
          <div class="section-label">标签</div>
          <el-tag v-for="t in currentResume.tags || []" :key="t" closable @close="removeTag(t)" style="margin-right:6px">{{ t }}</el-tag>
          <el-input v-model="newTag" size="small" style="width:120px" placeholder="新标签" @keyup.enter="addTag" />
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Upload, UploadFilled, Refresh, RefreshRight } from '@element-plus/icons-vue'
import { resumeApi, taskApi } from '../api'

const fileList = ref([])
const resumes = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const importing = ref(false)
const importProgress = ref(0)
const importMessage = ref('')
const reparsing = ref(false)
const reparseProgress = ref(0)
const reparseMessage = ref('')
const keyword = ref('')
const detailVisible = ref(false)
const currentResume = ref(null)
const newTag = ref('')

const filteredResumes = computed(() => {
  if (!keyword.value) return resumes.value
  const kw = keyword.value.toLowerCase()
  return resumes.value.filter(r =>
    (r.name || '').toLowerCase().includes(kw) ||
    (r.skills || []).some(s => s.toLowerCase().includes(kw))
  )
})

async function loadData() {
  loading.value = true
  try {
    const res = await resumeApi.list({ page: page.value, page_size: pageSize.value })
    resumes.value = res.data.items
    total.value = res.data.total
  } finally {
    loading.value = false
  }
}

function handleFileChange(file, files) {
  fileList.value = files.map(f => f.raw)
}

async function doImport() {
  importing.value = true
  importProgress.value = 0
  try {
    const res = await resumeApi.import(fileList.value)
    const taskId = res.data.task_id
    const timer = setInterval(async () => {
      try {
        const task = await taskApi.get(taskId)
        importProgress.value = task.data.progress
        importMessage.value = task.data.message
        if (task.data.status === 'completed' || task.data.status === 'failed') {
          clearInterval(timer)
          importing.value = false
          fileList.value = []
          ElMessage.success(`导入完成，共 ${task.data.result?.imported || 0} 份`)
          loadData()
        }
      } catch (e) {
        clearInterval(timer)
        importing.value = false
      }
    }, 1000)
  } catch (e) {
    importing.value = false
  }
}

async function doReparse() {
  try {
    await ElMessageBox.confirm(
      '将用 AI 重新抽取全部简历的行业、薪资、地点、工作履历等字段（不删除任何数据）。旧简历补齐后，五维打分会更准确。耗时取决于简历数量。',
      '补齐新字段', { type: 'info' }
    )
  } catch (e) {
    return
  }
  reparsing.value = true
  reparseProgress.value = 0
  try {
    const res = await resumeApi.reparse()
    const taskId = res.data.task_id
    const timer = setInterval(async () => {
      try {
        const task = await taskApi.get(taskId)
        reparseProgress.value = task.data.progress
        reparseMessage.value = task.data.message
        if (task.data.status === 'completed' || task.data.status === 'failed') {
          clearInterval(timer)
          reparsing.value = false
          const r = task.data.result || {}
          if (task.data.status === 'failed') {
            ElMessage.error('补齐失败：' + (task.data.error || '未知错误'))
          } else {
            ElMessage.success(`补齐完成：${r.updated || 0} 份成功，${r.failed || 0} 份跳过`)
          }
          loadData()
        }
      } catch (e) {
        clearInterval(timer)
        reparsing.value = false
      }
    }, 1000)
  } catch (e) {
    reparsing.value = false
  }
}

async function viewDetail(row) {
  const res = await resumeApi.get(row.id)
  currentResume.value = res.data
  detailVisible.value = true
}

async function addTag() {
  if (!newTag.value || !currentResume.value) return
  const tags = [...(currentResume.value.tags || []), newTag.value]
  await resumeApi.updateTags(currentResume.value.id, tags)
  currentResume.value.tags = tags
  newTag.value = ''
}

async function removeTag(tag) {
  const tags = (currentResume.value.tags || []).filter(t => t !== tag)
  await resumeApi.updateTags(currentResume.value.id, tags)
  currentResume.value.tags = tags
}

async function deleteResume(row) {
  try {
    await ElMessageBox.confirm(`确定删除 ${row.name || row.file_name}？`, '确认删除', { type: 'warning' })
    await resumeApi.delete(row.id)
    ElMessage.success('删除成功')
    loadData()
  } catch (e) {
    // 用户取消
  }
}

onMounted(loadData)
</script>

<style scoped>
.toolbar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.upload-btn { display: inline-block; }
.progress-msg { font-size: 12px; color: #64748b; margin-top: 8px; }
.section-label { font-weight: 600; color: #475569; margin-bottom: 8px; font-size: 14px; }
.raw-text { max-height: 300px; overflow: auto; background: #f8fafc; padding: 12px; border-radius: 6px; font-size: 12px; line-height: 1.6; white-space: pre-wrap; word-break: break-all; }
</style>
