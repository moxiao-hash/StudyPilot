<template>
  <div class="provider-settings" data-testid="model-provider-settings">
    <div class="provider-topbar">
      <div>
        <h2 class="section-title">模型提供商与参数配置</h2>
        <p class="muted subtitle">
          {{ isGlobal ? '为使用系统默认配置的账号管理 AI 模型。' : '个人模型配置随账号保存，适用于学习端的 AI 功能。' }}
        </p>
      </div>
    </div>

    <div v-if="!isGlobal && effectiveSource" class="provider-default">
      <p v-if="effectiveSource === 'GLOBAL_DEFAULT'">
        正在使用管理端默认模型：{{ globalDefault?.name }} · {{ globalDefault?.model }}
      </p>
      <p v-else-if="effectiveSource === 'NONE'">当前没有可用的 AI 模型。</p>
      <p v-else>正在使用个人模型。</p>
      <button v-if="activeProviderId" type="button" class="btn-secondary" :disabled="busy" @click="onUseDefault">
        切回系统默认模型
      </button>
    </div>

    <p v-if="errorMessage" role="alert" class="alert-error" data-testid="provider-settings-error">
      {{ errorMessage }}
    </p>
    <p v-if="successMessage" role="status" class="alert-success" data-testid="provider-settings-success">
      {{ successMessage }}
    </p>

    <!-- 提供商切换栏 -->
    <div class="provider-switcher" data-testid="provider-switcher">
      <div
        v-for="item in providers"
        :key="item.id"
        class="provider-pill"
        :class="{
          selected: !isCreatingNew && selectedId === item.id,
          active: activeProviderId === item.id,
        }"
      >
        <button
          type="button"
          class="pill-main"
          :data-testid="`provider-pill-${item.id}`"
          @click="selectProvider(item)"
          :disabled="busy"
        >
          <span class="pill-name">{{ item.name }}</span>
          <span class="pill-meta">
            <span class="dot" :class="item.keyConfigured ? 'ok' : 'empty'" />
            {{ activeProviderId === item.id ? `当前启用 · ${item.activeModel}` : item.activeModel }}
          </span>
        </button>
        <button
          type="button"
          class="pill-delete-btn"
          :data-testid="`delete-provider-pill-${item.id}`"
          :aria-label="`删除提供商 ${item.name}`"
          :title="`删除提供商 ${item.name}`"
          :disabled="busy"
          @click.stop="onDeleteProvider(item.id, item.name)"
        >
          ×
        </button>
      </div>

      <button
        type="button"
        class="provider-pill add-pill"
        :class="{ selected: isCreatingNew }"
        data-testid="add-provider-btn"
        :disabled="busy"
        @click="startNewProvider()"
      >
        + 新增提供商
      </button>
    </div>

    <!-- 主配置表单 -->
    <form class="provider-form" @submit.prevent="onSave(true)">
      <fieldset class="provider-fields" :disabled="busy">
        <div class="form-grid">
          <label class="field">
            <span class="field-label">模型提供商名称</span>
            <input
              v-model="form.name"
              type="text"
              class="field-input"
              data-testid="provider-name-input"
              placeholder="自定义模型提供商名称，例如：magpie / 公司网关 / 个人中转"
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
              ✓ 已配置（{{ selectedProfile.maskedKey || '已加密保存' }}）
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
              :placeholder="!isCreatingNew && selectedProfile?.keyConfigured ? '可填入新 Key，修改 URL 且留空时将清除旧 Key' : '粘贴你的 API Key，提交后自动清空'"
              autocomplete="off"
            />
            <button
              v-if="!isCreatingNew && selectedProfile?.keyConfigured"
              type="button"
              class="btn-outline-danger"
              data-testid="provider-clear-key-btn"
              :disabled="busy"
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
              :disabled="busy || !validBaseUrl"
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
                <input v-model.number="activeModelConfig.contextWindow" class="field-input"
                  type="number" min="1" step="1" data-testid="context-window-select" required />
              </label>

              <label class="field">
                <span class="field-label">最大输出 Token</span>
                <input v-model.number="activeModelConfig.maxTokens" class="field-input"
                  type="number" min="1" step="1" data-testid="max-tokens-select" required />
              </label>
            </div>
          </div>
        </div>

      </fieldset>

      <div class="form-actions">
        <button v-if="isGlobal" type="button" class="btn-secondary" :disabled="busy || !canSave" @click="onSave(false)">
          保存配置
        </button>
        <button
          type="submit"
          class="btn-primary"
          data-testid="save-activate-provider-btn"
          :disabled="busy || !canSave"
        >
          {{ isGlobal ? '保存并设为全站默认' : '保存并启用此配置' }}
        </button>

        <button
          v-if="!isCreatingNew && selectedId && activeProviderId !== selectedId"
          type="button"
          class="btn-secondary"
          data-testid="activate-only-btn"
          :disabled="busy"
          @click="onActivateOnly"
        >
          {{ isGlobal ? '设为全站默认' : '直接切换到此提供商' }}
        </button>

        <button
          v-if="!isCreatingNew && selectedId"
          type="button"
          class="btn-outline-danger push-right"
          data-testid="delete-provider-btn"
          :disabled="busy"
          @click="onDeleteProvider(selectedId, selectedProfile?.name)"
        >
          删除此提供商
        </button>
      </div>
    </form>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { recycleModelWorkers } from '@/services/agentModelWorkers'
