<template>
  <div class="official-settings-panel" data-testid="official-api-settings">
    <div class="settings-header">
      <h3 class="settings-title">⚙️ 开发试用模式设置</h3>
      <button
        class="icon-btn"
        data-testid="close-settings-btn"
        title="关闭设置"
        aria-label="关闭设置"
        @click="store.toggleSettings"
      >
        ✕
      </button>
    </div>

    <div class="settings-section">
      <label class="section-label" for="local-trial-token">本地试用控制令牌</label>
      <div class="key-input-row">
        <input id="local-trial-token" v-model="inputToken" class="key-input" type="password" autocomplete="off"
          data-testid="trial-token-input" placeholder="由本机开发启动者提供" :disabled="loading" />
        <button data-testid="trial-authorize-btn" :disabled="loading || !inputToken.trim()" @click="onAuthorize">授权</button>
      </div>
      <p class="key-hint">服务端需显式启用开发试用。令牌仅留在当前页面内存，刷新后需重新授权。</p>
      <p v-if="authorized" data-testid="trial-authorized">本次连接已核验 · <time :datetime="verifiedTime">{{ verifiedTime }}</time></p>
      <p v-else data-testid="trial-unverified">{{ tokenPresent ? '令牌保留在本页内存，当前连接尚未核验。' : '当前连接尚未核验，请录入本地试用控制令牌。' }}</p>
      <button v-if="tokenPresent" data-testid="trial-recheck-btn" :disabled="loading" @click="recheckConnection">重新核验连接</button>
      <p v-if="errorMessage" role="alert" data-testid="settings-error">{{ errorMessage }}</p>
    </div>

    <div class="settings-section" data-testid="runtime-source-settings" role="status">
      <strong>{{ store.sourceLabel }}</strong>
      <p>{{ store.sourceDescription }}</p>
    </div>

    <div class="settings-section">
      <label class="section-label">运行模式选择：</label>
      <div class="mode-options">
        <label class="mode-option" :class="{ active: store.runtimeMode === 'offline-mock' }">
          <input
            :checked="store.runtimeMode === 'offline-mock'"
            :disabled="loading"
            type="radio"
            value="offline-mock"
            name="runtimeMode"
            @change="onModeChange('offline-mock')"
          />
          <div class="option-content">
            <span class="option-title">离线 Mock 演示</span>
            <span class="option-desc">固定离线响应，无需 API Key 与网络连接</span>
          </div>
        </label>

        <label class="mode-option" :class="{ active: store.runtimeMode === 'deepseek-official' }">
          <input
            :checked="store.runtimeMode === 'deepseek-official'"
            :disabled="loading || !authorized || store.working || store.restarting"
            type="radio"
            value="deepseek-official"
            name="runtimeMode"
            @change="onModeChange('deepseek-official')"
          />
          <div class="option-content">
            <span class="option-title">官方接口试用配置</span>
            <span class="option-desc">请求来源以服务端核验为准，需本机录入 Key（整批总上限 ¥5.00）</span>
          </div>
        </label>
      </div>
    </div>

    <!-- 官方模式配置细节 -->
    <div v-if="store.runtimeMode === 'deepseek-official'" class="settings-section official-details">
      <!-- 预算与消耗 -->
      <div class="budget-card">
        <div class="budget-title">📊 首次联调预算控制 (原子持久账本)</div>
        <div class="budget-grid">
          <div class="budget-item">
            <span class="b-label">总上限</span>
            <span class="b-value">¥{{ (store.budgetInfo?.totalBudgetCny ?? 5).toFixed(2) }}</span>
          </div>
          <div class="budget-item">
            <span class="b-label">本地保守计价</span>
            <span class="b-value spent">¥{{ (store.budgetInfo?.spentCny ?? 0).toFixed(2) }}</span>
          </div>
          <div class="budget-item">
            <span class="b-label">剩余额度</span>
            <span class="b-value remain">¥{{ (store.budgetInfo?.remainingCny ?? 5).toFixed(2) }}</span>
          </div>
          <div class="budget-item">
            <span class="b-label">调用次数</span>
            <span class="b-value">{{ store.budgetInfo?.dispatches ?? 0 }} 次</span>
          </div>
        </div>
      </div>

      <!-- API Key 录入与状态 -->
      <div class="key-control-box">
        <label class="section-label">DeepSeek API Key：</label>

        <div v-if="store.keyConfigured" class="key-status-row">
          <span class="badge-configured" data-testid="api-key-configured-badge">
            ✓ 已配置 (服务端纯内存暂存)
          </span>
          <button
            class="btn-revoke"
            data-testid="api-key-clear-btn"
            :disabled="loading"
            @click="onClearKey"
          >
            撤销密钥
          </button>
        </div>

        <div v-else class="key-input-row">
          <input
            v-model="inputKey"
            type="password"
            class="key-input"
            data-testid="api-key-input"
            placeholder="sk-..."
            autocomplete="off"
            :disabled="loading"
          />
          <button
            class="btn-submit-key"
            data-testid="api-key-submit-btn"
            :disabled="loading || !canSubmitKey"
            @click="onSubmitKey"
          >
            录入
          </button>
        </div>
        <p class="key-hint">
          🔒 密钥仅在当前 Python 进程内存中持存，绝不落盘、不存浏览器 Storage，服务重启或撤销立即清空。
        </p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useFloatingAgentStore } from './floatingAgentStore'
import { authorizeLocalTrial, defaultBaseUrl, hasTrialAuthorization } from './floatingAgentClient'

