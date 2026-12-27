<template>
  <div class="page fade-up">
    <section class="card">
      <div class="card-title">
        <span class="dot"></span>工作日志
        <span class="dim">{{ items.length }} 条记录</span>
      </div>
      <div v-if="!items.length" class="empty">
        暂无日志。导入简历、跑 AI 匹配或做人工评审后，这里会自动记录每一步。
      </div>
      <div v-else class="timeline">
        <div class="tl-item" v-for="a in items" :key="a.id">
          <div class="tl-time">{{ fmt(a.created_at) }}</div>
          <div class="tl-ico" :class="a.actor_type">{{ iconOf(a.actor_type) }}</div>
          <div class="tl-body">
            <div class="tl-head">
              <span class="tl-actor" :class="a.actor_type">{{ actorLabel(a.actor_type) }}</span>
              <span class="tl-action">{{ a.action }}</span>
            </div>
            <div class="tl-detail">{{ a.detail }}</div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import axios from 'axios'

const items = ref([])

const ACTOR = { ai: 'AI', system: '系统', human: '人工' }
function actorLabel(t) { return ACTOR[t] || '系统' }
function iconOf(t) {
  return { ai: '✦', system: '▤', human: '☰' }[t] || '▤'
}
function fmt(s) {
  if (!s) return '—'
  return s.replace('T', ' ').slice(5, 16)
}

onMounted(async () => {
  const res = await axios.get('/api/v1/activities', { params: { limit: 100 } })
  items.value = res.data.data || []
})
</script>

<style scoped>
.page { display: flex; flex-direction: column; }
.empty {
  padding: 40px; text-align: center; color: var(--tx-3);
  font-size: 12.5px; line-height: 1.9;
}
.timeline { display: flex; flex-direction: column; }
.tl-item {
  display: grid; grid-template-columns: 92px 26px 1fr;
  align-items: start; gap: 8px;
  padding: 11px 4px;
  border-bottom: 1px solid var(--line-soft);
}
.tl-item:last-child { border-bottom: none; }
.tl-time { font-size: 11px; color: var(--tx-3); font-variant-numeric: tabular-nums; padding-top: 2px; }
.tl-ico {
  width: 22px; height: 22px; border-radius: 6px;
  display: flex; align-items: center; justify-content: center;
  font-size: 12px;
  background: var(--bg-inset); color: var(--tx-2);
  border: 1px solid var(--line-soft);
}
.tl-ico.ai { background: var(--purple-soft); color: #A78BFF; border-color: rgba(124, 92, 255, .3); }
.tl-ico.system { background: var(--brand-soft); color: #7FA6FF; border-color: rgba(74, 124, 255, .28); }
.tl-ico.human { background: var(--green-soft); color: var(--green); border-color: rgba(46, 213, 115, .28); }
.tl-head { display: flex; align-items: center; gap: 8px; }
.tl-actor {
  font-size: 10px; font-weight: 700; letter-spacing: .3px;
  padding: 1px 6px; border-radius: 4px;
  background: var(--bg-inset); color: var(--tx-3);
}
.tl-actor.ai { color: #A78BFF; }
.tl-actor.human { color: var(--green); }
.tl-actor.system { color: #7FA6FF; }
.tl-action { font-size: 12.5px; font-weight: 600; }
.tl-detail { margin-top: 4px; font-size: 11.5px; color: var(--tx-2); line-height: 1.7; }
</style>