import { useAuthStore } from '@/stores/auth'
import { describeError } from '@/services/http'
import {
  globalModelProviders,
  personalModelProviders,
  type ModelConfigItem,
  type ModelProviderProfile,
  type ProviderSettings,
  type ReasoningEffort,
} from '@/services/modelProviders'

const props = defineProps<{ scope?: 'global' }>()
const isGlobal = props.scope === 'global'
const api = isGlobal ? globalModelProviders : personalModelProviders
const auth = useAuthStore()

const REASONING_OPTIONS: Array<{ value: ReasoningEffort; label: string }> = [
  { value: 'off', label: '关闭' },
  { value: 'low', label: '低' },
  { value: 'high', label: '高' },
  { value: 'max', label: '最大' },
]

const providers = ref<ModelProviderProfile[]>([])
const activeProviderId = ref<string | null>(null)
const effectiveSource = ref<ProviderSettings['effectiveSource']>()
const globalDefault = ref<ProviderSettings['globalDefault']>()
const selectedId = ref<string | null>(null)
const isCreatingNew = ref(false)
const loading = ref(false)
const fetchingModels = ref(false)
const busy = computed(() => loading.value || fetchingModels.value)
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

const validBaseUrl = computed(() => {
  const value = form.baseUrl.trim()
  if (!value.startsWith('https://')) return false
  try {
    return Boolean(new URL(value).hostname)
  } catch {
    return false
  }
})

const canSave = computed(() =>
  form.name.trim().length > 0
  && validBaseUrl.value
  && form.models.every(model => Number.isInteger(model.contextWindow) && model.contextWindow > 0
    && Number.isInteger(model.maxTokens) && model.maxTokens > 0)
  && Boolean(form.activeModel || newModelInput.value.trim()),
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
  newModelInput.value = ''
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
  newModelInput.value = ''
  form.name = ''
  form.baseUrl = 'https://'
  form.apiKey = ''
  form.activeModel = ''
  form.models = []
}

function applySettings(settings: ProviderSettings) {
  providers.value = settings.providers
  activeProviderId.value = settings.activeProviderId
  if (settings.effectiveSource) effectiveSource.value = settings.effectiveSource
  if (settings.globalDefault) globalDefault.value = settings.globalDefault
}

function selectAvailableProvider() {
  const target = providers.value.find(item => item.id === (selectedId.value || activeProviderId.value))
    ?? providers.value[0]
  if (target) fillForm(target)
  else startNewProvider()
}

async function loadProviders() {
  loading.value = true
  try {
    applySettings(await api.list())
    selectAvailableProvider()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    loading.value = false
  }
}

async function updateAgent(token: string) {
  await recycleModelWorkers(token, isGlobal).catch(() => {})
  if (!isGlobal && (import.meta.env.DEV || import.meta.env.VITE_AGENT_GATEWAY === 'http')) {
    try {
      const { useFloatingAgentStore } = await import('./floatingAgentStore')
      if (auth.accessToken === token) useFloatingAgentStore().resetSessionForProviderChange()
    } catch {
      // The model configuration has already been stored by Java.
    }
  }
}

