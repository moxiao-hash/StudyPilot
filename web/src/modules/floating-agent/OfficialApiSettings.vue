<template>
  <div class="official-settings-panel" data-testid="official-api-settings">
    <div v-if="!props.embedded" class="settings-header">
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

    <!-- 本机配对与授权连接区 -->
    <div class="settings-section" data-testid="pairing-section">
      <label class="section-label">本机 Agent 配对连接</label>

      <!-- 已授权/已核验状态 -->
      <div v-if="authorized" class="connected-card" data-testid="pairing-connected-box">
        <p class="connected-badge" data-testid="trial-authorized">
          ✓ 本次连接已核验 · <time :datetime="verifiedTime">{{ verifiedTime }}</time>
        </p>
        <div class="connected-actions">
          <button class="btn-subtle" data-testid="trial-recheck-btn" :disabled="loading" @click="recheckConnection">
            重新核验
          </button>
          <button class="btn-disconnect" data-testid="trial-disconnect-btn" :disabled="loading" @click="onDisconnect">
            断开连接
          </button>
        </div>
      </div>

      <!-- 配对确认中 (等待本机启动端确认) -->
      <div v-else-if="pairingState === 'pending' && pairingHandle" class="pairing-pending-card" data-testid="pairing-pending-box">
        <div class="compare-box">
          <span class="compare-title">本机核对比较码</span>
          <span class="compare-code" data-testid="pairing-compare-code">{{ pairingHandle.compareCode }}</span>
          <span class="compare-tip">请在启动终端确认此码以完成配对</span>
        </div>
        <div class="pairing-meta">
          <div class="meta-item">来源: <strong data-testid="pairing-origin">{{ pairingHandle.origin }}</strong></div>
          <div class="meta-item">所有者: <strong data-testid="pairing-owner">{{ pairingHandle.owner }}</strong></div>
        </div>
        <p class="pairing-instructions" data-testid="pairing-status-pending">
          ⏳ 等待本机终端确认指令... 凭据将通过加密通道在内存下发。
        </p>
        <button class="btn-cancel-pair" data-testid="pairing-cancel-btn" @click="onCancelPairing">
          取消连接
        </button>
      </div>

      <!-- 未连接 / 初始 / 终态 (denied/expired/cancelled/failure) -->
      <div v-else class="pairing-entry-card">
        <p v-if="pairingState === 'denied'" class="pairing-msg error-text" data-testid="pairing-status-denied">
          ❌ 本机启动端已拒绝本次配对。
        </p>
        <p v-else-if="pairingState === 'expired'" class="pairing-msg warn-text" data-testid="pairing-status-expired">
          ⌛ 配对请求已超时过期（120秒），请重新发起。
        </p>
        <p v-else-if="pairingState === 'cancelled'" class="pairing-msg muted-text" data-testid="pairing-status-cancelled">
          已取消本次配对请求。
        </p>
        <p v-else-if="pairingState === 'failure'" class="pairing-msg error-text" data-testid="pairing-status-failure">
          配对失败：{{ pairingErrorMessage }}
        </p>

        <p data-testid="trial-unverified" class="unverified-hint">
          {{ tokenPresent ? '令牌保留在本页内存，当前连接尚未核验。' : '当前连接尚未核验，请点击下方连接本机 Agent。' }}
        </p>

        <div class="pairing-action-row">
          <button
            class="btn-pair-primary"
            data-testid="local-pair-start-btn"
            :disabled="loading"
            @click="onStartPairing"
          >
            {{ pairingState === 'idle' ? '连接本机 Agent' : '重新连接本机 Agent' }}
          </button>
          <button v-if="tokenPresent" class="btn-subtle" data-testid="trial-recheck-btn" :disabled="loading" @click="recheckConnection">
            重新核验连接
          </button>
        </div>
      </div>

      <!-- 高级连接兼容 (折叠：手动 token 录入，保留既有测试与旧访问兼容) -->
      <details class="advanced-compat" data-testid="advanced-compat-details">
        <summary class="advanced-compat-summary">高级连接兼容 (手动输入口令)</summary>
        <div class="key-input-row" style="margin-top: 8px;">
          <input
            id="local-trial-token"
            v-model="inputToken"
            class="key-input"
            type="password"
            autocomplete="off"
            data-testid="trial-token-input"
            placeholder="由本机开发启动者提供"
            :disabled="loading"
          />
          <button class="btn-subtle" data-testid="trial-authorize-btn" :disabled="loading || !inputToken.trim()" @click="onAuthorize">
            授权
          </button>
        </div>
        <p class="key-hint">常规使用推荐使用“连接本机 Agent”。此项仅供兼容手动指定控制口令模式。</p>
      </details>

      <p v-if="errorMessage" role="alert" data-testid="settings-error" class="error-text" style="margin-top: 8px;">
        {{ errorMessage }}
      </p>
    </div>

    <div v-if="!props.embedded" class="settings-section" data-testid="runtime-source-settings" role="status">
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
      <!-- 预算与消耗：嵌入模式默认折叠收起，不抢占主表单；非嵌入保留展示 -->
      <details v-if="props.embedded" class="embedded-diagnostics" data-testid="embedded-diagnostics-details">
        <summary class="embedded-diagnostics-summary">高级诊断与预算详情（原子持久账本）</summary>
        <div class="budget-card" style="margin-top: 8px;">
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
        <div class="settings-section" data-testid="runtime-source-settings" role="status" style="margin-top: 8px;">
          <strong>{{ store.sourceLabel }}</strong>
          <p>{{ store.sourceDescription }}</p>
        </div>
      </details>

      <div v-else class="budget-card">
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

      <!-- API Key 录入与状态：保留在主表单可达 -->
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
import {
  authorizeLocalTrial,
  defaultBaseUrl,
  hasTrialAuthorization,
  logoutLocalTrial,
} from './floatingAgentClient'
import {
  startLocalPairing,
  type LocalPairingHandle,
} from './localPairing'

