<template>
  <div class="provider-settings" data-testid="model-provider-settings">
    <div class="provider-topbar">
      <div>
        <h2 class="section-title">模型提供商与参数配置</h2>
        <p class="muted subtitle">
          管理多个模型提供商与参数；当前启用的 API Key 与模型将同时用于悬浮 AI 助手以及测验生成、资料解析、代码评估、成果评审等全站 AI 功能。
        </p>
      </div>
      <span v-if="store.directMode" class="badge-direct" data-testid="direct-mode-badge">
        本机直连 · 真实模型模式
      </span>
    </div>

    <p v-if="errorMessage" role="alert" class="alert-error" data-testid="provider-settings-error">
      {{ errorMessage }}
    </p>
    <p v-if="successMessage" role="status" class="alert-success" data-testid="provider-settings-success">
      {{ successMessage }}
    </p>

    <!-- 提供商切换栏 -->
    <div class="provider-switcher" data-testid="provider-switcher">
      <button
        v-for="item in providers"
        :key="item.id"
        type="button"
        class="provider-pill"
        :class="{
          selected: !isCreatingNew && selectedId === item.id,
          active: activeProviderId === item.id,
        }"
        :data-testid="`provider-pill-${item.id}`"
        @click="selectProvider(item)"
      >
        <span class="pill-name">{{ item.name }}</span>
        <span class="pill-meta">
          <span class="dot" :class="item.keyConfigured ? 'ok' : 'empty'" />
          {{ activeProviderId === item.id ? `当前启用 · ${item.activeModel}` : item.activeModel }}
        </span>
      </button>

      <button
        type="button"
        class="provider-pill add-pill"
        :class="{ selected: isCreatingNew }"
        data-testid="add-provider-btn"
        @click="startNewProvider()"
      >
        + 新增提供商
      </button>
    </div>

    <!-- 新增快捷预设（可选，点击才会填充，不强行塞默认模型） -->
    <div v-if="isCreatingNew" class="preset-bar" data-testid="provider-presets">
      <span class="preset-label">可选模板：</span>
      <button
        v-for="preset in PRESETS"
        :key="preset.name"
        type="button"
        class="preset-chip"
        @click="applyPreset(preset)"
      >
        {{ preset.name }}
      </button>
    </div>

    <!-- 主配置表单 -->
    <form class="provider-form" @submit.prevent="onSave(true)">
      <div class="form-grid">
        <label class="field">
          <span class="field-label">模型提供商名称</span>
          <input
            v-model="form.name"
            type="text"
            class="field-input"
            data-testid="provider-name-input"
            placeholder="例如：magpie / OpenRouter / DeepSeek"
            required
          />
        </label>

        <label class="field">
          <span class="field-label">请求链接（必须 https:// 开头）</span>
          <input
            v-model="form.baseUrl"
            type="url"
            class="field-input"
            data-testid="provider-url-input"
            placeholder="https://api.example.com/v1"
            required
          />
        </label>
      </div>

      <!-- API Key 统一录入 -->
      <div class="field key-field">
        <div class="field-head">
          <span class="field-label">API Key</span>
          <span v-if="!isCreatingNew && selectedProfile?.keyConfigured" class="key-badge" data-testid="provider-key-configured">
            ✓ 已配置（{{ selectedProfile.keyMask || '已暂存' }}）
          </span>
          <span v-else class="key-badge is-empty" data-testid="provider-key-empty">
            未配置
          </span>
        </div>
        <div class="key-row">
          <input
            v-model="form.apiKey"
            type="password"
            class="field-input"
            data-testid="provider-apikey-input"
            :placeholder="!isCreatingNew && selectedProfile?.keyConfigured ? '输入新 Key 以覆盖（留空则保持当前 Key）' : '粘贴你的 API Key，提交后自动清空'"
            autocomplete="off"
          />
          <button
            v-if="!isCreatingNew && selectedProfile?.keyConfigured"
            type="button"
            class="btn-outline-danger"
            data-testid="provider-clear-key-btn"
            :disabled="loading"
            @click="onClearKey"
          >
            清除 Key
          </button>
        </div>
      </div>

      <!-- 模型列表与自动拉取（未保存的新提供商也能直接拉取！） -->
      <div class="model-section" data-testid="provider-models-section">
        <div class="model-section-head">
          <span class="field-label">模型列表（点选切换，每个模型独立配置参数）</span>
          <button
            type="button"
            class="btn-secondary"
            data-testid="fetch-models-btn"
            :disabled="loading || fetchingModels || !form.baseUrl.trim().startsWith('https://')"
            @click="onFetchModels"
          >
            {{ fetchingModels ? '正在拉取远端模型...' : '自动获取模型列表' }}
          </button>
        </div>

        <!-- 远端拉取到的模型挑选器 -->
        <div v-if="remoteModels.length > 0" class="remote-picker" data-testid="remote-model-picker">
          <div class="remote-picker-head">
            <span class="remote-title">从远端拉取到 {{ remoteModels.length }} 个模型（点击加入列表）：</span>
            <input
              v-model="remoteFilter"
              type="text"
              class="field-input remote-search"
              placeholder="搜索过滤模型名..."
            />
            <button type="button" class="btn-link" @click="remoteModels = []">收起</button>
          </div>
          <div class="remote-list">
            <button
              v-for="mid in filteredRemoteModels"
              :key="mid"
              type="button"
              class="remote-item"
              :class="{ added: hasModel(mid) }"
              @click="addModelById(mid)"
            >
              <span>{{ mid }}</span>
              <span class="remote-badge">{{ hasModel(mid) ? '已添加' : '+ 添加' }}</span>
            </button>
          </div>
        </div>

        <!-- 已配置的模型卡片列表 -->
        <div v-if="form.models.length > 0" class="model-tags" data-testid="model-list">
          <div
            v-for="m in form.models"
            :key="m.id"
            class="model-chip"
            :class="{ selected: form.activeModel === m.id }"
            :data-testid="`model-chip-${m.id}`"
          >
            <button
              type="button"
              class="model-select-btn"
              @click="form.activeModel = m.id"
            >
              <span v-if="form.activeModel === m.id" class="check-mark">✓</span>
              <span class="model-id-text">{{ m.id }}</span>
              <span class="model-sub-meta">
                {{ formatCtx(m.contextWindow) }} · 思考:{{ effortLabel(m.reasoningEffort) }}
              </span>
            </button>
            <button
              v-if="form.models.length > 1"
              type="button"
              class="model-remove-btn"
              :aria-label="`删除模型 ${m.id}`"
              :data-testid="`remove-model-${m.id}`"
              @click="onRemoveModel(m.id)"
            >
              ×
            </button>
          </div>
        </div>
        <p v-else class="muted empty-model-hint">
          暂无模型，请点击上方「自动获取模型列表」或在下框手动添加你的模型 ID。
        </p>

        <div class="add-model-row">
          <input
            v-model="newModelInput"
            type="text"
            class="field-input"
            data-testid="add-model-input"
            placeholder="手动输入模型 ID，例如 mix-plus / gpt-4o / claude-sonnet-4"
            @keydown.enter.prevent="onAddModel"
          />
          <button
            type="button"
            class="btn-secondary"
            data-testid="add-model-btn"
            :disabled="!newModelInput.trim()"
            @click="onAddModel"
          >
            添加模型
          </button>
        </div>

        <!-- 当前选中模型的独立参数区（伴随每个模型！） -->
        <div v-if="activeModelConfig" class="per-model-params" data-testid="per-model-params">
          <div class="per-model-title">
            当前模型独立参数：<strong>{{ activeModelConfig.id }}</strong>
          </div>
          <div class="params-grid">
            <div class="field">
              <span class="field-label">思考强度（Reasoning）</span>
              <div class="segment-group" data-testid="reasoning-effort-group">
                <button
                  v-for="opt in REASONING_OPTIONS"
                  :key="opt.value"
                  type="button"
                  class="segment-btn"
                  :class="{ active: activeModelConfig.reasoningEffort === opt.value }"
                  :data-testid="`reasoning-${opt.value}`"
                  @click="activeModelConfig.reasoningEffort = opt.value"
                >
                  {{ opt.label }}
                </button>
              </div>
            </div>

            <label class="field">
              <span class="field-label">上下文窗口（Context）</span>
              <select
                v-model.number="activeModelConfig.contextWindow"
                class="field-input"
                data-testid="context-window-select"
              >
                <option :value="32768">32K (32,768)</option>
                <option :value="65536">64K (65,536)</option>
                <option :value="128000">128K (128,000)</option>
                <option :value="200000">200K (200,000)</option>
                <option :value="1000000">1M (1,000,000)</option>
              </select>
            </label>

            <label class="field">
              <span class="field-label">最大输出 Token</span>
              <select
                v-model.number="activeModelConfig.maxTokens"
                class="field-input"
                data-testid="max-tokens-select"
              >
                <option :value="2048">2,048</option>
                <option :value="4096">4,096</option>
                <option :value="8192">8,192</option>
                <option :value="16384">16,384</option>
                <option :value="32768">32,768</option>
              </select>
            </label>
          </div>
        </div>
      </div>

      <div class="form-actions">
        <button
          type="submit"
          class="btn-primary"
          data-testid="save-activate-provider-btn"
          :disabled="loading || !canSave"
        >
          {{ loading ? '保存中...' : '保存并启用此配置' }}
        </button>

        <button
          v-if="!isCreatingNew && selectedId && activeProviderId !== selectedId"
          type="button"
          class="btn-secondary"
          data-testid="activate-only-btn"
          :disabled="loading"
          @click="onActivateOnly"
        >
          直接切换到此提供商
        </button>

        <button
          v-if="!isCreatingNew && providers.length > 1"
          type="button"
          class="btn-outline-danger push-right"
          data-testid="delete-provider-btn"
          :disabled="loading"
          @click="onDeleteProvider"
        >
          删除此提供商
        </button>
      </div>
    </form>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useFloatingAgentStore } from './floatingAgentStore'