async function changeSettings(operation: () => Promise<ProviderSettings>, message: string) {
  if (busy.value) return
  loading.value = true
  errorMessage.value = ''
  successMessage.value = ''
  const token = auth.accessToken
  try {
    const updated = await operation()
    applySettings(updated)
    selectAvailableProvider()
    successMessage.value = message
    if (token && auth.accessToken === token) await updateAgent(token)
    if (!isGlobal && !updated.effectiveSource) {
      try {
        applySettings(await api.list())
      } catch {
        errorMessage.value = '配置已保存，暂时无法刷新当前模型来源。'
      }
    }
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    loading.value = false
  }
}

async function onSave(activate = true) {
  if (!canSave.value || busy.value) return
  if (newModelInput.value.trim()) onAddModel()
  await changeSettings(async () => {
    const result = await api.save({
      id: selectedId.value ?? undefined,
      name: form.name.trim(),
      baseUrl: form.baseUrl.trim(),
      activeModel: form.activeModel,
      models: form.models.map(model => ({ ...model })),
      apiKey: form.apiKey.trim() || undefined,
      activate,
    })
    selectedId.value = result.provider.id
    return result
  }, activate ? (isGlobal ? '已保存并设为全站默认。' : '已保存并启用个人模型。') : '已保存配置。')
}

async function onClearKey() {
  const item = selectedProfile.value
  if (!item || !window.confirm(`确定清除「${item.name}」的 API Key 吗？`)) return
  const { id, name, baseUrl, activeModel, models } = item
  await changeSettings(() => api.save({ id, name, baseUrl, activeModel, models, clearKey: true }), '已清除 API Key。')
}

async function onActivateOnly() {
  const id = selectedId.value
  if (!id) return
  await changeSettings(() => api.activate(id), isGlobal ? '已设为全站默认。' : '已切换个人模型。')
}

async function onDeleteProvider(targetId?: string, targetName?: string) {
  const id = targetId ?? selectedId.value
  if (!id || busy.value) return
  const name = targetName || providers.value.find(item => item.id === id)?.name || id
  if (!window.confirm(`确定删除模型提供商「${name}」吗？`)) return
  await changeSettings(() => api.remove(id), `已删除模型提供商「${name}」。`)
}

async function onUseDefault() {
  await changeSettings(personalModelProviders.useDefault, '已停用个人模型配置。')
}

async function onFetchModels() {
  if (busy.value || !validBaseUrl.value) return
  fetchingModels.value = true
  errorMessage.value = ''
  successMessage.value = ''
  const baseUrl = form.baseUrl.trim()
  try {
    const response = await api.fetchModels({
      baseUrl,
      apiKey: form.apiKey.trim() || undefined,
      providerId: selectedProfile.value?.baseUrl === baseUrl ? selectedProfile.value.id : undefined,
    })
    if (form.baseUrl.trim() === baseUrl) {
      if (response.baseUrl && response.baseUrl !== baseUrl) form.baseUrl = response.baseUrl
      remoteModels.value = response.models
      remoteFilter.value = ''
      successMessage.value = `已获取 ${response.count} 个模型，请选择需要加入列表的模型。`
    }
  } catch (error) {
    errorMessage.value = describeError(error)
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
.provider-fields { display: grid; gap: 16px; min-width: 0; border: 0; margin: 0; padding: 0; }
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
.provider-default { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; padding: 10px 12px; background: var(--color-bg); border-radius: 8px; }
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
  display: inline-flex;
  align-items: stretch;
  padding: 0;
  border-radius: 10px;
  border: 1px solid #cbd5e1;
  background: #fff;
  min-width: 140px;
  overflow: hidden;
  transition: all 0.15s ease;
}
.provider-pill.selected {
  border-color: #4f46e5;
  background: #eef2ff;
}
.provider-pill.active .pill-name {
  color: #3730a3;
}
.pill-main {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  flex: 1;
  padding: 8px 10px 8px 14px;
  border: none;
  background: transparent;
  cursor: pointer;
  text-align: left;
}
.pill-delete-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  background: transparent;
  padding: 0 10px 0 4px;
  font-size: 15px;
  line-height: 1;
  color: #94a3b8;
  cursor: pointer;
}
.pill-delete-btn:hover:not(:disabled) {
  color: #dc2626;
}
.pill-delete-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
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
  padding: 8px 14px;
  border-style: dashed;
  color: #4f46e5;
  font-weight: 600;
  font-size: 13px;
  cursor: pointer;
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
