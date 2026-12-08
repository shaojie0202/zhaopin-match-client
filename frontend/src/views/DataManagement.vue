<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">数据管理</div>
        <div class="page-sub">你的简历数据全部保存在这台电脑上，随时可以带走，也可以彻底销毁</div>
      </div>
    </div>

    <!-- 数据概况 -->
    <div class="card">
      <div class="card-title">数据概况</div>
      <div class="stat-row" v-loading="loading">
        <div class="stat">
          <div class="stat-num">{{ stats.resume_count ?? '—' }}</div>
          <div class="stat-label">份简历文件</div>
        </div>
        <div class="stat">
          <div class="stat-num">{{ stats.total_size_human || '—' }}</div>
          <div class="stat-label">占用空间</div>
        </div>
        <div class="stat">
          <div class="stat-num">{{ stats.db_size ? (stats.db_size / 1024 / 1024).toFixed(1) + 'MB' : '—' }}</div>
          <div class="stat-label">数据库</div>
        </div>
        <div class="stat wide">
          <div class="stat-path" :title="stats.data_dir">{{ stats.data_dir }}</div>
          <div class="stat-label">数据存放位置</div>
        </div>
      </div>
    </div>

    <!-- 备份与恢复 -->
    <div class="card">
      <div class="card-title">备份与恢复</div>
      <div class="row-item">
        <div class="row-text">
          <div class="row-title">导出完整备份</div>
          <div class="row-desc">
            把数据库、简历原文件、判档明细全部打包成一个 zip。换电脑、离职交接、
            或者你只是想要一份自己的底，都用得上。
          </div>
        </div>
        <el-button :icon="Download" :loading="downloading" @click="doBackup">导出备份包</el-button>
      </div>

      <el-divider />

      <div class="row-item">
        <div class="row-text">
          <div class="row-title">从备份包恢复</div>
          <div class="row-desc">
            选择之前导出的 zip 恢复数据。恢复前系统会自动把当前数据另存一份，
            恢复出问题可以回退。
          </div>
        </div>
        <input ref="fileInput" type="file" accept=".zip" style="display: none" @change="doRestore" />
        <el-button :icon="Upload" :loading="restoring" @click="$refs.fileInput.click()">选择备份包恢复</el-button>
      </div>
    </div>

    <!-- 销毁 -->
    <div class="card danger-card">
      <div class="card-title">销毁数据</div>
      <div class="row-item">
        <div class="row-text">
          <div class="row-title">清空全部业务数据</div>
          <div class="row-desc">
            删除所有简历文件与全部记录（职位、匹配结果、面试记录等）。
            <b>此操作不可撤销</b>。模型配置会保留。清空前建议先导出备份。
          </div>
        </div>
        <el-button type="danger" plain :icon="Delete" :loading="purging" @click="doPurge">
          清空数据
        </el-button>
      </div>
    </div>

    <!-- 数据说明 -->
    <div class="card">
      <div class="card-title">关于你的数据</div>
      <ul class="privacy-list">
        <li>简历、判档结果、面试记录<b>只保存在这台电脑</b>，不上传到任何服务器。</li>
        <li>软件本身不做数据收集、不上报使用统计、没有隐藏的后台连接。</li>
        <li>如果你启用了云端大模型（如 DeepSeek、通义千问），<b>只有参与打分的那部分简历文本</b>会发给你填的服务商，用于生成评价理由。这是可选功能，关闭后全部处理都在本地完成。</li>
        <li>卸载软件不会自动删除数据。数据在安装目录的 <code>data</code> 文件夹里，卸载后请手动清理，或先用上面的「导出备份」留底。</li>
        <li>简历里的姓名、电话、邮箱以<b>明文</b>存在本机数据库里（为了能检索和导出）。请给这台电脑设开机密码。</li>
      </ul>
      <div class="lic-note">
        使用本软件处理候选人简历时，请你履行告知同意、最小必要、留存期限等义务，
        并以人工复核作为录用判断依据。完整条款见安装目录
        <code>docs\使用许可与数据处理说明.md</code>。
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Download, Upload, Delete } from '@element-plus/icons-vue'
import { backupApi } from '../api'

const loading = ref(false)
const downloading = ref(false)
const restoring = ref(false)
const purging = ref(false)
const stats = reactive({})
const fileInput = ref(null)

onMounted(load)

async function load() {
  loading.value = true
  try {
    const res = await backupApi.stats()
    Object.assign(stats, res.data || {})
  } catch (e) {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

async function doBackup() {
  downloading.value = true
  try {
    const res = await backupApi.pack()
    const blob = res.data instanceof Blob ? res.data : new Blob([res.data])
    const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
    saveBlob(blob, `localai_recruit_backup_${stamp}.zip`)
    ElMessage.success('备份包已下载')
  } catch (e) {
    // 拦截器已提示
  } finally {
    downloading.value = false
  }
}

async function doRestore(e) {
  const file = e.target.files?.[0]
  e.target.value = ''   // 允许重复选同一个文件
  if (!file) return
  try {
    await ElMessageBox.confirm(
      '恢复会覆盖当前数据。当前数据会先自动另存一份备份，可回退。确定继续吗？',
      '确认恢复',
      { type: 'warning', confirmButtonText: '确定恢复', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  restoring.value = true
  try {
    const res = await backupApi.restore(file)
    ElMessage.success(res.message || '恢复完成')
    load()
  } catch (e) {
    // 拦截器已提示
  } finally {
    restoring.value = false
  }
}

async function doPurge() {
  try {
    await ElMessageBox.confirm(
      '将删除全部简历文件和业务记录，此操作不可撤销。模型配置会保留。建议先导出备份。',
      '确认清空全部数据',
      { type: 'error', confirmButtonText: '我确认清空', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  purging.value = true
  try {
    const res = await backupApi.purge()
    ElMessage.success(res.message || '已清空')
    load()
  } catch (e) {
    // 拦截器已提示
  } finally {
    purging.value = false
  }
}
</script>

<style scoped>
.stat-row {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}

.stat {
  flex: 0 0 130px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--bg-card-2);
}

.stat.wide {
  flex: 1 1 260px;
  min-width: 0;
}

.stat-num {
  font-size: 22px;
  font-weight: 500;
  line-height: 1.2;
  color: var(--tx-1);
}

.stat-label {
  margin-top: 4px;
  font-size: 12px;
  color: var(--tx-2);
}

.stat-path {
  font-size: 12px;
  color: var(--tx-2);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  direction: rtl;
  text-align: left;
}

.row-item {
  display: flex;
  align-items: flex-start;
  gap: 16px;
}

.row-text {
  flex: 1;
  min-width: 0;
}

.row-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--tx-1);
}

.row-desc {
  margin-top: 4px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--tx-2);
}

.danger-card {
  border-color: var(--red);
}

.privacy-list {
  margin: 0;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.9;
  color: var(--tx-2);
}

.privacy-list b {
  color: var(--tx-1);
  font-weight: 500;
}

.privacy-list code {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-inset);
  font-size: 12px;
}

.lic-note {
  margin-top: 12px;
  padding: 11px 13px;
  border-radius: var(--radius-sm);
  background: var(--bg-inset);
  border: 1px solid var(--line);
  font-size: 12px;
  line-height: 1.75;
  color: var(--tx-2);
}

.lic-note code {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-card-2);
  font-size: 11.5px;
}
</style>
