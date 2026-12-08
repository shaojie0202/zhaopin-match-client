import axios from 'axios'
import { ElMessage } from 'element-plus'

const request = axios.create({
  baseURL: '/api/v1',
  timeout: 300000
})

request.interceptors.response.use(
  response => {
    const data = response.data
    if (data.code && data.code !== 200) {
      ElMessage.error(data.message || '请求失败')
      return Promise.reject(data)
    }
    return data
  },
  error => {
    const msg = error.response?.data?.message || error.message || '网络错误'
    ElMessage.error(msg)
    return Promise.reject(error)
  }
)

// 简历 API
export const resumeApi = {
  list: (params) => request.get('/resumes', { params }),
  import: (files, jdId, sourceChannel) => {
    const form = new FormData()
    files.forEach(f => form.append('files', f))
    if (jdId) form.append('jd_id', jdId)
    if (sourceChannel) form.append('source_channel', sourceChannel)
    return request.post('/resumes/import', form, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
  },
  get: (id) => request.get(`/resumes/${id}`),
  reparse: () => request.post('/resumes/reparse'),
  detectSources: (opts = {}) => request.post('/resumes/sources/detect', opts),
  setSource: (id, channel) => request.patch(`/resumes/${id}/source`, { channel }),
  updateTags: (id, tags) => request.put(`/resumes/${id}/tags`, { tags }),
  // 删除：连带清原件、匹配结果、去重分组项；有面试记录默认拒绝（force 才会连面试一起删）
  delete: (id, force = false) => request.delete(`/resumes/${id}`, { params: { force } }),
  deletePreview: (ids) => request.post('/resumes/delete-preview', { ids }),
  batchDelete: (ids, force = false) => request.post('/resumes/batch-delete', { ids, force })
}

// JD API
export const jdApi = {
  list: () => request.get('/jds'),
  get: (id) => request.get(`/jds/${id}`),
  create: (data) => request.post('/jds', data),
  update: (id, data) => request.put(`/jds/${id}`, data),
  delete: (id) => request.delete(`/jds/${id}`)
}

// 匹配 API
export const matchApi = {
  matchJD: (jdId) => request.post('/matching/jd', { jd_id: jdId }),
  getResults: (taskId) => request.get(`/matching/jd/${taskId}/results`),
  findSimilar: (resumeId) => request.post('/matching/similar', { resume_id: resumeId })
}

// 去重 API
export const dedupeApi = {
  scan: () => request.post('/dedupe/scan'),
  getResults: () => request.get('/dedupe/results'),
  getTask: (taskId) => request.get(`/dedupe/task/${taskId}`),
  confirm: (data) => request.post('/dedupe/confirm', data),
  pending: () => request.get('/dedupe/pending'),
  getGroup: (id) => request.get(`/dedupe/groups/${id}`),
  confirmGroup: (id, data) => request.post(`/dedupe/groups/${id}/confirm`, data),
  crossCheck: () => request.post('/dedupe/cross-check'),
}

// 岗位暂存库 / 分级库 API
export const stagingApi = {
  transfer: (data) => request.post('/library/transfer', data),
  list: (params) => request.get('/staging', { params }),
  summary: () => request.get('/staging/summary'),
  screen: (jdId) => request.post(`/staging/${jdId}/screen`),
  screenResult: (taskId) => request.get(`/staging/${taskId}/screen-result`),
  libraryCounts: () => request.get('/libraries'),
  library: (name, params) => request.get(`/library/${name}`, { params }),
}

// 模型设置 API
export const settingsApi = {
  getModel: () => request.get('/settings/model'),
  updateModel: (data) => request.put('/settings/model', data),
  providers: () => request.get('/settings/model/providers'),
  testModel: () => request.post('/settings/model/test'),
  barsSettings: () => request.get('/bars/settings'),
}

// BARS 判档 API
export const barsApi = {
  card: () => request.get('/bars/card'),
  get: (resumeId, params = {}) => request.get(`/bars/${resumeId}`, { params }),
  evaluate: (resumeId, params = {}) => request.post(`/bars/${resumeId}/evaluate`, null, { params }),
  evaluateAll: (jdId, params = {}) => request.post(`/bars/jd/${jdId}/evaluate-all`, null, { params }),
}

// 任务 API
export const taskApi = {
  get: (taskId) => request.get(`/tasks/${taskId}`),
  // 运行中（含刚结束）的任务，用于切页/重进页面后接上进度
  running: (type) => request.get('/tasks/running', { params: type ? { type } : {} })
}

// 导出 API
export const exportApi = {
  matching: (taskId, format = 'xlsx') => request.get(`/exports/matching/${taskId}`, {
    params: { format }, responseType: 'blob'
  }),
  dedupe: (format = 'xlsx') => request.get('/exports/dedupe', {
    params: { format }, responseType: 'blob'
  })
}

// 月度招聘报告 API（V2.9；V2.11.2 起生成走后台任务）
export const reportApi = {
  months: () => request.get('/reports/months'),
  monthly: (month) => request.get('/reports/monthly', { params: { month } }),
  saved: (month) => request.get('/reports/monthly/saved', { params: { month } }),
  // 生成走后台任务：立即拿到 task_id，再轮询进度。切页不会中断，回来可接上
  generate: (month) => request.post('/reports/monthly/generate', { month }),
  generateStatus: (taskId) =>
    request.get('/reports/monthly/generate/status', { params: { task_id: taskId } }),
  cancelGenerate: (taskId) =>
    request.post('/reports/monthly/generate/cancel', { task_id: taskId })
}

// 岗位面试题库 API（V2.11）：题库挂在岗位下，一岗一套题
export const questionApi = {
  positions: () => request.get('/question-bank/positions'),
  list: (jdId, includeArchived = false) =>
    request.get('/question-bank', { params: { jd_id: jdId, include_archived: includeArchived } }),
  // 生成走后台任务：立即拿到 task_id，再轮询进度。切页不会中断，回来可接上
  generate: (jdId, count = 8, useLlm = true, replace = false) =>
    request.post('/question-bank/generate', { jd_id: jdId, count, use_llm: useLlm, replace }),
  generateStatus: (taskId) =>
    request.get('/question-bank/generate/status', { params: { task_id: taskId } }),
  cancelGenerate: (taskId) =>
    request.post('/question-bank/generate/cancel', { task_id: taskId }),
  create: (data) => request.post('/question-bank', data),
  update: (id, data) => request.patch(`/question-bank/${id}`, data),
  remove: (id) => request.delete(`/question-bank/${id}`)
}

// 人工扣分项（V2.11）：只作评审记录，不改动自动判档分数
export const deductionApi = {
  add: (resumeId, data) => request.post(`/candidates/${resumeId}/deductions`, data),
  remove: (resumeId, index) =>
    request.delete(`/candidates/${resumeId}/deductions`, { params: { index } })
}

export const checkHealth = () => request.get('/health').catch(() => null)

// 数据备份 API（V2.11.6 对外交付）：使用者必须能随时带走数据、随时彻底销毁
export const backupApi = {
  stats: () => request.get('/backup/stats'),
  pack: () => request.get('/backup/pack', { responseType: 'blob' }),
  restore: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request.post('/backup/restore', form, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
  },
  purge: () => request.post('/backup/purge', { confirm: true })
}
