<template>
  <section class="onboard" v-if="status && !status.completed">
    <div class="ob-head">
      <div>
        <div class="ob-title">{{ headline }}</div>
        <div class="ob-sub">{{ subline }}</div>
      </div>
      <div class="ob-progress">
        <span class="ob-num">{{ doneCount }}<i>/{{ requiredCount }}</i></span>
        <span class="ob-label">已完成</span>
      </div>
    </div>

    <div class="ob-steps">
      <div
        v-for="(s, i) in requiredSteps"
        :key="s.key"
        class="ob-step"
        :class="{ done: s.done, next: s.key === status.next_step?.key }"
        @click="go(s)"
      >
        <div class="ob-num-box">
          <span v-if="s.done" class="ob-check"></span>
          <span v-else class="ob-idx">{{ i + 1 }}</span>
        </div>
        <div class="ob-body">
          <div class="ob-step-title">
            {{ s.title }}
            <span v-if="s.key === status.next_step?.key" class="ob-now">下一步</span>
          </div>
          <div class="ob-step-desc">{{ s.desc }}</div>
        </div>
        <div v-if="!s.done" class="ob-act">{{ s.action }} →</div>
      </div>
    </div>

    <div class="ob-optional" v-if="optionalStep && !optionalStep.done">
      <span class="ob-opt-label">可选</span>
      <span class="ob-opt-text">{{ optionalStep.title }} —— {{ optionalStep.desc }}</span>
      <router-link class="btn btn-sm" :to="optionalStep.path">去配置</router-link>
    </div>

    <div class="ob-tip" v-if="status?.model_tip">
      <span class="ob-tip-tag">重要</span>
      <span class="ob-tip-text">
        <b>{{ status.model_tip.headline }}</b> —— {{ status.model_tip.detail }}
      </span>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import axios from 'axios'

const status = ref(null)
const router = useRouter()

onMounted(async () => {
  try {
    const res = await axios.get('/api/v1/onboarding/status')
    status.value = res.data?.data || null
  } catch (e) {
    // 引导失败不该影响页面
  }
})

const requiredSteps = computed(() => (status.value?.steps || []).filter(s => !s.optional))
const optionalStep = computed(() => (status.value?.steps || []).find(s => s.optional))
const doneCount = computed(() => requiredSteps.value.filter(s => s.done).length)
const requiredCount = computed(() => requiredSteps.value.length)

const headline = computed(() => {
  if (status.value?.is_fresh) return '欢迎使用，这里是你的招聘驾驶舱'
  return '还有几步就绪了'
})

const subline = computed(() => {
  const next = status.value?.next_step
  if (!next) return '基础流程已走通，下面是可选的进阶配置'
  return `下一步：${next.title}`
})

function go(s) {
  if (s.done) return
  router.push(s.path)
}
</script>

<style scoped>
.onboard {
  background: var(--bg-card);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 18px 20px;
  margin-bottom: 14px;
}

.ob-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.ob-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--tx-1);
}

.ob-sub {
  margin-top: 4px;
  font-size: 12.5px;
  color: var(--tx-2);
}

.ob-progress {
  text-align: right;
  flex-shrink: 0;
}

.ob-num {
  font-size: 22px;
  font-weight: 600;
  color: var(--brand);
  font-variant-numeric: tabular-nums;
}

.ob-num i {
  font-size: 13px;
  font-style: normal;
  color: var(--tx-3);
  font-weight: 400;
}

.ob-label {
  display: block;
  font-size: 11px;
  color: var(--tx-3);
}

.ob-steps {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 10px;
}

.ob-step {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--bg-inset);
  cursor: pointer;
  transition: .16s;
}

.ob-step:hover {
  border-color: #2A3140;
  background: var(--bg-card-2);
}

.ob-step.next {
  border-color: var(--brand);
  background: var(--brand-soft);
}

.ob-step.done {
  cursor: default;
  opacity: .62;
}

.ob-step.done:hover {
  border-color: var(--line);
  background: var(--bg-inset);
}

.ob-num-box {
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--bg-card-2);
  border: 1px solid var(--line);
}

.ob-step.next .ob-num-box {
  background: var(--brand);
  border-color: var(--brand);
}

.ob-step.done .ob-num-box {
  background: var(--green-soft);
  border-color: rgba(46, 213, 115, .3);
}

.ob-idx {
  font-size: 11px;
  font-weight: 600;
  color: var(--tx-2);
}

.ob-step.next .ob-idx {
  color: #fff;
}

.ob-check {
  width: 9px;
  height: 5px;
  border-left: 2px solid var(--green);
  border-bottom: 2px solid var(--green);
  transform: rotate(-45deg) translateY(-1px);
}

.ob-body {
  flex: 1;
  min-width: 0;
}

.ob-step-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--tx-1);
  display: flex;
  align-items: center;
  gap: 6px;
}

.ob-now {
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--brand);
  color: #fff;
  font-size: 10px;
  font-weight: 600;
}

.ob-step-desc {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--tx-2);
}

.ob-act {
  flex-shrink: 0;
  align-self: center;
  font-size: 11.5px;
  color: var(--brand);
  white-space: nowrap;
}

.ob-optional {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
  font-size: 12px;
  color: var(--tx-2);
}

.ob-opt-label {
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--bg-card-2);
  border: 1px solid var(--line);
  color: var(--tx-3);
  font-size: 10.5px;
  flex-shrink: 0;
}

.ob-opt-text {
  flex: 1;
  min-width: 0;
}

.ob-tip {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-top: 12px;
  padding: 11px 13px;
  border-radius: var(--radius-sm);
  background: var(--brand-soft);
  border: 1px solid rgba(74, 124, 255, .3);
  font-size: 12px;
  line-height: 1.75;
  color: var(--tx-2);
}

.ob-tip-tag {
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--brand);
  color: #fff;
  font-size: 10.5px;
  font-weight: 600;
  flex-shrink: 0;
  margin-top: 1px;
}

.ob-tip-text {
  flex: 1;
  min-width: 0;
}

.ob-tip-text b {
  color: var(--tx-1);
  font-weight: 600;
}
</style>
