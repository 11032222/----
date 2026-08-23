<template>
  <div class="codex-settings">
    <!-- 左侧分类导航 -->
    <aside class="settings-nav">
      <div class="nav-list">
        <button
          v-for="cat in categories"
          :key="cat.id"
          class="nav-item"
          :class="{ active: section === cat.id }"
          @click="section = cat.id"
        >
          <el-icon :size="16"><component :is="cat.icon" /></el-icon>
          <span>{{ cat.label }}</span>
        </button>
      </div>
    </aside>

    <!-- 右侧设置面板 -->
    <section class="settings-content">
      <!-- ===== 常规 ===== -->
      <template v-if="section === 'general'">
        <header class="content-head">
          <h2>常规</h2>
          <p>账号信息与投递演示设置</p>
        </header>

        <div class="settings-block">
          <h3 class="block-title">账号信息</h3>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">用户名</span><span class="row-desc">登录账号，不可修改</span></div>
            <el-input :model-value="store.user?.username" disabled class="row-control" />
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">真实姓名</span><span class="row-desc">用于简历与投递邮件署名</span></div>
            <el-input v-model="userForm.real_name" class="row-control" placeholder="请输入真实姓名" />
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">邮箱</span><span class="row-desc">接收投递相关通知</span></div>
            <el-input v-model="userForm.email" class="row-control" placeholder="you@example.com" />
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">手机号</span><span class="row-desc">招聘方联系方式</span></div>
            <el-input v-model="userForm.phone" class="row-control" placeholder="请输入手机号" />
          </div>
          <div class="setting-row actions-row">
            <div class="row-info"><span class="row-label">保存</span><span class="row-desc">保存以上账号修改</span></div>
            <el-button type="primary" :loading="saving" @click="handleSave">保存信息</el-button>
          </div>
        </div>

        <div class="settings-block">
          <h3 class="block-title">投递演示</h3>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">投递模式</span><span class="row-desc">邮件发送方式</span></div>
            <el-tag type="success" size="default">{{ mailModeText }}</el-tag>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">SMTP 服务器</span><span class="row-desc">api/.env 中配置</span></div>
            <span class="row-value">{{ smtpHost || '-' }}</span>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">发件邮箱</span><span class="row-desc">投递邮件发件人</span></div>
            <span class="row-value">{{ smtpUser || '-' }}</span>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">演示收件箱</span><span class="row-desc">所有投递邮件将发送到此邮箱</span></div>
            <b class="row-value">{{ demoInbox || '-' }}</b>
          </div>
          <el-alert
            type="success"
            :closable="false"
            show-icon
            title="所有投递邮件将发送至演示收件箱。SMTP 配置在 api/.env 中维护，修改后需重启后端。"
          />
        </div>
      </template>

      <!-- ===== 模型服务 ===== -->
      <template v-else-if="section === 'model'">
        <header class="content-head model-content-head">
          <h2>模型</h2>
          <p>填入各提供方的 API 密钥即可使用其模型。</p>
        </header>

        <div class="model-provider-list">
          <article v-for="cfg in configs" :key="cfg.id" class="model-provider-card">
            <div class="model-provider-name">
              <strong>{{ configDisplayName(cfg) }}</strong>
              <span
                class="provider-state-dot"
                :class="cfg.is_active && isConfigReady(cfg) ? 'ready' : 'muted'"
                :title="cfg.is_active ? (isConfigReady(cfg) ? '当前使用，配置完整' : '当前使用，配置不完整') : '未启用'"
              ><span class="sr-only">{{ cfg.is_active ? '当前使用' : '未启用' }}</span></span>
            </div>
            <div class="model-provider-actions">
              <button
                type="button"
                class="model-outline-button model-test-button"
                :disabled="testingConfigId === cfg.id"
                :aria-busy="testingConfigId === cfg.id"
                @click="handleTestConfig(cfg)"
              >{{ testingConfigId === cfg.id ? '测试中…' : '测试' }}</button>
              <button type="button" class="model-outline-button" @click="editConfig(cfg)">编辑</button>
            </div>
          </article>
        </div>

        <section v-if="editorOpen" class="model-editor-card" aria-label="模型提供方配置">
          <div class="model-basic-fields">
            <div class="model-field provider-select-field">
              <label for="model-provider">提供方</label>
              <el-select id="model-provider" v-model="preset" filterable @change="selectProvider" placeholder="选择提供方">
                <el-option v-for="p in providerList" :key="p.id" :label="p.label" :value="p.id" />
              </el-select>
            </div>

            <div class="model-field">
              <label for="model-api-key">API 密钥</label>
              <el-input
                id="model-api-key"
                v-model="modelForm.api_key"
                type="password"
                show-password
                autocomplete="new-password"
                :placeholder="modelForm.api_key_masked ? `已配置 ${modelForm.api_key_masked}，留空保持不变` : (isLocalEndpoint ? '本机服务可以留空' : '输入 API 密钥')"
                :aria-invalid="!!fieldErrors.api_key"
                aria-describedby="api-key-field-error"
              />
              <span v-if="fieldErrors.api_key" id="api-key-field-error" class="field-error" role="alert">{{ fieldErrors.api_key }}</span>
            </div>
          </div>

          <button
            type="button"
            class="custom-settings-toggle"
            :aria-expanded="customSettingsOpen"
            aria-controls="custom-model-settings"
            @click="customSettingsOpen = !customSettingsOpen"
          >
            <span class="disclosure-arrow" :class="{ open: customSettingsOpen }" aria-hidden="true">›</span>
            <span>自定义设置</span>
          </button>

          <div v-if="customSettingsOpen" id="custom-model-settings" class="custom-model-settings">
            <div class="model-field">
              <label for="model-base-url">API 地址</label>
              <el-input
                id="model-base-url"
                v-model="modelForm.base_url"
                :placeholder="currentPreset.base_url || 'https://api.example.com/v1'"
                :aria-invalid="!!fieldErrors.base_url"
                aria-describedby="base-url-field-error"
              />
              <span v-if="fieldErrors.base_url" id="base-url-field-error" class="field-error" role="alert">{{ fieldErrors.base_url }}</span>
            </div>

            <div class="model-catalog">
              <div class="model-catalog-head">
                <div>
                  <b>模型</b>
                  <span>每套配置使用一个默认模型</span>
                </div>
                <div class="catalog-actions">
                  <button type="button" class="model-text-button" @click="restoreDefaultModel">恢复默认模型</button>
                  <button type="button" class="model-text-button" :disabled="testingModel" @click="handleTestModel">
                    {{ testingModel ? '检测中…' : '检测连接' }}
                  </button>
                </div>
              </div>
              <div class="model-catalog-row">
                <el-select
                  id="model-id"
                  v-model="modelForm.model"
                  filterable
                  allow-create
                  default-first-option
                  placeholder="模型 ID"
                  :aria-invalid="!!fieldErrors.model"
                  aria-describedby="model-field-error"
                >
                  <el-option v-for="m in currentModels" :key="m" :label="m" :value="m" />
                </el-select>
                <span class="model-protocol-name">{{ protocolShortLabel }}</span>
              </div>
              <span v-if="fieldErrors.model" id="model-field-error" class="field-error" role="alert">{{ fieldErrors.model }}</span>
            </div>

            <div class="model-optional-grid">
              <div class="model-field">
                <label for="model-config-name">配置名称</label>
                <el-input id="model-config-name" v-model="configName" placeholder="例如：DeepSeek 工作账号" />
              </div>
              <div class="model-field">
                <label for="model-protocol">接口协议</label>
                <el-select id="model-protocol" v-model="modelForm.protocol">
                  <el-option v-for="proto in PROTOCOLS" :key="proto.value" :label="proto.label" :value="proto.value" />
                </el-select>
              </div>
              <div class="model-field">
                <label for="model-asr">语音转写模型</label>
                <el-input id="model-asr" v-model="modelForm.asr_model" placeholder="whisper-1" />
              </div>
              <div class="model-field model-enabled-field">
                <label>启用此配置</label>
                <div class="enabled-control"><el-switch v-model="modelForm.enabled" /><span>{{ modelForm.enabled ? '已启用' : '已停用' }}</span></div>
              </div>
            </div>
          </div>

          <div v-if="modelTestResult" class="diagnostic-result" :class="{ success: modelTestResult.ok }" :role="modelTestResult.ok ? 'status' : 'alert'" aria-live="polite">
            <div class="diagnostic-head">
              <div><b>{{ modelTestResult.ok ? '连接检测通过' : '连接检测未通过' }}</b><span v-if="modelTestResult.phase"> · {{ diagnosticPhaseLabel(modelTestResult.phase) }}</span></div>
              <span v-if="modelTestResult.latency_ms">{{ modelTestResult.latency_ms }} ms</span>
            </div>
            <p v-if="modelTestResult.error" class="diagnostic-error">{{ modelTestResult.error }}</p>
            <p v-else class="diagnostic-reply">模型回复：{{ modelTestResult.reply }}</p>
            <div v-if="modelTestResult.steps?.length" class="diagnostic-steps">
              <div v-for="step in modelTestResult.steps" :key="step.key" class="diagnostic-step" :class="step.status">
                <span class="diagnostic-icon" aria-hidden="true">{{ step.status === 'success' ? '✓' : step.status === 'failed' ? '!' : '·' }}</span>
                <div><b>{{ step.label }}</b><span>{{ step.message }}</span></div>
              </div>
            </div>
          </div>

          <div class="model-editor-footer">
            <div class="model-footer-secondary">
              <button v-if="editingId && !isEditingActive" type="button" class="model-text-button" @click="handleActivate(editingId)">设为当前</button>
              <button v-if="editingId" type="button" class="model-text-button danger" @click="handleDeleteConfig(currentEditingConfig)">删除配置</button>
            </div>
            <div class="model-footer-actions">
              <button type="button" class="model-outline-button" @click="closeModelEditor">取消</button>
              <button type="button" class="model-save-button" :disabled="savingModel || !canSaveModel" @click="handleSaveModel">
                {{ savingModel ? '保存中…' : '保存' }}
              </button>
            </div>
          </div>
          <p v-if="!canSaveModel" class="model-save-hint">{{ saveDisabledReason }}</p>
        </section>

        <div v-else class="add-provider-grid">
          <button type="button" class="add-provider-button" @click="openModelEditor(false)"><span aria-hidden="true">＋</span>添加提供方</button>
          <button type="button" class="add-provider-button" @click="openModelEditor(true)"><span aria-hidden="true">＋</span>添加自定义提供方</button>
        </div>
      </template>

      <!-- ===== 系统 ===== --><!-- ===== 系统 ===== -->
      <template v-else-if="section === 'system'">
        <header class="content-head">
          <h2>系统</h2>
          <p>运行状态与环境信息</p>
        </header>

        <div class="settings-block">
          <div class="setting-row">
            <div class="row-info"><span class="row-label">数据库</span><span class="row-desc">当前数据存储引擎</span></div>
            <el-tag size="default" :type="status.database === 'mysql' ? 'success' : 'warning'">
              {{ status.database === 'mysql' ? 'MySQL' : 'SQLite（开发库）' }}
            </el-tag>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">LLM 引擎</span><span class="row-desc">大模型接入状态</span></div>
            <el-tag size="default" :type="status.llm_available ? 'success' : 'info'">
              {{ status.llm_available ? `已接入（${status.llm_model}）` : '未配置（规则引擎模式）' }}
            </el-tag>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">匹配 / 解析引擎</span><span class="row-desc">智能能力组合</span></div>
            <span class="row-value">{{ status.llm_available ? 'LLM Agent + 规则引擎' : '规则引擎' }}</span>
          </div>
          <el-alert
            type="info"
            :closable="false"
            show-icon
            title="在 .env 中配置 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL 后重启后端即可启用 LLM Agent（支持通义千问、GLM-4 等 OpenAI 兼容接口）。"
          />
        </div>
      </template>

      <!-- ===== 关于 ===== -->
      <template v-else>
        <header class="content-head">
          <h2>关于</h2>
          <p>JobFlow 版本与简介</p>
        </header>

        <div class="settings-block">
          <div class="about-hero">
            <div class="about-logo"><el-icon :size="26"><Briefcase /></el-icon></div>
            <div>
              <div class="about-name">JobFlow <el-tag size="small" effect="plain">v1.1.0</el-tag></div>
              <div class="about-sub">智能求职辅助系统</div>
            </div>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">简介</span></div>
            <p class="about-text">
              上传简历建立求职画像 → 从平台发现岗位 → 匹配分析 → 邮箱投递简历 → 看板跟踪投递状态 → 面试管理，形成完整求职闭环。
            </p>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">技术栈</span><span class="row-desc">前端 / 后端 / 桌面容器</span></div>
            <span class="row-value">Vue3 · Element Plus · FastAPI · Electron</span>
          </div>
          <div class="setting-row">
            <div class="row-info"><span class="row-label">数据来源</span><span class="row-desc">平台岗位采集适配器</span></div>
            <span class="row-value">智联招聘 · BOSS直聘 · 模拟数据</span>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Briefcase, DataAnalysis, InfoFilled, Monitor, User } from '@element-plus/icons-vue'