import {
  activateModelProvider,
  defaultBaseUrl,
  deleteModelProvider,
  fetchRemoteModelsDirect,
  listModelProviders,
  saveModelProvider,
  type ModelConfigItem,
  type ModelProviderProfile,
  type ReasoningEffort,
} from './floatingAgentClient'

const PRESETS: Array<{ name: string; baseUrl: string; models: ModelConfigItem[] }> = [
  {
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    models: [
      { id: 'gpt-4o', reasoningEffort: 'off', contextWindow: 128000, maxTokens: 4096 },
      { id: 'o3-mini', reasoningEffort: 'high', contextWindow: 200000, maxTokens: 8192 },
    ],
  },
  {
    name: 'OpenRouter',
    baseUrl: 'https://openrouter.ai/api/v1',
    models: [
      { id: 'openai/gpt-4o', reasoningEffort: 'off', contextWindow: 128000, maxTokens: 4096 },
    ],
  },
  {
    name: '硅基流动',
    baseUrl: 'https://api.siliconflow.cn/v1',
    models: [
      { id: 'deepseek-ai/DeepSeek-V3', reasoningEffort: 'off', contextWindow: 65536, maxTokens: 4096 },
    ],
  },
  {
    name: 'DeepSeek 官方',
    baseUrl: 'https://api.deepseek.com',
    models: [
      { id: 'deepseek-chat', reasoningEffort: 'off', contextWindow: 65536, maxTokens: 4096 },
      { id: 'deepseek-reasoner', reasoningEffort: 'high', contextWindow: 65536, maxTokens: 8192 },
    ],
  },
]

