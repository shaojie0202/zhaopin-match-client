<template>
  <div class="page fade-up">
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>面试日程
        <span class="dim">{{ rows.length }} 场</span>
        <button class="btn btn-sm btn-primary" style="margin-left: auto" @click="openCreate">+ 安排面试</button>
      </div>
      <div v-if="!rows.length" class="empty">
        暂无面试安排。在「候选人流程」把候选人推进到初试后，可在这里安排面试时间与面试官。
      </div>
      <el-table v-else :data="rows" style="width: 100%">
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ fmt(row.scheduled_at) }}</template>
        </el-table-column>
        <el-table-column prop="name" label="候选人" width="110" />
        <el-table-column prop="position" label="岗位" min-width="150" />
        <el-table-column prop="round" label="轮次" width="80" />
        <el-table-column prop="interviewer" label="面试官" width="110" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <span class="pill" :class="row.status === '已完成' ? 'pill-s' : ''">{{ row.status }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="result" label="结果" width="90" />
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <button class="btn btn-sm" @click="$router.push(`/review/${row.resume_id}`)">查看</button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="dialog" title="安排面试" width="460px">
      <div class="form">
        <div class="fr">
          <label>候选人</label>
          <el-select v-model="form.resume_id" filterable placeholder="选择候选人" style="width: 100%">
            <el-option v-for="c in candidates" :key="c.id" :label="`${c.name}（${c.position}）`" :value="c.id" />
          </el-select>
        </div>
        <div class="fr2">
          <div class="fr">
            <label>轮次</label>
            <el-select v-model="form.round" style="width: 100%">
              <el-option v-for="r in ['初试', '复试', '终试']" :key="r" :label="r" :value="r" />
            </el-select>
          </div>
          <div class="fr">
            <label>时间</label>
            <el-date-picker
              v-model="form.scheduled_at" type="datetime"
              value-format="YYYY-MM-DDTHH:mm:ss" placeholder="选择时间"
              style="width: 100%"
            />
          </div>
        </div>
        <div class="fr">
          <label>面试官</label>
          <el-input v-model="form.interviewer" placeholder="如 张经理" />
        </div>
      </div>
      <template #footer>
        <button class="btn" @click="dialog = false">取消</button>
        <button class="btn btn-primary" :disabled="!form.resume_id || saving" @click="save">
          {{ saving ? '保存中…' : '确定' }}
        </button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'

const rows = ref([])
const candidates = ref([])
const dialog = ref(false)
const saving = ref(false)
const form = ref({ resume_id: null, round: '初试', scheduled_at: '', interviewer: '' })

function fmt(s) {
  if (!s) return '待定'
  return s.replace('T', ' ').slice(5, 16)
}

async function load() {
  const [r1, r2] = await Promise.all([
    axios.get('/api/v1/interviews'),
    axios.get('/api/v1/candidates/board'),
  ])
  rows.value = r1.data.data || []
  const cols = r2.data.data.columns
  candidates.value = cols.flatMap((c) => c.cards).filter((c) => c.stage !== '已入职')
}

function openCreate() {
  form.value = { resume_id: null, round: '初试', scheduled_at: '', interviewer: '' }
  dialog.value = true
}

async function save() {
  saving.value = true
  try {
    await axios.post('/api/v1/interviews', form.value)
    ElMessage.success('面试已安排')
    dialog.value = false
    await load()
  } catch (e) {
    ElMessage.error('安排失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.page { display: flex; flex-direction: column; }
.empty {
  padding: 40px; text-align: center; color: var(--tx-3);
  font-size: 12.5px; line-height: 1.9;
}
.form { display: flex; flex-direction: column; gap: 12px; }
.fr { display: flex; flex-direction: column; gap: 5px; flex: 1; }
.fr label { font-size: 11px; color: var(--tx-3); }
.fr2 { display: flex; gap: 12px; }
</style>
