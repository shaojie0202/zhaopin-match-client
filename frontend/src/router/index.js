import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', redirect: '/overview' },
  { path: '/overview', name: 'Overview', component: () => import('../views/Overview.vue'), meta: { title: '概览' } },
  { path: '/pipeline', name: 'Pipeline', component: () => import('../views/Pipeline.vue'), meta: { title: '候选人流程' } },
  { path: '/positions', name: 'Positions', component: () => import('../views/PositionManager.vue'), meta: { title: '职位管理' } },
  // V2.9 一键生成月度招聘报告（调模型撰写）
  { path: '/report/monthly', name: 'MonthlyReport', component: () => import('../views/MonthlyReport.vue'), meta: { title: '月度招聘报告' } },
  { path: '/talent', redirect: '/library/talent' },
  { path: '/resumes', name: 'Resumes', component: () => import('../views/ResumeManager.vue'), meta: { title: '简历管理' } },
  { path: '/interviews', name: 'Interviews', component: () => import('../views/Interviews.vue'), meta: { title: '面试日程' } },
  // V2.11 岗位面试题库：题库、参考答案、评分标准
  { path: '/question-bank', name: 'QuestionBank', component: () => import('../views/QuestionBank.vue'), meta: { title: '面试题库' } },
  { path: '/ai', name: 'AiCapability', component: () => import('../views/AiCapability.vue'), meta: { title: 'AI 能力' } },
  { path: '/logs', name: 'Logs', component: () => import('../views/Logs.vue'), meta: { title: '工作日志' } },
  { path: '/review/:id', name: 'Review', component: () => import('../views/Review.vue'), meta: { title: '候选人评审' } },
  // V2.4 筛重 → 暂存库 → AI 分级入库
  { path: '/dedupe', name: 'Dedupe', component: () => import('../views/DedupeWorkspace.vue'), meta: { title: '简历筛重' } },
  { path: '/staging', name: 'Staging', component: () => import('../views/StagingLibrary.vue'), meta: { title: '岗位暂存库' } },
  { path: '/libraries', redirect: '/library/interview' },
  { path: '/library/interview', name: 'LibraryInterview', component: () => import('../views/GradedLibraries.vue'), meta: { title: '拟面试库 · S/A' } },
  { path: '/library/talent', name: 'LibraryTalent', component: () => import('../views/GradedLibraries.vue'), meta: { title: '人才库 · B' } },
  { path: '/library/screening', name: 'LibraryScreening', component: () => import('../views/GradedLibraries.vue'), meta: { title: '甄别库 · C' } },
  { path: '/settings', name: 'Settings', component: () => import('../views/ModelSettings.vue'), meta: { title: '模型设置' } },
  // V2.11.6 对外交付：数据备份 / 恢复 / 销毁——使用者必须能带走并销毁自己的数据
  { path: '/data', name: 'DataManagement', component: () => import('../views/DataManagement.vue'), meta: { title: '数据管理' } },
  // V2.11.5 简历库 ↔ 岗位匹配：此前 /match 被重定向到 /pipeline，功能在界面上没有入口
  { path: '/match', name: 'Match', component: () => import('../views/MatchWorkspace.vue'), meta: { title: '简历匹配' } },
  // 旧路径兼容
  { path: '/jds', redirect: '/positions' },
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
