import { defineStore } from 'pinia'
import { taskApi } from '../api'

export const useResumeStore = defineStore('resume', {
  state: () => ({
    resumes: [],
    total: 0,
    loading: false,
    page: 1,
    pageSize: 20
  }),
  actions: {
    async load() {
      this.loading = true
      try {
        const { resumeApi } = await import('../api')
        const res = await resumeApi.list({ page: this.page, page_size: this.pageSize })
        this.resumes = res.data.items
        this.total = res.data.total
      } finally {
        this.loading = false
      }
    }
  }
})

export const useTaskStore = defineStore('task', {
  state: () => ({
    activeTask: null,
    pollingTimer: null
  }),
  actions: {
    startPolling(taskId, onUpdate, onComplete) {
      this.stopPolling()
      const poll = async () => {
        try {
          const res = await taskApi.get(taskId)
          this.activeTask = res.data
          onUpdate?.(res.data)
          if (res.data.status === 'completed' || res.data.status === 'failed') {
            this.stopPolling()
            onComplete?.(res.data)
          }
        } catch (e) {
          this.stopPolling()
        }
      }
      poll()
      this.pollingTimer = setInterval(poll, 1000)
    },
    stopPolling() {
      if (this.pollingTimer) {
        clearInterval(this.pollingTimer)
        this.pollingTimer = null
      }
    }
  }
})