const props = withDefaults(defineProps<{ embedded?: boolean }>(), { embedded: false })
const store = useFloatingAgentStore()
const inputToken = ref('')
const tokenPresent = ref(hasTrialAuthorization(defaultBaseUrl()))
const authorized = computed(() => tokenPresent.value && store.trialConnectionBaseUrl === defaultBaseUrl() && store.trialConnectionVerifiedAt !== null)
const verifiedTime = computed(() => store.trialConnectionVerifiedAt === null ? '' : new Date(store.trialConnectionVerifiedAt).toISOString())
const errorMessage = ref('')
const inputKey = ref('')
const loading = ref(false)

// 本机配对状态机
type PairingState = 'idle' | 'pending' | 'approved' | 'denied' | 'expired' | 'cancelled' | 'failure'
const pairingState = ref<PairingState>('idle')
const pairingHandle = ref<LocalPairingHandle | null>(null)
const pairingErrorMessage = ref('')
let pollTimer: ReturnType<typeof setTimeout> | undefined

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

function invalidateConnection() {
  store.invalidateTrialConnection()
}

function onVisibilityChange() {
  if (document.visibilityState === 'hidden') invalidateConnection()
  else void recheckConnection()
}

onMounted(() => {
  // 挂载/切 tab 用既有内存凭据只读核验，不清空核验状态（避免每次进入设置都重配）
  window.addEventListener('focus', recheckConnection)
  window.addEventListener('blur', invalidateConnection)
  window.addEventListener('offline', invalidateConnection)
  document.addEventListener('visibilitychange', onVisibilityChange)
  void recheckConnection()
})

onUnmounted(() => {
  disposed = true
  clearTimeout(pollTimer)
  clearTimeout(expiryTimer)
  // 切 tab / 离开设置不得清除本机配对凭据或聊天：仅停止本面板的轮询与监听。
  if (pairingHandle.value && !pairingHandle.value.isClosed()) {
    void pairingHandle.value.cancel()
  }
  pairingHandle.value = null
  window.removeEventListener('focus', recheckConnection)
  window.removeEventListener('blur', invalidateConnection)
  window.removeEventListener('offline', invalidateConnection)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})

const canSubmitKey = computed(() => {
  const k = inputKey.value.trim()
  return k.startsWith('sk-') && k.length >= 16
})

async function pollPairing() {
  const handle = pairingHandle.value
  if (!handle || handle.isClosed() || disposed) return
  try {
    const res = await handle.poll()
    if (disposed || pairingState.value === 'cancelled') return
    pairingState.value = res.status
    if (res.status === 'pending') {
      pollTimer = setTimeout(pollPairing, 500)
      return
    }
    if (res.status === 'approved') {
      tokenPresent.value = hasTrialAuthorization(defaultBaseUrl())
      await store.refreshKeyStatus()
      if (store.runtimeMode === 'deepseek-official' && store.restorePending) {
        await store.initSession()
      }
    }
  } catch (err: unknown) {
    if (disposed || pairingState.value === 'cancelled') return
    pairingState.value = 'failure'
    pairingErrorMessage.value = err instanceof Error ? err.message : String(err)
  } finally {
    if (pairingState.value !== 'pending') {
      loading.value = false
    }
  }
}

