<template>
  <div class="page fade-up">
    <!-- 搜索 -->
    <section class="card search-card">
      <div class="search-row">
        <el-input
          v-model="keyword" placeholder="姓名 / 技能关键词"
          size="default" clearable style="width: 260px"
          @keyup.enter="load"
        />
        <el-select v-model="skill" clearable placeholder="按技能召回" style="width: 160px">
          <el-option v-for="t in tags" :key="t.name" :label="`${t.name}（${t.count}）`" :value="t.name" />
        </el-select>
        <button class="btn btn-primary" @click="load">搜索</button>
        <span class="dim" style="margin-left: auto">人才库 {{ total }} 人</span>
      </div>
      <div class="tag-cloud">
        <button
          v-for="t in tags" :key="t.name"
          class="tag-chip" :class="{ on: skill === t.name }"
          @click="pickSkill(t.name)"
        >
          {{ t.name }}<i>{{ t.count }}</i>
        </button>
        <span v-if="!tags.length" class="dim">暂无技能标签</span>
      </div>
    </section>

    <!-- 卡片网格 -->
    <div v-if="cards.length" class="cards">
      <div class="t-card" v-for="c in cards" :key="c.id">
        <div class="t-top">
          <span class="t-name">{{ c.name }}</span>
          <span class="pill pill-c">{{ c.stage }}</span>
        </div>
        <div class="t-note">不保留历史评级</div>
        <div class="t-skills">
          <span v-for="s in (c.skills || []).slice(0, 8)" :key="s" class="sk">{{ s }}</span>
          <span v-if="!(c.skills || []).length" class="dim">无技能标签</span>
        </div>
        <div class="t-pos">{{ c.position }}</div>
        <div class="t-foot">
          <button class="btn btn-sm" @click="$router.push(`/review/${c.id}`)">查看</button>
          <button class="btn btn-sm btn-primary" @click="activate(c)">激活</button>
        </div>
      </div>
    </div>
    <div v-else class="empty-card">
      人才库为空。被淘汰的候选人会自动沉淀到这里，可随时激活重回流程。
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'

const keyword = ref('')
const skill = ref('')
const cards = ref([])
const tags = ref([])
const total = ref(0)

async function load() {
  const res = await axios.get('/api/v1/talent-pool', {
    params: { keyword: keyword.value, skill: skill.value },
  })
  cards.value = res.data.data.cards || []
  tags.value = res.data.data.skill_tags || []
  total.value = res.data.data.total || 0
}

function pickSkill(name) {
  skill.value = skill.value === name ? '' : name
  load()
}

async function activate(c) {
  await axios.patch(`/api/v1/candidates/${c.id}/stage`, { stage: '初试', note: '从人才库激活' })
  ElMessage.success(`${c.name} 已激活，进入初试流程`)
  await load()
}

onMounted(load)
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 12px; }
.search-card { display: flex; flex-direction: column; gap: 12px; }
.search-row { display: flex; align-items: center; gap: 10px; }
.tag-cloud { display: flex; flex-wrap: wrap; gap: 7px; }
.tag-chip {
  display: inline-flex; align-items: center; gap: 5px;
  height: 24px; padding: 0 10px;
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  border-radius: 12px; color: var(--tx-2); font-size: 11.5px; cursor: pointer;
  transition: .15s;
}
.tag-chip:hover { border-color: #2E3850; color: var(--tx-1); }
.tag-chip.on { background: var(--brand-soft); border-color: rgba(74, 124, 255, .45); color: #9CBCFF; }
.tag-chip i { font-style: normal; font-size: 10px; color: var(--tx-3); }

.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }
.t-card {
  background: var(--bg-card); border: 1px solid var(--line);
  border-radius: var(--radius); padding: 14px;
  display: flex; flex-direction: column; gap: 8px;
}
.t-top { display: flex; align-items: center; justify-content: space-between; }
.t-name { font-size: 13px; font-weight: 600; }
.t-note { font-size: 10.5px; color: var(--tx-3); }
.t-skills { display: flex; flex-wrap: wrap; gap: 4px; min-height: 20px; }
.sk {
  font-size: 10px; color: var(--tx-2);
  background: var(--bg-inset); border: 1px solid var(--line-soft);
  padding: 1px 6px; border-radius: 4px;
}
.t-pos { font-size: 11px; color: var(--tx-3); }
.t-foot { display: flex; gap: 7px; margin-top: 4px; }
.empty-card {
  padding: 44px; text-align: center; color: var(--tx-3);
  border: 1px dashed var(--line); border-radius: var(--radius); font-size: 12.5px;
  line-height: 1.9;
}
</style>
