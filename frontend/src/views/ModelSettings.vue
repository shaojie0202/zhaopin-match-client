<template>
  <div class="page">
    <div class="page-head">
      <div>
        <div class="page-title">模型设置</div>
        <div class="page-sub">选择本地 Ollama 模型或云端 OpenAI 兼容 API。默认使用本地模型，数据不出本机；切换后立即对 JD 生成、简历抽取、匹配理由生效。</div>
      </div>
      <el-tag :type="form.model_provider === 'local' ? 'success' : 'primary'" size="large">
        {{ form.model_provider === 'local' ? '当前：本地模型' : '当前：云端 API' }}
      </el-tag>
    </div>

    <div class="card">
      <div class="section-title">1. 选择模型来源</div>
      <div class="providers">
        <div
          v-for="p in providers"
          :key="p.value"
          class="provider"
          :class="{ active: form.model_provider === p.value }"
          @click="form.model_provider = p.value"
        >
          <div class="radio-dot"></div>
          <div>
            <div class="p-name">{{ p.label }}</div>
            <div class="p-hint">{{ p.hint }}</div>
          </div>
        </div>
      </div>

      <template v-if="form.model_provider === 'local'">
        <div class="section-title">2. 本地 Ollama 配置</div>
        <el-form label-width="130px" class="form">
          <el-form-item label="服务地址">
            <el-input v-model="form.local_base_url" placeholder="http://localhost:11434" />
          </el-form-item>
          <el-form-item label="模型名称">
            <el-input v-model="form.local_model" placeholder="qwen2.5:7b" />
          </el-form-item>
        </el-form>
        <div class="tip">需先在本机启动 Ollama，并拉取对应模型：<code>ollama pull qwen2.5:7b</code></div>
      </template>

      <template v-else>
        <div class="section-title">2. 云端 API 配置（OpenAI 兼容）</div>
        <el-form label-width="130px" class="form">
          <el-form-item label="API 地址">
            <el-input v-model="form.cloud_base_url" placeholder="https://api.deepseek.com/v1" />
          </el-form-item>
          <el-form-item label="API 密钥">
            <el-input v-model="form.cloud_api_key" type="password" show-password placeholder="sk-..." />
          </el-form-item>
          <el-form-item label="模型名称">
            <el-input v-model="form.cloud_model" placeholder="deepseek-chat" />
          </el-form-item>
        </el-form>
        <div class="tip">
          兼容 DeepSeek、通义千问、Kimi、OpenAI 等提供 <code>/chat/completions</code> 接口的服务。
          密钥仅保存在本机数据目录，不上传任何外部服务。
        </div>
      </template>

      <div class="section-title">3. BARS 判档引擎</div>
      <div class="providers">
        <div
          v-for="e in engines"
          :key="e.value"
          class="provider"
          :class="{ active: form.bars_engine === e.value }"
          @click="form.bars_engine = e.value"
        >
          <div class="radio-dot"></div>
          <div>
            <div class="p-name">{{ e.label }}</div>
            <div class="p-hint">{{ e.hint }}</div>
          </div>
        </div>
      </div>
      <el-form label-width="130px" class="form">
        <el-form-item label="复核阈值">
          <el-input-number v-model="form.bars_confidence_min" :min="0" :max="100" :step="5" />
          <span class="inline-tip">置信度低于该值自动标记「需人工复核」，默认 70</span>
        </el-form-item>
        <el-form-item label="模型复核份数">
          <el-input-number v-model="form.bars_llm_top_n" :min="0" :max="50" :step="1" />
          <span class="inline-tip">混合模式下按规则分排序，前 N 名再交模型按评分卡复核</span>
        </el-form-item>
      </el-form>
      <div class="tip">
        BARS 判档结果会写回每份简历：档位矩阵、逐维证据、置信度三信号、硬门槛检查，评审页可直接查看与重算。
      </div>

      <div class="actions">
        <el-button type="primary" :loading="saving" @click="save">保存设置</el-button>
        <el-button :loading="testing" :icon="Connection" @click="test">测试连接</el-button>
        <span v-if="testResult" class="test-result" :class="{ bad: !testResult.ok }">
          {{ testResult.message }}<template v-if="testResult.model"> · {{ testResult.model }}</template>
        </span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Connection } from '@element-plus/icons-vue'
import { settingsApi } from '../api'