const REASONING_OPTIONS: Array<{ value: ReasoningEffort; label: string }> = [
  { value: 'off', label: '关闭' },
  { value: 'low', label: '低' },
  { value: 'high', label: '高' },
  { value: 'max', label: '最大' },
]

const store = useFloatingAgentStore()
const baseUrl = defaultBaseUrl()

const providers = ref<ModelProviderProfile[]>([])
const activeProviderId = ref('')
const selectedId = ref<string | null>(null)
const isCreatingNew = ref(false)
const loading = ref(false)
const fetchingModels = ref(false)
const errorMessage = ref('')
const successMessage = ref('')
const newModelInput = ref('')
const remoteModels = ref<string[]>([])
const remoteFilter = ref('')

const form = reactive({
  name: '',
  baseUrl: 'https://',
  apiKey: '',
  activeModel: '',
  models: [] as ModelConfigItem[],
})

const selectedProfile = computed(() =>
  providers.value.find(item => item.id === selectedId.value) ?? null,
)

const activeModelConfig = computed(() =>
  form.models.find(m => m.id === form.activeModel) ?? form.models[0] ?? null,
)

const filteredRemoteModels = computed(() => {
  const q = remoteFilter.value.trim().toLowerCase()
  const list = q ? remoteModels.value.filter(m => m.toLowerCase().includes(q)) : remoteModels.value
  return list.slice(0, 60)
})

