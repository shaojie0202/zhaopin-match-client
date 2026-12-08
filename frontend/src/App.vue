<template>
  <div class="shell">
    <aside class="side">
      <div class="brand">
        <span class="mark">◆</span>
        <span class="brand-tx">招聘工作台</span>
      </div>
      <nav class="nav">
        <template v-for="(group, gi) in menu" :key="gi">
          <div v-if="group.title" class="nav-group">{{ group.title }}</div>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav-item"
            :class="{ active: isActive(item.path) }"
          >
            <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                 stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path :d="item.icon" />
            </svg>
            <span>{{ item.label }}</span>
          </router-link>
        </template>
      </nav>
      <div class="side-foot">
        <span class="status-dot" :class="{ on: aiOnline }"></span>
        <span>{{ aiOnline ? 'AI 服务在线' : 'AI 服务离线' }}</span>
        <span class="ver">v2.11.6</span>
      </div>
    </aside>

    <main class="main">
      <header class="topbar">
        <h1>{{ pageTitle }}</h1>
        <div class="tools">
          <!-- V2.3 后台任务：切换页面不中断，进度在这里常驻 -->
          <div v-if="actives.length" class="task-pill" @click="goTask" title="点击查看任务进度">
            <span class="spinner"></span>
            <span class="task-tx">
              {{ actives.length > 1
                ? `${actives.length} 个任务进行中`
                : `「${actives[0].jd_title || '岗位'}」${actives[0].type === 'screen_jd' ? '筛选中' : '匹配中'}` }}
            </span>
            <span class="task-pct">{{ actives[0].progress ?? 0 }}%</span>
          </div>
          <button class="btn btn-sm" @click="refresh">
            <svg class="ti" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M21 12a9 9 0 11-3-6.7M21 4v5h-5" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            刷新
          </button>
          <button class="btn btn-sm" @click="exportCsv">
            <svg class="ti" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            导出 CSV
          </button>
          <button class="btn btn-sm" @click="openData">数据</button>
        </div>
      </header>
      <div class="content">
        <router-view v-slot="{ Component }">
          <component :is="Component" :key="refreshKey + $route.fullPath" />
        </router-view>
      </div>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import { activeTasks, bootstrapTasks } from './store/tasks'

const route = useRoute()
const router = useRouter()
const aiOnline = ref(false)
const refreshKey = ref(0)

// V2.3 后台匹配任务：跨页面常驻显示
const actives = computed(() => activeTasks())