const providers = ref([])
const engines = ref([
  { value: 'rule', label: '规则判档', hint: '仅按结构化事实判档，快、可离线、确定性最高' },
  { value: 'hybrid', label: '规则 + 模型复核', hint: '规则先判，得分靠前的候选人再由模型按评分卡复核并引用原文' },
  { value: 'llm', label: '全部模型判档', hint: '每份简历都走模型，最贴合原文语义，耗时较长' },
])
const form = reactive({
  model_provider: 'local',
  local_base_url: '',
  local_model: '',
  cloud_base_url: '',
  cloud_api_key: '',
  cloud_model: '',
  bars_engine: 'hybrid',
  bars_confidence_min: 70,
  bars_llm_top_n: 8,
})
const saving = ref(false)
const testing = ref(false)
const testResult = ref(null)

async function load() {
  const [cfg, ps, bs] = await Promise.all([
    settingsApi.getModel(), settingsApi.providers(), settingsApi.barsSettings(),
  ])
  const d = cfg.data
  Object.assign(form, {
    model_provider: d.model_provider,
    local_base_url: d.local_base_url,
    local_model: d.local_model,
    cloud_base_url: d.cloud_base_url,
    cloud_api_key: d.cloud_api_key,
    cloud_model: d.cloud_model,
    bars_engine: d.bars_engine || 'hybrid',
    bars_confidence_min: d.bars_confidence_min ?? 70,
    bars_llm_top_n: d.bars_llm_top_n ?? 8,
  })
  providers.value = ps.data || []
  if (bs?.data?.engines?.length) engines.value = bs.data.engines
}

async function save() {
  saving.value = true
  try {
    const res = await settingsApi.updateModel({ ...form })
    ElMessage.success('设置已保存')
    const d = res.data
    form.cloud_api_key = d.cloud_api_key
  } finally {
    saving.value = false
  }
}

async function test() {
  testing.value = true
  testResult.value = null
  try {
    await save()
    const res = await settingsApi.testModel()
    testResult.value = res.data
    if (res.data.ok) ElMessage.success('模型连接正常')
    else ElMessage.error(res.data.message)
  } catch (e) {
    testResult.value = { ok: false, message: '测试失败' }
  } finally {
    testing.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.page { padding: 4px 2px 40px; }
.page-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; margin-bottom: 16px; }
.page-title { font-size: 20px; font-weight: 600; color: var(--tx-1); }
.page-sub { font-size: 13px; color: var(--tx-3); margin-top: 6px; max-width: 850px; line-height: 1.6; }
.card { background: var(--bg-card); border: 1px solid var(--bd); border-radius: 10px; padding: 20px; max-width: 860px; }
.section-title { font-size: 14px; font-weight: 600; color: var(--tx-2); margin: 6px 0 14px; }
.section-title:not(:first-child) { margin-top: 26px; }
.providers { display: flex; gap: 12px; }
.provider { flex: 1; border: 1px solid var(--bd); border-radius: 9px; padding: 14px 16px; display: flex; gap: 12px; align-items: flex-start; cursor: pointer; background: var(--bg-card-2); }
.provider.active { border-color: var(--blue, #4a7cff); background: var(--bg-card); }
.radio-dot { width: 16px; height: 16px; border-radius: 50%; border: 2px solid var(--bd); margin-top: 3px; flex-shrink: 0; }
.provider.active .radio-dot { border-color: var(--blue, #4a7cff); background: var(--blue, #4a7cff); box-shadow: inset 0 0 0 3px var(--bg-card); }
.p-name { font-size: 14px; font-weight: 600; color: var(--tx-1); }
.p-hint { font-size: 12px; color: var(--tx-3); margin-top: 5px; line-height: 1.5; }
.form { max-width: 620px; }
.tip { font-size: 12px; color: var(--tx-3); line-height: 1.8; background: var(--bg-card-2); padding: 10px 14px; border-radius: 7px; }
code { color: var(--blue, #4a7cff); }
.actions { display: flex; align-items: center; gap: 12px; margin-top: 24px; padding-top: 18px; border-top: 1px solid var(--bd); }
.inline-tip { margin-left: 12px; font-size: 11.5px; color: var(--tx-3); }
.test-result { font-size: 12px; color: var(--success, #67c23a); }
.test-result.bad { color: var(--danger, #f56c6c); }
</style>