async function onStartPairing() {
  clearTimeout(pollTimer)
  errorMessage.value = ''
  pairingErrorMessage.value = ''
  loading.value = true
  pairingState.value = 'pending'
  try {
    const handle = await startLocalPairing(defaultBaseUrl())
    pairingHandle.value = handle
    pollTimer = setTimeout(pollPairing, 300)
  } catch (err: unknown) {
    pairingState.value = 'failure'
    pairingErrorMessage.value = err instanceof Error ? err.message : String(err)
    loading.value = false
  }
}

async function onCancelPairing() {
  clearTimeout(pollTimer)
  pairingState.value = 'cancelled'
  loading.value = true
  try {
    await pairingHandle.value?.cancel()
  } finally {
    loading.value = false
  }
}

async function onDisconnect() {
  loading.value = true
  errorMessage.value = ''
  try {
    await logoutLocalTrial(defaultBaseUrl())
  } catch (err: unknown) {
    errorMessage.value = err instanceof Error ? err.message : String(err)
  } finally {
    store.invalidateTrialConnection()
    tokenPresent.value = hasTrialAuthorization(defaultBaseUrl())
    pairingState.value = 'idle'
    pairingHandle.value = null
    loading.value = false
  }
}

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

.connected-card {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  border-radius: 6px;
  padding: 10px 12px;
}

.connected-badge {
  color: #065f46;
  font-weight: 600;
  font-size: 12px;
  margin: 0 0 8px 0;
}

.connected-actions {
  display: flex;
  gap: 8px;
}

.btn-disconnect {
  background: #fee2e2;
  color: #991b1b;
  border: 1px solid #fca5a5;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 11px;
  cursor: pointer;
  font-weight: 600;
}

.btn-disconnect:hover {
  background: #fecaca;
}

.btn-subtle {
  background: #fff;
  border: 1px solid #cbd5e1;
  color: #334155;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 11px;
  cursor: pointer;
  font-weight: 500;
}

.btn-subtle:hover {
  background: #f1f5f9;
}

.pairing-pending-card {
  background: #f0fdf4;
  border: 1px solid #86efac;
  border-radius: 6px;
  padding: 12px;
  text-align: center;
}

.compare-box {
  background: #fff;
  border: 1px dashed #22c55e;
  border-radius: 6px;
  padding: 8px;
  margin-bottom: 8px;
}

.compare-title {
  display: block;
  font-size: 11px;
  color: #166534;
  font-weight: 600;
}

.compare-code {
  display: block;
  font-size: 24px;
  font-weight: 800;
  letter-spacing: 4px;
  color: #15803d;
  margin: 4px 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.compare-tip {
  display: block;
  font-size: 11px;
  color: #64748b;
}

.pairing-meta {
  display: flex;
  justify-content: space-around;
  font-size: 11px;
  color: #475569;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  padding: 4px 6px;
  margin-bottom: 8px;
}

.pairing-instructions {
  font-size: 12px;
  color: #166534;
  margin: 0 0 10px 0;
  line-height: 1.4;
}

.btn-cancel-pair {
  background: #fff;
  border: 1px solid #fca5a5;
  color: #b91c1c;
  padding: 5px 12px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.btn-cancel-pair:hover {
  background: #fef2f2;
}

.pairing-entry-card {
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 10px 12px;
}

.pairing-msg {
  font-size: 12px;
  font-weight: 600;
  margin: 0 0 8px 0;
}

.unverified-hint {
  font-size: 12px;
  color: #64748b;
  margin: 0 0 8px 0;
}

.pairing-action-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.btn-pair-primary {
  background: #4f46e5;
  color: #fff;
  border: none;
  border-radius: 4px;
  padding: 6px 14px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}

.btn-pair-primary:hover {
  background: #4338ca;
}

.btn-pair-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.advanced-compat {
  margin-top: 6px;
  border-top: 1px dashed #e2e8f0;
  padding-top: 6px;
}

.advanced-compat-summary {
  font-size: 11px;
  color: #64748b;
  cursor: pointer;
  user-select: none;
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

.error-text {
  color: #dc2626;
}

.warn-text {
  color: #d97706;
}

.muted-text {
  color: #64748b;
}

.embedded-diagnostics {
  margin-bottom: 10px;
  background: #fff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 8px 10px;
}

.embedded-diagnostics-summary {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  cursor: pointer;
  user-select: none;
}
</style>