const menu = [
  {
    title: '招聘工作台',
    items: [
      { path: '/overview', label: '概览', icon: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z' },
      { path: '/pipeline', label: '候选人流程', icon: 'M4 4h4v16H4zM10 4h4v10h-4zM16 4h4v13h-4z' },
      { path: '/positions', label: '职位管理', icon: 'M3 8h18v11H3zM8 8V6a2 2 0 012-2h4a2 2 0 012 2v2' },
      { path: '/match', label: '简历匹配', icon: 'M4 4h6v6H4zM14 14h6v6h-6zM10 7h4v3h3v4h-4v3h-3v-4H7v-3h3z' },
      { path: '/report/monthly', label: '月度报告', icon: 'M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5' },
    ],
  },
  {
    title: '简历入库',
    items: [
      { path: '/dedupe', label: '简历筛重', icon: 'M12 3v18M5 8l7-5 7 5M5 16l7 5 7-5' },
      { path: '/staging', label: '岗位暂存库', icon: 'M3 8h18v11H3zM8 8V6a2 2 0 012-2h4a2 2 0 012 2v2' },
      { path: '/resumes', label: '简历管理', icon: 'M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8zM14 3v5h5' },
    ],
  },
  {
    title: '简历归集',
    items: [
      { path: '/library/interview', label: '拟面试库 · S/A', icon: 'M9 11l3 3L22 4M21 12v7a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h11' },
      { path: '/library/talent', label: '人才库 · B', icon: 'M16 19v-1a4 4 0 00-4-4H6a4 4 0 00-4 4v1M9 10a3 3 0 100-6 3 3 0 000 6M22 19v-1a4 4 0 00-3-3.9' },
      { path: '/library/screening', label: '甄别库 · C', icon: 'M4 5h16v14H4zM4 10h16M10 10v9' },
      { path: '/interviews', label: '面试日程', icon: 'M3 6h18v14H3zM3 10h18M8 3v4M16 3v4' },
      { path: '/question-bank', label: '面试题库', icon: 'M4 4h16v13H4zM8 21h8M4 17h16M7 8h10M7 11h7' },
    ],
  },
  {
    title: '设置',
    items: [
      { path: '/data', label: '数据管理', icon: 'M4 7c0-1.1 3.6-2 8-2s8 .9 8 2-3.6 2-8 2-8-.9-8-2M4 7v10c0 1.1 3.6 2 8 2s8-.9 8-2V7M4 12c0 1.1 3.6 2 8 2s8-.9 8-2' },
      { path: '/settings', label: '模型与接口设置', icon: 'M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 00-.1-1l2-1.5-2-3.4-2.4 1a7 7 0 00-1.7-1L14.5 3h-4L10 6.1a7 7 0 00-1.7 1l-2.4-1-2 3.4 2 1.5a7 7 0 000 2l-2 1.5 2 3.4 2.4-1a7 7 0 001.7 1l.5 3.1h4l.5-3.1a7 7 0 001.7-1l2.4 1 2-3.4-2-1.5c.1-.3.1-.7.1-1z' },
      { path: '/ai', label: 'AI 能力', icon: 'M12 3l1.8 4.9L19 9.7l-4.2 3 .6 5.1L12 15.4 8.6 17.8l.6-5.1L5 9.7l5.2-1.8z' },
      { path: '/logs', label: '工作日志', icon: 'M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2' },
    ],
  },
]

const pageTitle = computed(() => route.meta.title || '招聘工作台')

function isActive(path) {
  if (path === '/overview') return route.path === '/' || route.path === '/overview'
  return route.path.startsWith(path)
}

function refresh() {
  refreshKey.value += 1
}

async function exportCsv() {
  try {
    const res = await axios.get('/api/v1/resumes', { params: { page: 1, page_size: 100 } })
    const items = res.data.data.items || []
    const head = ['姓名', '分数', '等级', '阶段', '学历', '年限', '专业', '行业', '期望薪资', '期望地点', '渠道']
    const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
    const lines = [head.join(',')]
    for (const r of items) {
      lines.push([
        r.name, r.match_score ?? '', r.grade ?? '未评估', r.stage, r.education,
        r.experience_years, r.major, r.industry, r.expected_salary,
        r.expected_location, r.source_channel,
      ].map(cell).join(','))
    }
    const blob = new Blob(['\ufeff' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `候选人列表_${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) {
    // 静默失败，不打断操作
  }
}

function openData() {
  router.push('/logs')
}

function goTask() {
  const t = actives.value[0]
  if (!t) return
  if (t.type === 'screen_jd') {
    router.push({ path: '/staging', query: { jd_id: t.jd_id || undefined } })
  } else {
    router.push('/positions')
  }
}

onMounted(async () => {
  bootstrapTasks()
  try {
    const res = await axios.get('/api/health')
    aiOnline.value = !!res.data.ollama
  } catch (e) {
    aiOnline.value = false
  }
})
</script>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: var(--bg-base);
}

/* ---------------- 侧边栏 ---------------- */
.side {
  width: 182px;
  flex: 0 0 182px;
  background: var(--bg-side);
  border-right: 1px solid var(--line-soft);
  display: flex;
  flex-direction: column;
  padding: 14px 10px 10px;
}
.brand {
  display: flex; align-items: center; gap: 8px;
  padding: 0 6px 16px;
  font-size: 13.5px; font-weight: 700; color: var(--tx-1);
  letter-spacing: .2px;
}
.mark { color: var(--brand); font-size: 14px; }
.nav { flex: 1; overflow-y: auto; }
.nav-group {
  padding: 14px 8px 6px;
  font-size: 11px; color: var(--tx-3);
  letter-spacing: .4px;
}
.nav-group:first-child { padding-top: 2px; }
.nav-item {
  display: flex; align-items: center; gap: 9px;
  height: 32px; padding: 0 9px; margin-bottom: 2px;
  border-radius: 8px;
  color: var(--tx-2); font-size: 12.5px;
  transition: .15s;
}
.nav-item:hover { background: var(--bg-card-2); color: var(--tx-1); }
.nav-item.active {
  background: rgba(74, 124, 255, .12);
  color: #9CBCFF;
  box-shadow: inset 2px 0 0 var(--brand);
}
.ico { width: 15px; height: 15px; flex: 0 0 15px; opacity: .9; }
.side-foot {
  display: flex; align-items: center; gap: 6px;
  padding: 10px 8px 2px;
  border-top: 1px solid var(--line-soft);
  margin-top: 8px;
  font-size: 11px; color: var(--tx-3);
}
.status-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: var(--red);
}
.status-dot.on { background: var(--green); box-shadow: 0 0 6px rgba(46, 213, 115, .7); }
.ver { margin-left: auto; color: #3E4654; }

/* ---------------- 主区 ---------------- */
.main {
  flex: 1; min-width: 0;
  display: flex; flex-direction: column;
}
.topbar {
  height: 52px; flex: 0 0 52px;
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 20px;
  border-bottom: 1px solid var(--line-soft);
  background: var(--bg-base);
}
.topbar h1 {
  font-size: 14px; font-weight: 600; color: var(--tx-1);
  letter-spacing: .2px;
}
.tools { display: flex; gap: 8px; align-items: center; }
/* 后台任务胶囊 */
.task-pill {
  display: flex; align-items: center; gap: 7px;
  height: 26px; padding: 0 10px 0 8px;
  border-radius: 13px; cursor: pointer;
  background: rgba(74, 124, 255, .12);
  border: 1px solid rgba(74, 124, 255, .38);
  color: #9CBCFF; font-size: 11.5px;
  max-width: 300px;
}
.task-pill:hover { background: rgba(74, 124, 255, .2); }
.task-tx {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  max-width: 190px;
}
.task-pct { color: var(--tx-1); font-weight: 600; font-variant-numeric: tabular-nums; }
.spinner {
  width: 11px; height: 11px; flex: 0 0 11px;
  border: 1.5px solid rgba(156, 188, 255, .35);
  border-top-color: #9CBCFF;
  border-radius: 50%;
  animation: spin .8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.ti { width: 12px; height: 12px; }
.content {
  flex: 1; min-height: 0;
  overflow-y: auto;
  padding: 16px 20px 28px;
}
</style>