import { activateModelConfig, createModelConfig, deleteModelConfig, getMe, getSystemStatus, listModelConfigs, testModelConfig, testModelConfigById, updateModelConfig, updateUser } from '@/api'
import { useUserStore } from '@/stores/user'

const store = useUserStore()
const section = ref('general')

const categories = [
  { id: 'general', label: '通用设置', icon: User },
  { id: 'model', label: '模型', icon: DataAnalysis },
  { id: 'system', label: '系统', icon: Monitor },
  { id: 'about', label: '关于', icon: InfoFilled },
]

const saving = ref(false)
const userForm = reactive({ real_name: '', email: '', phone: '' })
const status = ref({ database: '', llm_available: false, llm_model: null })

const modelForm = reactive({
  protocol: 'openai-compatible', api_key: '', api_key_masked: '',
  base_url: '', model: 'qwen-plus', asr_model: 'whisper-1', enabled: true,
})
const preset = ref('qwen')
const savingModel = ref(false)
const testingModel = ref(false)
const modelTestResult = ref(null)
const fieldErrors = reactive({ name: '', api_key: '', base_url: '', model: '', protocol: '' })
const configs = ref([])
const editingId = ref(null)
const testingConfigId = ref(null)
const configName = ref('模型配置')
const editorOpen = ref(false)
const customSettingsOpen = ref(false)