const canSave = computed(() =>
  form.name.trim().length > 0
  && form.baseUrl.trim().startsWith('https://')
  && (form.activeModel.trim().length > 0 || form.models.length > 0 || newModelInput.value.trim().length > 0),
)

function formatCtx(ctx: number): string {
  if (ctx >= 1_000_000) return `${Math.round(ctx / 1_000_000)}M`
  return `${Math.round(ctx / 1000)}K`
}

function effortLabel(effort: ReasoningEffort): string {
  return REASONING_OPTIONS.find(o => o.value === effort)?.label ?? effort
}

function hasModel(id: string): boolean {
  return form.models.some(m => m.id === id)
}

function addModelById(id: string) {
  const clean = id.trim()
  if (!clean) return
  if (!hasModel(clean)) {
    form.models.push({
      id: clean,
      reasoningEffort: 'off',
      contextWindow: 128000,
      maxTokens: 4096,
    })
  }
  form.activeModel = clean
}

function fillForm(item: ModelProviderProfile) {
  isCreatingNew.value = false
  selectedId.value = item.id
  remoteModels.value = []
  remoteFilter.value = ''
  form.name = item.name
  form.baseUrl = item.baseUrl
  form.apiKey = ''
  form.models = item.models.map(m => ({ ...m }))
  form.activeModel = item.activeModel || form.models[0]?.id || ''
}

function selectProvider(item: ModelProviderProfile) {
  errorMessage.value = ''
  successMessage.value = ''
  fillForm(item)
}

function startNewProvider() {
  errorMessage.value = ''
  successMessage.value = ''
  isCreatingNew.value = true
  selectedId.value = null
  remoteModels.value = []
  remoteFilter.value = ''
  form.name = ''
  form.baseUrl = 'https://'
  form.apiKey = ''
  form.activeModel = ''
  form.models = []
}

function applyPreset(preset: typeof PRESETS[number]) {
  form.name = preset.name
  form.baseUrl = preset.baseUrl
  form.models = preset.models.map(m => ({ ...m }))
  form.activeModel = preset.models[0]?.id ?? ''
}

function resetChatForNewProvider() {
  // 切换或更新模型配置后，彻底清空当前与持久化的旧会话绑定，下次发消息自动用新模型开启会话，避免旧会话 502
  store.resetSessionForProviderChange(baseUrl)
}

async function loadProviders() {
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await listModelProviders(baseUrl)
    providers.value = res.providers
    activeProviderId.value = res.activeProviderId
    const target = res.providers.find(p => p.id === (selectedId.value || res.activeProviderId)) ?? res.providers[0]
    if (target) fillForm(target)
    store.runtimeMode = 'deepseek-official'
    await store.refreshKeyStatus(baseUrl).catch(() => {})
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '无法读取模型提供商配置，请确认 Agent 服务已启动'
  } finally {
    loading.value = false
  }
}

async function onSave(activate = true) {
  if (!canSave.value) return
  // 若用户在“手动添加模型”输入框打了字但忘了点添加，自动收纳进去
  if (newModelInput.value.trim()) {
    addModelById(newModelInput.value.trim())
    newModelInput.value = ''
  }
  const active = form.activeModel.trim() || form.models[0]?.id || ''
  if (!active) return

  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const res = await saveModelProvider(baseUrl, {
      id: isCreatingNew.value ? undefined : (selectedId.value ?? undefined),
      name: form.name.trim(),
      baseUrl: form.baseUrl.trim(),
      activeModel: active,
      models: form.models.map(m => ({ ...m })),
      apiKey: form.apiKey.trim() || undefined,
      activate,
    })
    providers.value = res.providers
    activeProviderId.value = res.activeProviderId
    fillForm(res.provider)
    store.runtimeMode = 'deepseek-official'
    resetChatForNewProvider()
    await store.refreshKeyStatus(baseUrl).catch(() => {})
    if (store.open && store.keyConfigured) {
      void store.initSession(baseUrl)
    }
    successMessage.value = `已保存并启用「${res.provider.name}」（模型：${res.provider.activeModel}），悬浮助手与全站 AI 功能（测验生成等）均已同步生效。`
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    loading.value = false
  }
}