const store = useFloatingAgentStore()
const inputToken = ref('')
const tokenPresent = ref(hasTrialAuthorization(defaultBaseUrl()))
const authorized = computed(() => tokenPresent.value && store.trialConnectionBaseUrl === defaultBaseUrl() && store.trialConnectionVerifiedAt !== null)
const verifiedTime = computed(() => store.trialConnectionVerifiedAt === null ? '' : new Date(store.trialConnectionVerifiedAt).toISOString())
const errorMessage = ref('')
const inputKey = ref('')
const loading = ref(false)
let expiryTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false
watch(() => store.trialConnectionVerifiedAt, verifiedAt => {
  clearTimeout(expiryTimer)
  if (verifiedAt !== null) {
    expiryTimer = setTimeout(() => store.invalidateTrialConnection(), Math.max(0, verifiedAt + 60_000 - Date.now()))
  }
})

async function recheckConnection() {
  tokenPresent.value = hasTrialAuthorization(defaultBaseUrl())
  if (!tokenPresent.value || loading.value || disposed) return
  loading.value = true
  errorMessage.value = ''
  try {
    await store.refreshKeyStatus()
  } catch (error) {
    store.invalidateTrialConnection()
    errorMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    tokenPresent.value = hasTrialAuthorization(defaultBaseUrl())
    loading.value = false
  }
}
function invalidateConnection() { store.invalidateTrialConnection() }
function onVisibilityChange() {
  if (document.visibilityState === 'hidden') invalidateConnection()
  else void recheckConnection()
}
onMounted(() => {
  invalidateConnection()
  window.addEventListener('focus', recheckConnection)
  window.addEventListener('blur', invalidateConnection)
  window.addEventListener('offline', invalidateConnection)
  document.addEventListener('visibilitychange', onVisibilityChange)
  void recheckConnection()
})
onUnmounted(() => {
  disposed = true
  clearTimeout(expiryTimer)
  invalidateConnection()
  window.removeEventListener('focus', recheckConnection)
  window.removeEventListener('blur', invalidateConnection)
  window.removeEventListener('offline', invalidateConnection)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

const canSubmitKey = computed(() => {
  const k = inputKey.value.trim()
  return k.startsWith('sk-') && k.length >= 16
})

async function onAuthorize() {
  const token = inputToken.value.trim()
  inputToken.value = ''
  loading.value = true
  errorMessage.value = ''
  try {
    await authorizeLocalTrial(defaultBaseUrl(), token)
    tokenPresent.value = true
    await store.refreshKeyStatus()
    if (store.runtimeMode === 'deepseek-official' && store.restorePending) await store.initSession()
  } catch (error) {
    store.invalidateTrialConnection()
    tokenPresent.value = hasTrialAuthorization(defaultBaseUrl())
    errorMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    loading.value = false
  }
}

async function onModeChange(mode: 'offline-mock' | 'deepseek-official') {
  loading.value = true
  errorMessage.value = ''
  try {
    await store.setRuntimeMode(mode)
  } catch (error) {
    store.invalidateTrialConnection()
    errorMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    loading.value = false
  }
}

async function onSubmitKey() {
  if (!canSubmitKey.value) return
  const keyToSubmit = inputKey.value.trim()
  inputKey.value = '' // 提交后前端立即清空内存中的明文
  loading.value = true
  try {
    await store.submitApiKey(keyToSubmit)
  } catch (error) {
    store.invalidateTrialConnection()
    errorMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    loading.value = false
  }
}

async function onClearKey() {
  loading.value = true
  try {
    await store.revokeApiKey()
  } catch (error) {
    store.invalidateTrialConnection()
    errorMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.official-settings-panel {
  min-width: 0;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  padding: 14px 16px;
  font-size: 13px;
  animation: fadeIn 0.2s ease;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: translateY(0); }
}

.settings-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.settings-title {
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  color: #1e293b;
}

.icon-btn {
  background: none;
  border: none;
  cursor: pointer;
  font-size: 14px;
  color: #64748b;
  padding: 4px;
}

.settings-section {
  margin-bottom: 12px;
}

.section-label {
  display: block;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}

.mode-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mode-option {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.mode-option.active {
  border-color: #4f46e5;
  background: #eef2ff;
}

.option-content {
  display: flex;
  flex-direction: column;
}

.option-title {
  font-weight: 600;
  color: #1e293b;
}

.option-desc {
  font-size: 11px;
  color: #64748b;
  margin-top: 2px;
}

.budget-card {
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 10px;
  margin-bottom: 10px;
}

.budget-title {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 6px;
}

.budget-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  text-align: center;
}

.budget-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.b-label {
  font-size: 10px;
  color: #64748b;
}

.b-value {
  font-size: 12px;
  font-weight: 700;
  color: #0f172a;
}

.b-value.spent {
  color: #d97706;
}

.b-value.remain {
  color: #16a34a;
}

.key-control-box {
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 10px;
}

.key-status-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.badge-configured {
  background: #dcfce7;
  color: #166534;
  font-size: 11px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 4px;
}

.btn-revoke {
  background: #fee2e2;
  color: #991b1b;
  border: 1px solid #fca5a5;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 11px;
  cursor: pointer;
  font-weight: 600;
}

.btn-revoke:hover {
  background: #fecaca;
}

.key-input-row {
  display: flex;
  gap: 6px;
}

.key-input {
  min-width: 0;
  width: 0;
  flex: 1;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  padding: 6px 8px;
  font-size: 12px;
}

.key-input:focus {
  outline: none;
  border-color: #4f46e5;
}

.btn-submit-key {
  background: #4f46e5;
  color: #fff;
  border: none;
  border-radius: 4px;
  padding: 6px 14px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.btn-submit-key:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.key-hint {
  margin: 6px 0 0 0;
  font-size: 10px;
  color: #64748b;
  line-height: 1.4;
}
</style>