const PROTOCOLS = [
  { value: 'openai-compatible', label: 'OpenAI 兼容协议', desc: 'Chat Completions，绝大多数服务商都支持' },
  { value: 'anthropic', label: 'Anthropic Messages 协议', desc: 'Claude 官方 /v1/messages 接口' },
  { value: 'gemini', label: 'Google Gemini 协议', desc: 'Gemini generateContent 接口' },
]

const PRESETS = {
  qwen: { protocol: 'openai-compatible', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  glm: { protocol: 'openai-compatible', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4.6' },
  deepseek: { protocol: 'openai-compatible', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-v4-flash' },
  openai: { protocol: 'openai-compatible', base_url: 'https://api.openai.com/v1', model: 'gpt-5.4' },
  claude: { protocol: 'anthropic', base_url: 'https://api.anthropic.com', model: 'claude-sonnet-5' },
  gemini: { protocol: 'gemini', base_url: 'https://generativelanguage.googleapis.com/v1beta', model: 'gemini-3-flash' },
  kimi: { protocol: 'openai-compatible', base_url: 'https://api.moonshot.cn/v1', model: 'kimi-k3' },
  grok: { protocol: 'openai-compatible', base_url: 'https://api.x.ai/v1', model: 'grok-4' },
  mistral: { protocol: 'openai-compatible', base_url: 'https://api.mistral.ai/v1', model: 'mistral-large-latest' },
  ollama: { protocol: 'openai-compatible', base_url: 'http://localhost:11434/v1', model: 'qwen3:8b' },
  openrouter: { protocol: 'openai-compatible', base_url: 'https://openrouter.ai/api/v1', model: 'anthropic/claude-sonnet-5' },
  custom: { protocol: 'openai-compatible', base_url: '', model: '' },
}

const MODEL_OPTIONS = {
  qwen: ['qwen-plus', 'qwen-turbo', 'qwen-max', 'qwen3-max', 'qwen3-235b-a22b'],
  glm: ['glm-4.6', 'glm-4.6-flash', 'glm-4.6-long', 'glm-4.5-air', 'glm-4-flash', 'glm-4-air', 'glm-4-plus'],
  deepseek: ['deepseek-v4-flash', 'deepseek-v4-pro', 'deepseek-chat', 'deepseek-reasoner'],
  openai: ['gpt-5.4', 'gpt-5.2', 'gpt-5-mini', 'gpt-4.1', 'gpt-4.1-mini', 'gpt-4o', 'gpt-4o-mini'],
  claude: ['claude-opus-5', 'claude-sonnet-5', 'claude-haiku-4-5', 'claude-fable-5'],
  gemini: ['gemini-3-pro', 'gemini-3-flash', 'gemini-2.5-pro', 'gemini-2.5-flash'],
  kimi: ['kimi-k3', 'kimi-k2.6', 'kimi-k2.7-code'],
  grok: ['grok-4', 'grok-4-fast', 'grok-4-heavy'],
  mistral: ['mistral-large-latest', 'mistral-medium-latest', 'mistral-small-latest'],
  ollama: ['qwen3:8b', 'llama3.3:70b', 'deepseek-r1:14b', 'mistral:latest'],
  openrouter: ['anthropic/claude-sonnet-5', 'openai/gpt-5.4', 'google/gemini-3-flash', 'deepseek/deepseek-v4-flash', 'meta-llama/llama-3.3-70b-instruct'],
  custom: [],
}

const providerList = [
  { id: 'qwen', label: '通义千问', short: '通', color: 'linear-gradient(135deg,#1677ff,#0ea5e9)', note: '阿里云 DashScope', protocolLabel: 'OpenAI 兼容' },
  { id: 'glm', label: '智谱 GLM', short: 'GLM', color: 'linear-gradient(135deg,#6d28d9,#a855f7)', note: 'BigModel 开放平台', protocolLabel: 'OpenAI 兼容' },
  { id: 'deepseek', label: 'DeepSeek', short: 'DS', color: 'linear-gradient(135deg,#0f766e,#14b8a6)', note: 'DeepSeek 官方 API', protocolLabel: 'OpenAI 兼容' },
  { id: 'openai', label: 'OpenAI', short: 'OA', color: 'linear-gradient(135deg,#111827,#4b5563)', note: 'OpenAI 官方 API', protocolLabel: 'OpenAI 兼容' },
  { id: 'claude', label: 'Claude', short: 'CL', color: 'linear-gradient(135deg,#c2410c,#ea580c)', note: 'Anthropic 官方 API', protocolLabel: 'Anthropic' },
  { id: 'gemini', label: 'Gemini', short: 'GE', color: 'linear-gradient(135deg,#2563eb,#06b6d4)', note: 'Google AI Studio', protocolLabel: 'Gemini' },
  { id: 'kimi', label: 'Kimi', short: 'K2', color: 'linear-gradient(135deg,#111827,#334155)', note: 'Moonshot 月之暗面', protocolLabel: 'OpenAI 兼容' },
  { id: 'grok', label: 'Grok', short: 'X', color: 'linear-gradient(135deg,#1f2937,#6b7280)', note: 'xAI 官方 API', protocolLabel: 'OpenAI 兼容' },
  { id: 'mistral', label: 'Mistral', short: 'MI', color: 'linear-gradient(135deg,#b45309,#f59e0b)', note: 'Mistral AI', protocolLabel: 'OpenAI 兼容' },
  { id: 'ollama', label: 'Ollama', short: 'OL', color: 'linear-gradient(135deg,#047857,#10b981)', note: '本地模型，无需 Key', protocolLabel: 'OpenAI 兼容' },
  { id: 'openrouter', label: 'OpenRouter', short: 'OR', color: 'linear-gradient(135deg,#7c3aed,#a78bfa)', note: '聚合多家模型', protocolLabel: 'OpenAI 兼容' },
  { id: 'custom', label: '自定义', short: '自', color: 'linear-gradient(135deg,#ea580c,#f59e0b)', note: '任意兼容端点', protocolLabel: '自定义' },
]

const currentPreset = computed(() => PRESETS[preset.value] || PRESETS.custom)
const currentModels = computed(() => MODEL_OPTIONS[preset.value] || [])
const isLocalEndpoint = computed(() => /localhost|127\.0\.0\.1|0\.0\.0\.0/i.test(modelForm.base_url || ''))
const isEditingActive = computed(() => {
  const c = configs.value.find((x) => x.id === editingId.value)
  return c ? c.is_active : false
})
const currentEditingConfig = computed(() => configs.value.find((x) => x.id === editingId.value) || null)
const protocolShortLabel = computed(() => PROTOCOLS.find((item) => item.value === modelForm.protocol)?.label || '自定义协议')
const canSaveModel = computed(() => {
  const base = (modelForm.base_url || '').trim()
  const hasKey = !!modelForm.api_key || !!modelForm.api_key_masked || isLocalEndpoint.value
  return /^https?:\/\/[^\s]+$/i.test(base) && !!(modelForm.model || '').trim() && hasKey
})
const saveDisabledReason = computed(() => {
  const base = (modelForm.base_url || '').trim()
  if (!base) return '请先在“自定义设置”中填写 API 地址。'
  if (!/^https?:\/\/[^\s]+$/i.test(base)) return 'API 地址必须是完整的 http(s) 地址。'
  if (!(modelForm.model || '').trim()) return '请先填写模型 ID。'
  if (!modelForm.api_key && !modelForm.api_key_masked && !isLocalEndpoint.value) return '请先填写 API 密钥。'
  return ''
})

function diagnosticPhaseLabel(phase) {
  return ({
    config: '配置校验', endpoint: '接口地址', network: '网络连接',
    auth: '身份认证', http: '服务响应', model: '模型调用', response: '响应解析', success: '全部通过',
  })[phase] || phase
}

function selectProvider(id) {
  preset.value = id
  // 切换提供方后旧密钥通常不再有效，必须明确填写新密钥，避免误把旧凭据用于新服务。
  if (editingId.value) modelForm.api_key_masked = ''
  const p = PRESETS[id]
  if (p) {
    modelForm.protocol = p.protocol
    modelForm.base_url = p.base_url
    modelForm.model = p.model
  }
  if (!editingId.value) {
    configName.value = providerList.find((item) => item.id === id)?.label || '模型配置'
  }
  if (id === 'custom') customSettingsOpen.value = true
  modelTestResult.value = null
  fieldErrors.base_url = ''
  fieldErrors.model = ''
}

function detectPreset(cfg) {
  if (cfg.provider && PRESETS[cfg.provider]) return cfg.provider
  const url = (cfg.base_url || '').trim().replace(/\/+$/, '')
  for (const [id, p] of Object.entries(PRESETS)) {
    if (p.base_url && url === p.base_url.replace(/\/+$/, '')) return id
  }
  return 'custom'
}

function providerMeta(cfg) {
  const p = providerList.find((x) => x.id === cfg.provider)
  if (p) return p
  const detected = detectPreset(cfg)
  return providerList.find((x) => x.id === detected) || { color: 'linear-gradient(135deg,#94a3b8,#cbd5e1)', short: '自', label: '自定义' }
}
function providerLabel(cfg) { return providerMeta(cfg).label }
function configDisplayName(cfg) {
  const name = (cfg.name || '').trim()
  return name && name !== '模型配置' ? name : providerLabel(cfg)
}
function isConfigReady(cfg) {
  return cfg.enabled !== false && !!cfg.base_url && (!!cfg.api_key_masked || /localhost|127\.0\.0\.1|0\.0\.0\.0/i.test(cfg.base_url))
}

function resetForm(custom = false) {
  editingId.value = null
  modelForm.api_key = ''
  modelForm.api_key_masked = ''
  modelForm.asr_model = 'whisper-1'
  modelForm.enabled = true
  modelTestResult.value = null
  Object.keys(fieldErrors).forEach((key) => { fieldErrors[key] = '' })
  customSettingsOpen.value = custom
  selectProvider(custom ? 'custom' : 'qwen')
}

function openModelEditor(custom = false) {
  resetForm(custom)
  editorOpen.value = true
}

function closeModelEditor() {
  editorOpen.value = false
  editingId.value = null
  modelTestResult.value = null
  Object.keys(fieldErrors).forEach((key) => { fieldErrors[key] = '' })
}

function restoreDefaultModel() {
  modelForm.model = currentPreset.value.model || ''
  fieldErrors.model = ''
  modelTestResult.value = null
}

function editConfig(cfg) {
  editingId.value = cfg.id
  configName.value = cfg.name || '模型配置'
  Object.assign(modelForm, {
    protocol: cfg.protocol || 'openai-compatible',
    api_key: '',
    api_key_masked: cfg.api_key_masked || '',
    base_url: cfg.base_url || '',
    model: cfg.model || '',
    asr_model: cfg.asr_model || 'whisper-1',
    enabled: cfg.enabled !== false,
  })
  preset.value = detectPreset(cfg)
  editorOpen.value = true
  customSettingsOpen.value = false
  modelTestResult.value = null
  Object.keys(fieldErrors).forEach((key) => { fieldErrors[key] = '' })
}

function validateModelForm({ requireKey = true } = {}) {
  Object.keys(fieldErrors).forEach((key) => { fieldErrors[key] = '' })
  const base = (modelForm.base_url || '').trim()
  const keyRequired = requireKey && !modelForm.api_key && !modelForm.api_key_masked
  if (!base) fieldErrors.base_url = '请填写 Base URL'
  else if (!/^https?:\/\/[^\s]+$/i.test(base)) fieldErrors.base_url = '必须是完整的 http(s) 地址'
  if (!(modelForm.model || '').trim()) fieldErrors.model = '请填写模型名称'
  if (keyRequired && !/localhost|127\.0\.0\.1|0\.0\.0\.0/i.test(base)) fieldErrors.api_key = '非本机服务必须填写 API Key'
  return !Object.values(fieldErrors).some(Boolean)
}

function applyApiError(error) {
  const fields = error?.response?.data?.detail?.fields || error?.detail?.fields || {}
  Object.keys(fieldErrors).forEach((key) => { fieldErrors[key] = fields[key] || '' })
  const message = error?.response?.data?.detail?.message || error?.message || '请求失败，请检查配置'
  ElMessage.error(message)
}

async function refreshConfigs() {
  try {
    configs.value = await listModelConfigs()
  } catch { /* 忽略 */ }
}

async function handleActivate(id) {
  try {
    await activateModelConfig(id)
    await refreshConfigs()
    try { status.value = await getSystemStatus() } catch { /* 忽略 */ }
    ElMessage.success('已切换当前模型')
  } catch (error) {
    applyApiError(error)
  }
}

async function handleDeleteConfig(cfg) {
  if (!cfg) return
  try {
    await ElMessageBox.confirm(`确定删除「${cfg.name || '模型配置'}」吗？`, '删除确认', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    await deleteModelConfig(cfg.id)
    if (cfg.id === editingId.value) closeModelEditor()
    await refreshConfigs()
    ElMessage.success('模型配置已删除')
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    applyApiError(error)
  }
}

async function handleTestConfig(cfg) {
  testingConfigId.value = cfg.id
  try {
    const result = await testModelConfigById(cfg.id)
    if (result.ok) {
      const latency = result.latency_ms ? `（${result.latency_ms} ms）` : ''
      ElMessage.success(`连接测试通过${latency}`)
      return
    }

    editConfig(cfg)
    customSettingsOpen.value = true
    modelTestResult.value = result
    ElMessage.error(`连接测试失败：${result.error || '请检查 API 地址、密钥和模型 ID'}`)
  } catch (error) {
    editConfig(cfg)
    customSettingsOpen.value = true
    const message = error?.response?.data?.detail?.message || error?.message || '测试请求失败，请检查后端服务'
    modelTestResult.value = { ok: false, phase: 'network', error: message, steps: [] }
    applyApiError(error)
  } finally {
    testingConfigId.value = null
  }
}

const mailModeText = computed(() => ({ smtp: 'SMTP 真实邮箱', mailhog: 'MailHog 本地邮箱', mock: 'Mock 模拟' })[import.meta.env.VITE_MAIL_MODE || 'smtp'] || 'smtp')
const smtpHost = import.meta.env.VITE_SMTP_HOST || 'smtp.qq.com（api/.env）'
const smtpUser = import.meta.env.VITE_SMTP_USER || '2174935034@qq.com（api/.env）'
const demoInbox = import.meta.env.VITE_DEMO_INBOX || '2174935034@qq.com（api/.env）'

async function handleSaveModel() {
  if (!validateModelForm({ requireKey: !editingId.value })) return false
  savingModel.value = true
  try {
    const isEdit = !!editingId.value
    const payload = {
      name: configName.value || '模型配置',
      provider: preset.value === 'custom' ? '' : preset.value,
      protocol: modelForm.protocol,
      api_key: modelForm.api_key,
      base_url: modelForm.base_url,
      model: modelForm.model,
      asr_model: modelForm.asr_model,
      enabled: modelForm.enabled,
    }
    const data = isEdit ? await updateModelConfig(editingId.value, payload) : await createModelConfig(payload)
    editingId.value = data.id
    modelForm.api_key = ''
    Object.assign(modelForm, {
      protocol: data.protocol,
      api_key_masked: data.api_key_masked,
      base_url: data.base_url,
      model: data.model,
      asr_model: data.asr_model || 'whisper-1',
      enabled: data.enabled,
    })
    preset.value = detectPreset(data)
    ElMessage.success(isEdit ? '模型配置已保存' : '模型配置已添加')
    await refreshConfigs()
    try { status.value = await getSystemStatus() } catch { /* 忽略 */ }
    closeModelEditor()
    return true
  } catch (error) {
    applyApiError(error)
    return false
  } finally {
    savingModel.value = false
  }
}

async function handleTestModel() {
  // 编辑已有配置且密钥留空时，调用保存配置的测试接口，绝不把掩码当作真实 Key。
  const hasSavedKey = !!editingId.value && !!modelForm.api_key_masked && !modelForm.api_key
  if (!validateModelForm({ requireKey: !hasSavedKey })) return
  testingModel.value = true
  try {
    modelTestResult.value = hasSavedKey
      ? await testModelConfigById(editingId.value)
      : await testModelConfig({
        protocol: modelForm.protocol,
        api_key: modelForm.api_key,
        base_url: modelForm.base_url,
        model: modelForm.model,
        enabled: true,
      })
  } catch (error) {
    modelTestResult.value = { ok: false, error: '测试请求失败，请检查后端服务', steps: [] }
    applyApiError(error)
  } finally {
    testingModel.value = false
  }
}

async function load() {
  const me = await getMe()
  Object.assign(userForm, { real_name: me.real_name || '', email: me.email || '', phone: me.phone || '' })
  store.setAuth(store.token, { id: me.id, username: me.username, real_name: me.real_name })
  try {
    status.value = await getSystemStatus()
  } catch { /* 忽略 */ }
  try {
    const list = await listModelConfigs()
    configs.value = list
    resetForm(false)
    editorOpen.value = false
  } catch { /* 忽略 */ }
}

async function handleSave() {
  saving.value = true
  try {
    await updateUser({ ...userForm })
    ElMessage.success('账号信息已保存')
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.codex-settings {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  min-width: 0;
}
.codex-settings > * { min-width: 0; }
@media (max-width: 900px) {
  .codex-settings { grid-template-columns: 1fr; }
}

/* 左侧分类导航 */
.settings-nav {
  background: var(--jf-surface);
  border: 1px solid var(--jf-border);
  border-radius: var(--jf-radius);
  padding: 12px;
  position: sticky;
  top: 0;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--jf-border-strong);
  border-radius: 8px;
  margin-bottom: 10px;
  background: var(--jf-primary-softer);
  transition: border-color 0.18s ease;
}
.search-box:focus-within { border-color: var(--jf-primary); }
.search-icon { color: var(--jf-muted); flex-shrink: 0; }
.search-input {
  border: none;
  outline: none;
  background: transparent;
  font-size: 13px;
  font-family: inherit;
  color: var(--jf-ink);
  width: 100%;
}
.nav-list { display: flex; flex-direction: column; gap: 2px; }
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 12px;
  border: none;
  border-radius: 8px;
  background: transparent;
  font-size: 13px;
  font-weight: 500;
  color: var(--jf-ink-soft);
  cursor: pointer;
  text-align: left;
  transition: all 0.18s ease;
  font-family: inherit;
}
.nav-item:hover { background: var(--jf-primary-softer); color: var(--jf-primary-dark); }
.nav-item.active { background: var(--jf-primary-soft); color: var(--jf-primary-darker); font-weight: 600; }
.nav-empty { padding: 12px; color: var(--jf-muted); font-size: 13px; text-align: center; }

/* 右侧面板 */
.settings-content {
  background: var(--jf-surface);
  border: 1px solid var(--jf-border);
  border-radius: var(--jf-radius);
  padding: 24px 28px;
  min-height: 520px;
  min-width: 0;
}
.content-head { margin-bottom: 18px; }
.content-head h2 { font-size: 18px; font-weight: 700; color: var(--jf-ink); }
.content-head p { font-size: 13px; color: var(--jf-muted); margin-top: 4px; }
.content-head .el-tag { margin-top: 8px; }

.settings-block + .settings-block { margin-top: 26px; }
.block-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--jf-muted);
  text-transform: uppercase;
  letter-spacing: 0.4px;
  margin-bottom: 4px;
}
.setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 14px 0;
  border-bottom: 1px solid var(--jf-border-lighter, #eef8f5);
}
.setting-row:last-child { border-bottom: none; }
.row-info { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.row-label { font-size: 14px; font-weight: 600; color: var(--jf-ink); }
.row-desc { font-size: 12px; color: var(--jf-muted); }
.row-control { width: 320px; max-width: 55%; }
.row-value { font-size: 14px; color: var(--jf-ink-soft); text-align: right; }
.row-actions { display: flex; gap: 10px; }
.actions-row { border-bottom: none; }

.about-hero { display: flex; align-items: center; gap: 14px; padding: 6px 0 16px; }
.about-logo {
  width: 52px; height: 52px; border-radius: 14px;
  background: var(--jf-primary); color: #fff;
  display: flex; align-items: center; justify-content: center;
}
.about-name { font-size: 18px; font-weight: 800; color: var(--jf-ink); display: flex; align-items: center; gap: 8px; }
.about-sub { font-size: 12px; color: var(--jf-muted); margin-top: 2px; }
.about-text { color: var(--jf-ink-soft); line-height: 1.8; font-size: 13px; max-width: 560px; }

/* 模型页：参照桌面端设置面板，默认只展示提供方，复杂项按需展开。 */
.codex-settings {
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 32px;
}
.settings-nav {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}
.nav-list { gap: 4px; }
.nav-item {
  min-height: 48px;
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 14px;
  color: var(--jf-ink);
}
.nav-item:hover { background: #f4f5f6; color: var(--jf-ink); }
.nav-item.active { background: #eceff2; color: var(--jf-ink); font-weight: 600; }
.settings-content {
  padding: 0 8px;
  border: 0;
  border-radius: 0;
  background: transparent;
  min-height: 540px;
}
.model-content-head { margin: 4px 0 30px; }
.model-content-head h2 { font-size: 18px; font-weight: 700; }
.model-content-head p { margin-top: 8px; font-size: 13px; line-height: 1.6; color: var(--jf-muted); }
.model-provider-list { display: grid; gap: 12px; }
.model-provider-card {
  min-width: 0;
  min-height: 72px;
  padding: 12px 16px 12px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border: 1px solid var(--jf-border-strong, #dfe3e8);
  border-radius: 16px;
  background: var(--jf-surface);
}
.model-provider-name { min-width: 0; display: flex; align-items: center; gap: 8px; }
.model-provider-name strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--jf-ink);
  font-size: 14px;
  font-weight: 600;
}
.model-provider-actions { flex: 0 0 auto; display: flex; align-items: center; gap: 10px; }
.provider-state-dot { width: 9px; height: 9px; flex: 0 0 9px; border-radius: 50%; background: #a7adb5; }
.provider-state-dot.ready { background: #22c55e; }
.model-outline-button,
.model-save-button,
.add-provider-button,
.model-text-button {
  font: inherit;
  touch-action: manipulation;
}
.model-outline-button {
  min-height: 40px;
  padding: 0 18px;
  border: 1px solid var(--jf-border-strong, #dfe3e8);
  border-radius: 999px;
  background: var(--jf-surface);
  color: var(--jf-ink);
  font-size: 14px;
  cursor: pointer;
  transition: background-color .16s ease, border-color .16s ease;
}
.model-outline-button:hover { border-color: #b7bdc5; background: #f7f8f9; }
.model-test-button { color: #59616b; }
.model-test-button:disabled { opacity: .58; cursor: wait; }
.add-provider-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 16px;
}
.add-provider-button {
  min-height: 60px;
  padding: 12px 16px;
  border: 1px dashed #d4d8dd;
  border-radius: 16px;
  background: transparent;
  color: var(--jf-ink);
  font-size: 14px;
  cursor: pointer;
  transition: background-color .16s ease, border-color .16s ease;
}
.add-provider-button span { margin-right: 5px; font-size: 19px; vertical-align: -1px; }
.add-provider-button:hover { border-color: #aeb5bd; background: #f7f8f9; }
.model-editor-card {
  min-width: 0;
  margin-top: 16px;
  padding: 22px;
  border-radius: 16px;
  background: #f5f6f7;
}
.model-basic-fields { display: grid; gap: 18px; }
.model-field { min-width: 0; display: grid; gap: 8px; }
.model-field label,
.model-catalog-head b { color: #68707a; font-size: 13px; font-weight: 600; }
.provider-select-field { width: min(326px, 100%); }
.model-field :deep(.el-input__wrapper),
.model-field :deep(.el-select__wrapper),
.model-catalog-row :deep(.el-input__wrapper),
.model-catalog-row :deep(.el-select__wrapper) {
  min-height: 44px;
  border-radius: 12px;
  background: var(--jf-surface);
  box-shadow: 0 0 0 1px #dfe3e8 inset;
}
.model-field :deep(.is-focus .el-input__wrapper),
.model-field :deep(.el-select__wrapper.is-focused),
.model-catalog-row :deep(.el-select__wrapper.is-focused) {
  box-shadow: 0 0 0 2px var(--jf-primary) inset;
}
.custom-settings-toggle {
  width: 100%;
  min-height: 48px;
  margin-top: 18px;
  padding: 14px 0 0;
  display: flex;
  align-items: flex-start;
  gap: 7px;
  border: 0;
  border-top: 1px solid #dadddf;
  background: transparent;
  color: #555d66;
  font: inherit;
  font-size: 14px;
  text-align: left;
  cursor: pointer;
}
.disclosure-arrow { display: inline-block; font-size: 20px; line-height: 16px; transform-origin: center; transition: transform .16s ease; }
.disclosure-arrow.open { transform: rotate(90deg); }
.custom-model-settings { display: grid; gap: 20px; padding-top: 8px; }
.model-catalog { padding-top: 18px; border-top: 1px solid #dadddf; }
.model-catalog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}
.model-catalog-head b,
.model-catalog-head span { display: block; }
.model-catalog-head > div:first-child span { margin-top: 4px; color: #7b838d; font-size: 12px; }
.catalog-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px 20px; }
.model-text-button {
  min-height: 28px;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: #6d747d;
  font-size: 13px;
  cursor: pointer;
}
.model-text-button:hover { color: var(--jf-ink); }
.model-text-button.danger { color: #c2413b; }
.model-text-button:disabled { opacity: .45; cursor: not-allowed; }
.model-catalog-row {
  min-width: 0;
  padding: 8px;
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(150px, .8fr);
  gap: 8px;
  align-items: center;
  border: 1px solid #d8dce1;
  border-radius: 12px;
}
.model-protocol-name {
  min-width: 0;
  padding: 0 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #7b838d;
  font-size: 12px;
}
.model-optional-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px 16px;
  padding-top: 18px;
  border-top: 1px solid #dadddf;
}
.model-enabled-field { align-content: start; }
.enabled-control { min-height: 44px; display: flex; align-items: center; gap: 10px; color: #69717a; font-size: 13px; }
.model-editor-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 22px;
}
.model-footer-secondary,
.model-footer-actions { display: flex; align-items: center; gap: 12px; }
.model-footer-actions { margin-left: auto; }
.model-save-button {
  min-height: 42px;
  padding: 0 22px;
  border: 1px solid #11151b;
  border-radius: 999px;
  background: #11151b;
  color: #fff;
  font-size: 14px;
  cursor: pointer;
  transition: opacity .16s ease, background-color .16s ease;
}
.model-save-button:hover { background: #252b33; }
.model-save-button:disabled { border-color: #a9adb2; background: #a9adb2; cursor: not-allowed; opacity: 1; }
.model-save-hint { margin: 10px 2px 0; color: #7b838d; font-size: 12px; text-align: right; }
.diagnostic-result {
  margin-top: 18px;
  padding: 13px 14px;
  border: 1px solid #fecaca;
  border-radius: 12px;
  background: #fff7f7;
  overflow-wrap: anywhere;
}
.diagnostic-result.success { border-color: #a7f3d0; background: #f0fdf4; }
.diagnostic-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; color: #b91c1c; font-size: 13px; }
.diagnostic-result.success .diagnostic-head { color: #047857; }
.diagnostic-head span { color: #6f7780; font-size: 11px; font-weight: 400; }
.diagnostic-error,
.diagnostic-reply { margin: 7px 0 10px; color: var(--jf-ink-soft); font-size: 12px; line-height: 1.55; }
.diagnostic-steps { display: grid; gap: 7px; }
.diagnostic-step { display: flex; align-items: flex-start; gap: 8px; color: var(--jf-ink-soft); font-size: 11px; }
.diagnostic-icon { width: 17px; height: 17px; flex: 0 0 17px; display: grid; place-items: center; border-radius: 50%; background: #e2e8f0; color: #64748b; font-weight: 700; }
.diagnostic-step.success .diagnostic-icon { background: #d1fae5; color: #047857; }
.diagnostic-step.failed .diagnostic-icon { background: #fee2e2; color: #b91c1c; }
.diagnostic-step b,
.diagnostic-step div > span { display: block; }
.diagnostic-step b { color: var(--jf-ink); }
.diagnostic-step div > span { margin-top: 1px; color: #6f7780; }
.field-error { color: #c62828; font-size: 12px; line-height: 1.5; }
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.model-outline-button:focus-visible,
.model-save-button:focus-visible,
.add-provider-button:focus-visible,
.model-text-button:focus-visible,
.custom-settings-toggle:focus-visible {
  outline: 2px solid var(--jf-primary);
  outline-offset: 2px;
}
@media (max-width: 800px) {
  .codex-settings { grid-template-columns: 180px minmax(0, 1fr); gap: 20px; }
  .settings-content { padding-right: 0; }
  .model-optional-grid { grid-template-columns: 1fr; }
  .model-catalog-row { grid-template-columns: 1fr; }
  .model-protocol-name { padding: 4px 12px 6px; white-space: normal; overflow-wrap: anywhere; }
}
@media (max-width: 620px) {
  .codex-settings { grid-template-columns: 1fr; gap: 20px; }
  .settings-nav { position: static; overflow-x: auto; }
  .nav-list { flex-direction: row; min-width: max-content; }
  .nav-item { width: auto; min-height: 44px; }
  .settings-content { padding: 0; }
  .add-provider-grid { grid-template-columns: 1fr; }
  .model-provider-card { padding-left: 16px; }
  .model-provider-actions { gap: 6px; }
  .model-provider-actions .model-outline-button { padding: 0 14px; }
  .model-editor-card { padding: 18px 16px; }
  .model-catalog-head,
  .model-editor-footer { align-items: flex-start; flex-direction: column; }
  .catalog-actions { justify-content: flex-start; }
  .model-footer-actions { width: 100%; margin-left: 0; justify-content: flex-end; }
  .model-save-hint { text-align: left; }
}
@media (prefers-reduced-motion: reduce) {
  .disclosure-arrow,
  .model-outline-button,
  .model-save-button,
  .add-provider-button { transition: none; }
}
</style>