async function onClearKey() {
  if (!selectedProfile.value) return
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const res = await saveModelProvider(baseUrl, {
      id: selectedProfile.value.id,
      name: selectedProfile.value.name,
      baseUrl: selectedProfile.value.baseUrl,
      activeModel: selectedProfile.value.activeModel,
      models: selectedProfile.value.models.map(m => ({ ...m })),
      clearKey: true,
    })
    providers.value = res.providers
    fillForm(res.provider)
    await store.refreshKeyStatus(baseUrl).catch(() => {})
    successMessage.value = '已清除当前提供商的 API Key。'
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '清除失败'
  } finally {
    loading.value = false
  }
}

async function onActivateOnly() {
  if (!selectedId.value) return
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const res = await activateModelProvider(baseUrl, selectedId.value)
    providers.value = res.providers
    activeProviderId.value = res.activeProviderId
    store.runtimeMode = 'deepseek-official'
    resetChatForNewProvider()
    await store.refreshKeyStatus(baseUrl).catch(() => {})
    if (store.open && store.keyConfigured) {
      void store.initSession(baseUrl)
    }
    successMessage.value = '已切换当前启用的模型提供商，悬浮助手与全站 AI 功能已同步切换。'
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '切换失败'
  } finally {
    loading.value = false
  }
}

async function onDeleteProvider() {
  if (!selectedId.value) return
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const res = await deleteModelProvider(baseUrl, selectedId.value)
    providers.value = res.providers
    activeProviderId.value = res.activeProviderId
    const next = res.providers.find(p => p.id === res.activeProviderId) ?? res.providers[0]
    if (next) fillForm(next)
    resetChatForNewProvider()
    successMessage.value = '已删除该模型提供商。'
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '删除失败'
  } finally {
    loading.value = false
  }
}

async function onFetchModels() {
  fetchingModels.value = true
  errorMessage.value = ''
  successMessage.value = ''
  try {
    const res = await fetchRemoteModelsDirect(baseUrl, {
      baseUrl: form.baseUrl.trim() || undefined,
      apiKey: form.apiKey.trim() || undefined,
      providerId: isCreatingNew.value ? undefined : (selectedId.value ?? undefined),
    })
    remoteModels.value = res.models
    remoteFilter.value = ''
    if (res.suggestedBaseUrl && res.suggestedBaseUrl !== form.baseUrl.trim()) {
      form.baseUrl = res.suggestedBaseUrl
    }
    successMessage.value = `已从 ${res.resolvedEndpoint} 获取 ${res.fetchedCount} 个模型，请点击下方需要使用的模型加入列表。`
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '获取模型列表失败'
  } finally {
    fetchingModels.value = false
  }
}

function onAddModel() {
  const modelId = newModelInput.value.trim()
  if (!modelId) return
  errorMessage.value = ''
  addModelById(modelId)
  newModelInput.value = ''
}

function onRemoveModel(modelId: string) {
  if (form.models.length <= 1) return
  form.models = form.models.filter(m => m.id !== modelId)
  if (form.activeModel === modelId) {
    form.activeModel = form.models[0]?.id ?? ''
  }
}

onMounted(() => {
  void loadProviders()
})
</script>

