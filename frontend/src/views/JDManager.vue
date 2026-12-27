<template>
  <div>
    <div class="page-title">JD 管理</div>
    <div class="card">
      <div class="toolbar">
        <el-button type="primary" :icon="Plus" @click="createNew">新增 JD</el-button>
        <span style="color:#94a3b8;font-size:13px">共 {{ jds.length }} 个岗位</span>
      </div>

      <el-table :data="jds" v-loading="loading" stripe style="width: 100%; margin-top: 16px">
        <el-table-column prop="title" label="岗位名称" min-width="180" />
        <el-table-column label="标签" min-width="120">
          <template #default="{ row }">
            <el-tag v-for="t in row.tags || []" :key="t" size="small" style="margin-right:4px">{{ t }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="权重方案" min-width="200">
          <template #default="{ row }">
            <span class="weight-summary">
              硬{{ row.weight_hard ?? 20 }} / 技{{ row.weight_skill ?? 35 }} / 行{{ row.weight_industry ?? 15 }} / 稳{{ row.weight_stability ?? 10 }} / 薪{{ row.weight_salary_location ?? 20 }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="editJD(row)">编辑</el-button>
            <el-button link type="danger" @click="deleteJD(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 编辑弹窗 -->
    <el-dialog v-model="dialogVisible" :title="isEdit ? '编辑 JD' : '新增 JD'" width="760px" top="4vh">
      <el-form :model="form" label-width="100px">
        <el-form-item label="岗位名称">
          <el-input v-model="form.title" placeholder="如：Python后端工程师" />
        </el-form-item>
        <el-form-item label="岗位描述">
          <el-input v-model="form.text" type="textarea" :rows="5" placeholder="粘贴完整的岗位描述，包括职责与任职要求" />
        </el-form-item>
        <el-form-item label="标签">
          <el-select v-model="form.tags" multiple allow-create filterable placeholder="输入后回车创建标签" style="width:100%">
          </el-select>
        </el-form-item>

        <el-collapse>
          <el-collapse-item title="① 硬性条件设置" name="hard">
            <el-form-item label="最低学历">
              <el-select v-model="form.min_education" clearable placeholder="不限" style="width:200px">
                <el-option v-for="e in educationOptions" :key="e" :label="e" :value="e" />
              </el-select>
            </el-form-item>
            <el-form-item label="最低年限">
              <el-input-number v-model="form.min_years" :min="0" :max="50" placeholder="不限" />
              <span class="hint">年</span>
            </el-form-item>
            <el-form-item label="要求专业">
              <el-input v-model="form.required_major" placeholder="如：计算机，留空不限" style="width:300px" />
            </el-form-item>
            <el-form-item label="要求证书">
              <el-select v-model="form.required_certificates" multiple allow-create filterable placeholder="输入证书名回车，留空不限" style="width:100%">
              </el-select>
            </el-form-item>
            <div class="notice">年龄、性别仅作参考展示，不参与自动打分（规避就业歧视风险）。</div>
          </el-collapse-item>

          <el-collapse-item title="② 匹配基准（行业/薪资/地点）" name="base">
            <el-form-item label="目标行业">
              <el-input v-model="form.target_industry" placeholder="如：互联网，留空则该维度按中性分计" style="width:300px" />
            </el-form-item>
            <el-form-item label="薪资范围">
              <el-input v-model="form.salary_range" placeholder="如：15-25K" style="width:200px" />
            </el-form-item>
            <el-form-item label="工作地点">
              <el-input v-model="form.work_location" placeholder="如：北京" style="width:200px" />
            </el-form-item>
          </el-collapse-item>

          <el-collapse-item title="③ 五维权重设置" name="weights">
            <div class="weights-tip">拖动滑块调整各维度权重，系统自动归一化到 100%。当前合计：<b :class="{ 'weight-ok': weightTotal === 100, 'weight-warn': weightTotal !== 100 }">{{ weightTotal }}%</b></div>
            <el-form-item v-for="w in weightFields" :key="w.key" :label="w.label">
              <el-slider v-model="form[w.key]" :min="0" :max="100" :step="5" style="flex:1;margin-right:16px" />
              <el-input-number v-model="form[w.key]" :min="0" :max="100" size="small" controls-position="right" style="width:90px" />
              <span class="hint">%</span>
            </el-form-item>
            <el-button link type="primary" @click="resetWeights">恢复默认权重</el-button>
          </el-collapse-item>
        </el-collapse>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveJD">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { jdApi } from '../api'

const DEFAULT_WEIGHTS = {
  weight_hard: 20,
  weight_skill: 35,
  weight_industry: 15,
  weight_stability: 10,
  weight_salary_location: 20,
}
const weightFields = [
  { key: 'weight_hard', label: '硬性条件' },
  { key: 'weight_skill', label: '技能匹配' },
  { key: 'weight_industry', label: '行业经验' },
  { key: 'weight_stability', label: '工作稳定性' },
  { key: 'weight_salary_location', label: '薪资地点' },
]
const educationOptions = ['博士', '硕士', '本科', '大专', '高中']

const jds = ref([])
const loading = ref(false)
const dialogVisible = ref(false)
const isEdit = ref(false)
const currentId = ref(null)
const form = ref(emptyForm())

const weightTotal = computed(() =>
  weightFields.reduce((sum, w) => sum + (Number(form.value[w.key]) || 0), 0)
)

function emptyForm() {
  return {
    title: '', text: '', tags: [],
    min_education: null, min_years: null, required_major: '',
    required_certificates: [], target_industry: '', salary_range: '', work_location: '',
    ...DEFAULT_WEIGHTS,
  }
}

function resetWeights() {
  Object.assign(form.value, DEFAULT_WEIGHTS)
}

async function loadData() {
  loading.value = true
  try {
    const res = await jdApi.list()
    jds.value = res.data
  } finally {
    loading.value = false
  }
}

function createNew() {
  isEdit.value = false
  currentId.value = null
  form.value = emptyForm()
  dialogVisible.value = true
}

function editJD(row) {
  isEdit.value = true
  currentId.value = row.id
  form.value = {
    title: row.title, text: row.text, tags: row.tags || [],
    min_education: row.min_education || null, min_years: row.min_years ?? null,
    required_major: row.required_major || '',
    required_certificates: row.required_certificates || [],
    target_industry: row.target_industry || '', salary_range: row.salary_range || '',
    work_location: row.work_location || '',
    weight_hard: row.weight_hard ?? 20, weight_skill: row.weight_skill ?? 35,
    weight_industry: row.weight_industry ?? 15, weight_stability: row.weight_stability ?? 10,
    weight_salary_location: row.weight_salary_location ?? 20,
  }
  dialogVisible.value = true
}

async function saveJD() {
  if (!form.value.title || !form.value.text) {
    ElMessage.warning('请填写岗位名称和描述')
    return
  }
  // 提交前把权重归一化为合计100，避免后端归一化后与界面显示不一致
  const total = weightTotal.value
  if (total > 0 && total !== 100) {
    weightFields.forEach(w => {
      form.value[w.key] = Math.round((form.value[w.key] / total) * 100)
    })
  }
  if (isEdit.value) {
    await jdApi.update(currentId.value, form.value)
  } else {
    await jdApi.create(form.value)
  }
  ElMessage.success('保存成功')
  dialogVisible.value = false
  loadData()
}

async function deleteJD(row) {
  try {
    await ElMessageBox.confirm(`确定删除岗位「${row.title}」？`, '确认删除', { type: 'warning' })
    await jdApi.delete(row.id)
    ElMessage.success('删除成功')
    loadData()
  } catch (e) {
    // 用户取消
  }
}

function formatTime(t) {
  if (!t) return '-'
  return t.replace('T', ' ').slice(0, 19)
}

onMounted(loadData)
</script>

<style scoped>
.toolbar { display: flex; gap: 12px; align-items: center; }
.hint { color: #94a3b8; font-size: 12px; margin-left: 6px; }
.notice { color: #b45309; background: #fffbeb; padding: 8px 12px; border-radius: 4px; font-size: 12px; margin: 4px 0 12px 100px; }
.weights-tip { margin: 0 0 16px 100px; font-size: 13px; color: #64748b; }
.weight-ok { color: #16a34a; }
.weight-warn { color: #ea580c; }
.weight-summary { font-size: 12px; color: #475569; }
</style>
