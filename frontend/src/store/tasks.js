/**
 * 全局匹配任务中心（V2.3）
 *
 * 解决的问题：
 * 1. 以前匹配进度轮询写在职位页组件的 setInterval 里，切换页面后组件卸载，
 *    进度条消失、状态丢失，用户看到的是"匹配退出了"。
 * 2. 现在任务状态放在模块级 reactive store，轮询由 store 自己跑，与路由无关；
 *    重新进入页面/甚至重启前端后，用 /tasks/running 也能把在跑的任务捞回来。
 * 3. 任务结束用全局通知提示，不再强制跳转页面。
 */
import { reactive } from 'vue'
import axios from 'axios'
import { ElNotification } from 'element-plus'

export const matchTasks = reactive({
  list: [],    // [{task_id, jd_id, jd_title, status, progress, message, collected, total}]
  timer: null,
})

const POLL_MS = 1500

export function isRunning(t) {
  return t && (t.status === 'pending' || t.status === 'running')
}

/** 某个岗位当前是否有指定类型的任务在跑 */
export function runningForJd(jdId, type = 'match_jd') {
  return matchTasks.list.find(
    (t) => t.jd_id === jdId && (t.type || 'match_jd') === type && isRunning(t)
  ) || null
}

/** 所有在跑的任务 */
export function activeTasks() {
  return matchTasks.list.filter(isRunning)
}

function track(task) {
  const exist = matchTasks.list.find((t) => t.task_id === task.task_id)
  if (exist) {
    Object.assign(exist, task)
  } else {
    matchTasks.list.push({ progress: 0, status: 'pending', message: '任务已创建', ...task })
  }
}

/**
 * 发起某岗位的匹配。返回 {task_id, jd_id, jd_title}
 * 后端对同一岗位做了防重：已有任务在跑时直接复用同一个 task_id。
 */
export async function startMatch(jd) {
  const res = await axios.post('/api/v1/matching/jd', { jd_id: jd.id })
  const d = res.data.data || {}
  track({
    task_id: d.task_id,
    type: 'match_jd',
    jd_id: d.jd_id ?? jd.id,
    jd_title: d.jd_title || jd.title,
    status: 'pending',
    progress: 0,
    message: '排队中…',
  })
  ensurePolling()
  return d
}

/**
 * 发起某岗位暂存库的 AI 筛选（V2.4）
 */
export async function startScreen(jd) {
  const res = await axios.post(`/api/v1/staging/${jd.id}/screen`)
  const d = res.data.data || {}
  track({
    task_id: d.task_id,
    type: 'screen_jd',
    jd_id: d.jd_id ?? jd.id,
    jd_title: d.jd_title || jd.title,
    status: 'pending',
    progress: 0,
    message: '排队中…',
  })
  ensurePolling()
  return d
}

/** 启动轮询（幂等） */
export function ensurePolling() {
  if (matchTasks.timer) return
  matchTasks.timer = setInterval(poll, POLL_MS)
  poll()
}

function stopPollingIfIdle() {
  if (activeTasks().length === 0 && matchTasks.timer) {
    clearInterval(matchTasks.timer)
    matchTasks.timer = null
  }
}

async function poll() {
  const actives = activeTasks()
  if (!actives.length) {
    stopPollingIfIdle()
    return
  }
  await Promise.all(actives.map(async (t) => {
    try {
      const r = await axios.get(`/api/v1/tasks/${t.task_id}`)
      const d = r.data.data || {}
      Object.assign(t, {
        status: d.status,
        progress: d.progress,
        message: d.message,
        jd_title: d.jd_title || t.jd_title,
        collected: d.collected,
        total: d.total,
        counts: d.counts,
        error: d.error,
      })
      if (d.status === 'completed' || d.status === 'failed') finish(t, d)
    } catch (e) {
      const code = e?.response?.status
      t.status = 'failed'
      t.message = code === 404 ? '任务已失效（服务重启）' : '进度查询失败'
      t.error = t.message
      finish(t, { status: 'failed', error: t.message })
    }
  }))
  stopPollingIfIdle()
}

function finish(t, d) {
  if (t.notified) return
  t.notified = true
  const isScreen = t.type === 'screen_jd'
  if (d.status === 'completed') {
    const counts = t.counts || d.counts || {}
    const message = isScreen
      ? `S/A ${(counts.S || 0) + (counts.A || 0)} 人进候选人库，B ${counts.B || 0} 人进人才库，C ${counts.C || 0} 人进甄别库`
      : `已归集 ${d.collected ?? 0} 份简历到该职位，可点职位卡片查看`
    ElNotification({
      title: `「${t.jd_title}」${isScreen ? 'AI 筛选完成' : '匹配完成'}`,
      message,
      type: 'success',
      duration: 8000,
    })
  } else {
    ElNotification({
      title: `「${t.jd_title}」${isScreen ? 'AI 筛选失败' : '匹配失败'}`,
      message: d.error || '未知错误',
      type: 'error',
      duration: 10000,
    })
  }
  // 通知各页面重新拉数据（候选人看板、职位候选人数量等）
  window.dispatchEvent(new CustomEvent('app:refresh'))
}

/** 页面加载时把后端仍在跑的任务捞回来继续跟踪 */
export async function bootstrapTasks() {
  try {
    const r = await axios.get('/api/v1/tasks/running')
    const list = r.data.data || []
    for (const t of list) {
      if (!['match_jd', 'screen_jd'].includes(t.type)) continue
      if (isRunning(t)) {
        track({
          task_id: t.task_id,
          type: t.type,
          jd_id: t.jd_id,
          jd_title: t.jd_title,
          status: t.status,
          progress: t.progress,
          message: t.message,
          counts: t.counts,
        })
      }
    }
    if (activeTasks().length) ensurePolling()
  } catch (e) {
    // 后端未就绪时静默
  }
}

/** 把已结束的任务从列表里清掉（用户点掉提示） */
export function clearFinished() {
  matchTasks.list = matchTasks.list.filter(isRunning)
}