<style scoped>
.provider-settings {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.provider-topbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.section-title {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}
.subtitle {
  margin: 0;
  font-size: 13px;
  color: #64748b;
}
.badge-direct {
  padding: 4px 10px;
  border-radius: 999px;
  background: #dcfce7;
  color: #166534;
  font-size: 12px;
  font-weight: 600;
}
.alert-error {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  font-size: 13px;
}
.alert-success {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
  font-size: 13px;
}
.provider-switcher {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.provider-pill {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 14px;
  border-radius: 10px;
  border: 1px solid #cbd5e1;
  background: #fff;
  cursor: pointer;
  min-width: 140px;
  transition: all 0.15s ease;
}
.provider-pill.selected {
  border-color: #4f46e5;
  background: #eef2ff;
}
.provider-pill.active .pill-name {
  color: #3730a3;
}
.pill-name {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}
.pill-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: #64748b;
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
.dot.ok { background: #22c55e; }
.dot.empty { background: #cbd5e1; }
.add-pill {
  justify-content: center;
  align-items: center;
  border-style: dashed;
  color: #4f46e5;
  font-weight: 600;
  font-size: 13px;
}
.preset-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 12px;
  background: #f8fafc;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
}
.preset-label {
  font-size: 12px;
  color: #64748b;
}
.preset-chip {
  padding: 4px 10px;
  border-radius: 6px;
  border: 1px solid #cbd5e1;
  background: #fff;
  font-size: 12px;
  cursor: pointer;
}
.preset-chip:hover {
  border-color: #4f46e5;
  color: #4f46e5;
}
.provider-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.field-label {
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
}
.field-input {
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  font-size: 13px;
  background: #fff;
  color: #0f172a;
}
.field-input:focus {
  outline: none;
  border-color: #4f46e5;
}
.key-row, .add-model-row {
  display: flex;
  gap: 8px;
}
.key-row .field-input, .add-model-row .field-input {
  flex: 1;
}
.key-badge {
  font-size: 12px;
  font-weight: 600;
  color: #166534;
}
.key-badge.is-empty {
  color: #94a3b8;
}
.model-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}
.model-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.remote-picker {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid #c7d2fe;
}
.remote-picker-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.remote-title {
  font-size: 12px;
  font-weight: 600;
  color: #3730a3;
}
.remote-search {
  flex: 1;
  min-width: 160px;
  padding: 5px 8px;
  font-size: 12px;
}
.btn-link {
  border: none;
  background: transparent;
  color: #4f46e5;
  font-size: 12px;
  cursor: pointer;
}
.remote-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  max-height: 180px;
  overflow-y: auto;
}
.remote-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  font-size: 12px;
  cursor: pointer;
}
.remote-item:hover {
  border-color: #4f46e5;
}
.remote-item.added {
  background: #eef2ff;
  border-color: #a5b4fc;
  color: #3730a3;
}
.remote-badge {
  font-size: 11px;
  color: #4f46e5;
}
.model-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.model-chip {
  display: inline-flex;
  align-items: center;
  border-radius: 10px;
  border: 1px solid #cbd5e1;
  background: #fff;
  overflow: hidden;
}
.model-chip.selected {
  border-color: #4f46e5;
  background: #eef2ff;
}
.model-select-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: none;
  background: transparent;
  padding: 6px 10px;
  font-size: 12px;
  font-weight: 500;
  color: #1e293b;
  cursor: pointer;
}
.model-chip.selected .model-select-btn {
  color: #3730a3;
  font-weight: 600;
}
.model-sub-meta {
  font-size: 11px;
  color: #64748b;
  font-weight: 400;
}
.model-remove-btn {
  border: none;
  background: transparent;
  padding: 4px 8px 4px 2px;
  font-size: 14px;
  color: #94a3b8;
  cursor: pointer;
}
.model-remove-btn:hover {
  color: #dc2626;
}
.empty-model-hint {
  margin: 0;
  font-size: 12px;
  color: #64748b;
}
.per-model-params {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px dashed #cbd5e1;
}
.per-model-title {
  font-size: 12px;
  color: #475569;
}
.params-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
}
.segment-group {
  display: inline-flex;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
}
.segment-btn {
  flex: 1;
  border: none;
  background: transparent;
  padding: 7px 10px;
  font-size: 12px;
  cursor: pointer;
  color: #475569;
}
.segment-btn.active {
  background: #4f46e5;
  color: #fff;
  font-weight: 600;
}
.form-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 6px;
}
.push-right {
  margin-left: auto;
}
.btn-primary {
  padding: 8px 16px;
  border-radius: 8px;
  border: none;
  background: #4f46e5;
  color: #fff;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn-secondary {
  padding: 8px 14px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #0f172a;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
.btn-secondary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn-outline-danger {
  padding: 8px 14px;
  border-radius: 8px;
  border: 1px solid #fca5a5;
  background: #fff;
  color: #b91c1c;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
</style>
