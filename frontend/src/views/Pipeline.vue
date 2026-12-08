<template>
  <div class="page fade-up" v-loading="loading">
    <!-- 工具行 -->
    <div class="bar">
      <div class="seg">
        <button class="seg-item" :class="{ on: view === 'board' }" @click="view = 'board'">看板</button>
        <button class="seg-item" :class="{ on: view === 'list' }" @click="view = 'list'">列表</button>
      </div>
      <div class="chips">
        <span class="chip">在流程 <b>{{ summary.in_progress }}</b></span>
        <span class="chip">已淘汰 <b>{{ summary.rejected }}</b></span>
        <span class="chip">人才库 <b>{{ summary.talent_pool }}</b></span>
        <span class="chip">总 {{ summary.total }}</span>
      </div>
    </div>

    <!-- 看板 -->
    <div v-if="view === 'board'" class="board">
      <div class="col" v-for="col in columns" :key="col.key">
        <div class="col-head">
          <span>{{ col.label }}</span>
          <span class="col-num">{{ col.count }}</span>
        </div>
        <div class="col-body">
          <div v-if="!col.cards.length" class="col-empty">空</div>
          <div
            v-for="c in col.cards"
            :key="c.id"
            class="cand"
            @click="openReview(c.id)"
          >
            <div class="c-top">
              <span class="c-name">{{ c.name }}</span>
              <span class="c-score" :class="scoreCls(c.score)">{{ c.score ?? '—' }}</span>
            </div>
            <div class="c-meta">
              <span class="pill" :class="pillCls(c.grade)">{{ c.grade || '未评估' }}</span>
              <span class="c-pos">{{ c.position }}</span>
            </div>
            <div class="c-skills" v-if="c.skills && c.skills.length">
              <span v-for="s in c.skills.slice(0, 3)" :key="s" class="sk">{{ s }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 列表 -->
    <section v-else class="card">
      <el-table :data="flatCards" style="width: 100%" @row-click="(r) => openReview(r.id)">
        <el-table-column prop="name" label="姓名" width="120" />
        <el-table-column label="分数" width="80">
          <template #default="{ row }">
            <b :class="scoreCls(row.score)">{{ row.score ?? '—' }}</b>
          </template>
        </el-table-column>
        <el-table-column label="等级" width="90">
          <template #default="{ row }">
            <span class="pill" :class="pillCls(row.grade)">{{ row.grade || '未评估' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="stage" label="阶段" width="110" />
        <el-table-column prop="position" label="岗位" min-width="150" />
        <el-table-column prop="education" label="学历" width="90" />
        <el-table-column prop="experience_years" label="年限" width="80" />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <button class="btn btn-sm" @click.stop="openReview(row.id)">评审</button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <div class="hint">点击上方任一候选人卡片，查看 AI 评估详情并给出结论</div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import axios from 'axios'
import { useRouter } from 'vue-router'

const router = useRouter()
const loading = ref(true)
const view = ref('board')
const columns = ref([])
const summary = ref({ in_progress: 0, rejected: 0, talent_pool: 0, total: 0 })

const flatCards = computed(() => columns.value.flatMap((c) => c.cards))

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
function openReview(id) {
  router.push(`/review/${id}`)
}

async function load() {
  loading.value = true
  try {
    const res = await axios.get('/api/v1/candidates/board')
    columns.value = res.data.data.columns
    summary.value = res.data.data.summary
  } finally {
    loading.value = false
  }
}

onMounted(load)
window.addEventListener('app:refresh', load)
onUnmounted(() => window.removeEventListener('app:refresh', load))
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 12px; }

.bar { display: flex; align-items: center; gap: 14px; }
.seg {
  display: inline-flex; padding: 3px; gap: 2px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  border-radius: 9px;
}
.seg-item {
  height: 26px; padding: 0 14px; border: none; border-radius: 7px;
  background: transparent; color: var(--tx-2); font-size: 12px; cursor: pointer;
}
.seg-item.on { background: var(--brand); color: #fff; }
.chips { display: flex; gap: 8px; margin-left: auto; }
.chip {
  font-size: 11.5px; color: var(--tx-3);
  padding: 4px 10px; border-radius: 7px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
}
.chip b { color: var(--tx-1); margin-left: 3px; }

/* board */
.board {
  display: flex; gap: 12px;
  overflow-x: auto; padding-bottom: 6px;
  align-items: flex-start;
}
.col { flex: 0 0 178px; display: flex; flex-direction: column; gap: 8px; }
.col-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 11px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  border-radius: 9px;
  font-size: 12px; color: var(--tx-2); font-weight: 600;
}
.col-num {
  min-width: 20px; text-align: center;
  font-size: 11px; color: var(--tx-1);
  background: var(--bg-card-2); border-radius: 5px; padding: 1px 6px;
}
.col-body { display: flex; flex-direction: column; gap: 8px; }
.col-empty {
  padding: 18px; text-align: center;
  font-size: 11.5px; color: #3E4654;
  border: 1px dashed var(--line-soft); border-radius: 9px;
}
.cand {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: 10px; padding: 11px 12px;
  cursor: pointer; transition: .16s;
}
.cand:hover { border-color: #2E3850; transform: translateY(-1px); }
.c-top { display: flex; align-items: center; justify-content: space-between; }
.c-name { font-size: 13px; font-weight: 600; }
.c-score { font-size: 15px; font-weight: 700; }
.sc-s { color: var(--green); }
.sc-a { color: #7FA6FF; }
.sc-b { color: var(--yellow); }
.sc-c { color: var(--red); }
.c-meta { display: flex; align-items: center; gap: 7px; margin-top: 7px; }
.c-pos {
  font-size: 11px; color: var(--tx-3);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.c-skills { display: flex; gap: 4px; margin-top: 7px; flex-wrap: wrap; }
.sk {
  font-size: 10px; color: var(--tx-2);
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  padding: 1px 6px; border-radius: 4px;
}
.hint {
  text-align: center; font-size: 11.5px; color: var(--tx-3);
  padding: 10px; border: 1px dashed var(--line-soft); border-radius: 9px;
}
</style>
