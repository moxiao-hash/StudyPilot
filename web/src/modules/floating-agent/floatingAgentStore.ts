// M1-Z1 薄前端 store：悬浮 Agent 状态机（离线演示合成数据）。
// 仅消费 M1 契约事件（ASSISTANT_DELTA, CALL_*, TURN_*, INTERACTION_REQUIRED 等）。
// 不订阅第二套 AgentHandle；后端唯一 TS 控制插件负责真实 Runtime。
// R-Z2：网络动作经 floatingAgentClient 走真实 Python 管理面 API。
import { ref } from 'vue'
import { defineStore } from 'pinia'
import {
  clearKey as apiClearKey,
  closeSession as apiClose,
  createSession as apiCreate,
  getKeyStatus as apiGetKeyStatus,
  resumeSession as apiResume,
  submitKey as apiSubmitKey,
  defaultBaseUrl,
  getSessionData,
  hasTrialAuthorization,
  logoutLocalTrial,
  openEventStream,
  sendPrompt as apiPrompt,
  stopTurn as apiStop,
  type EventStreamHandle,
  type KeyStatusResult,
  type WireEvent,
} from './floatingAgentClient'

export type ConnState = 'idle' | 'connecting' | 'connected' | 'disconnected'

export interface FloatingAgentEvent {
  eventId: string
  sequence: number
  type: string
  turnId?: string
  callId?: string
  payload?: Record<string, unknown>
}

export interface ToolCallView {
  callId: string
  toolName: string
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'PENDING' | 'DENIED'
  summary?: string
}

export interface TurnView {
  turnId: string
  textContent: string
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export const useFloatingAgentStore = defineStore('floatingAgent', () => {
  // 离线演示与运行模式
  const offlineDemo = ref(true)
  const runtimeMode = ref<'offline-mock' | 'deepseek-official'>('offline-mock')
  const keyConfigured = ref(false)
  const budgetInfo = ref<KeyStatusResult['budget'] | null>(null)
  const showSettings = ref(false)

  const demoLabel = ref('离线演示 · 合成数据（M1，不接真实模型/用户数据）')

  const open = ref(false)
  const working = ref(false)
  const stopRequested = ref(false)
  const endReason = ref<string | null>(null)
  const connState = ref<ConnState>('idle')
  const lastSequence = ref(0)
  const seenEventIds = ref(new Set<string>())
  const turnText = ref('')
  const activeTurnId = ref<string | null>(null)
  const toolCalls = ref<ToolCallView[]>([])

  const activeTurn = ref<TurnView | null>(null)

  function openPanel() {
    open.value = true
  }
  function closePanel() {
    open.value = false
  }

  function applyEvent(e: FloatingAgentEvent) {
    if (seenEventIds.value.has(e.eventId)) return
    seenEventIds.value.add(e.eventId)
    if (e.sequence > lastSequence.value) lastSequence.value = e.sequence
    switch (e.type) {
      case 'TURN_STARTED':
        // 轮次边界：上一轮的流式视图落盘为历史消息，避免新轮 delta 拼接旧文本
        if (activeTurn.value !== null && activeTurn.value.textContent.length > 0) {
          messages.value.push({ role: 'assistant', content: activeTurn.value.textContent })
        }
        activeTurn.value = null
        turnText.value = ''
        activeTurnId.value = e.turnId ?? null
        working.value = true
        endReason.value = null
        break
      case 'ASSISTANT_DELTA': {
        const content = (e.payload?.content as string) ?? ''
        turnText.value += content
        if (!activeTurn.value) {
          activeTurn.value = { turnId: e.turnId ?? '', textContent: content }
        } else {
          activeTurn.value.textContent += content
        }
        break
      }
      case 'ASSISTANT_MESSAGE': {
        // 完整回复替换正在累积的 delta 文本（契约：完整消息一次到达时）
        const content = (e.payload?.content as string) ?? ''
        if (!activeTurn.value) {
          activeTurn.value = { turnId: e.turnId ?? '', textContent: content }
        } else {
          activeTurn.value.textContent = content
        }
        break
      }
      case 'CALL_STARTED': {
        const callId = e.callId ?? ''
        toolCalls.value.push({ callId, toolName: (e.payload?.toolName as string) ?? '', status: 'RUNNING' })
        break
      }
      case 'CALL_FINISHED': {
        const callId = e.callId ?? ''
        const call = toolCalls.value.find(c => c.callId === callId)
        if (call) {
          call.status = ((e.payload?.status as ToolCallView['status']) ?? 'FAILED')
          call.summary = (e.payload?.summary as string) ?? undefined
        }
        break
      }
      case 'TURN_FINISHED':
        working.value = false
        stopRequested.value = false
        endReason.value = (e.payload?.endReason as string) ?? 'FAILED'
        if (activeTurn.value !== null && activeTurn.value.textContent.length > 0) {
          messages.value.push({ role: 'assistant', content: activeTurn.value.textContent })
          activeTurn.value = null
        }
        break
      case 'ERROR':
        working.value = false
        endReason.value = 'FAILED'
        break
    }
  }

  function markConnecting() { connState.value = 'connecting' }
  function markConnected() { connState.value = 'connected' }
  function markDisconnected() { connState.value = 'disconnected' }

  function stop() {
    stopRequested.value = true
  }

  function newTurn() {
    activeTurn.value = null
    turnText.value = ''
    activeTurnId.value = null
    toolCalls.value = []
    lastSequence.value = 0
    seenEventIds.value = new Set()
    working.value = false
    endReason.value = null
    stopRequested.value = false
  }

  // ---------------- 网络状态（R-Z2：真实 API / SSE） ----------------
  const sessionId = ref<string | null>(null)
  const lastError = ref<string | null>(null)
  const streamFatal = ref(false)
  const messages = ref<ChatMessage[]>([])
  let eventStream: EventStreamHandle | null = null
  let sendInFlight = false
  let sessionGen = 0

  function ensureStream(baseUrl: string): void {
    if (eventStream !== null || sessionId.value === null) return
    const sid = sessionId.value
    eventStream = openEventStream({
      baseUrl,
      sessionId: sid,
      initialFrom: 0,
      getCursor: () => lastSequence.value,
      onEvent: (e: WireEvent) => applyEvent(e),
      onStateChange: (s) => {
        if (s === 'connected') { connState.value = 'connected'; streamFatal.value = false }
        else if (s === 'reconnecting') connState.value = 'disconnected'
        else { connState.value = 'disconnected'; streamFatal.value = true; lastError.value = '事件流连接失败（Agent 服务不可达）' }
      },
    })
  }

  const DEMO_SESSION_STORAGE_KEY = 'studypilot.m1.floatingSessionId'
  const restarting = ref(false)
  let restartPromise: Promise<void> | null = null

  /** 面板打开时调用：优先复用 sessionStorage 中未关闭会话，避免刷新重复创建。 */
  async function initSession(baseUrl = defaultBaseUrl()): Promise<void> {
    if (sessionId.value !== null) { ensureStream(baseUrl); return }
    connState.value = 'connecting'

    // 1. 尝试从 sessionStorage 复用已有会话（页面刷新不新建 worker 实例）
    try {
      const savedSid = runtimeMode.value === 'offline-mock' ? sessionStorage.getItem(DEMO_SESSION_STORAGE_KEY) : null
      if (savedSid) {
        const snap = await getSessionData(baseUrl, savedSid, 'snapshot')
        if (snap) {
          if (snap.status !== 'CLOSED') {
            sessionId.value = savedSid
            lastError.value = null
            // 恢复历史事件
            try {
              const evData = await getSessionData(baseUrl, savedSid, 'events/range?frm=1')
              if (evData) {
                for (const ev of ((evData.events ?? []) as WireEvent[])) {
                  applyEvent(ev)
                }
              }
            } catch {
              // ignore
            }
            ensureStream(baseUrl)
            return
          }
        }
        sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
      }
    } catch {
      // ignore
    }

    // 2. 正常新建会话
    try {
      const out = await apiCreate(baseUrl, runtimeMode.value)
      sessionId.value = out.sessionId
      try {
        if (runtimeMode.value === 'offline-mock') sessionStorage.setItem(DEMO_SESSION_STORAGE_KEY, out.sessionId)
      } catch {
        // ignore
      }
      lastError.value = null
      ensureStream(baseUrl)
    } catch (e) {
      connState.value = 'disconnected'
      lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** 发送用户输入：乐观上屏，messageId 幂等键。 */
  async function sendUserMessage(text: string, baseUrl = defaultBaseUrl()): Promise<void> {
    const content = text.trim()
    // 同步 in-flight 守卫：keydown 与表单 submit 双触发时只发一次
    if (content.length === 0 || working.value || sendInFlight) return
    sendInFlight = true
    try {
      if (sessionId.value === null) await initSession(baseUrl)
      if (sessionId.value === null) return
      const messageId = `msg-${crypto.randomUUID()}`
      messages.value.push({ role: 'user', content })
      working.value = true
      endReason.value = null
      try {
        const out = await apiPrompt(baseUrl, sessionId.value, messageId, content)
        lastError.value = null
        if (out.status === 'NO_OP') {
          messages.value.push({ role: 'assistant', content: '（该消息已处理过：worker 重启后同 messageId 重试被幂等拒绝）' })
          working.value = false
        }
      } catch (e: unknown) {
        // 如果 worker 进程死亡或会话因 stop 停止，自动调用 resumeSession 恢复同一 session 后重发
        const errStr = String(e)
        if ((errStr.includes('resume') || errStr.includes('stopped')) && sessionId.value) {
          try {
            await apiResume(baseUrl, sessionId.value)
            lastError.value = null
            ensureStream(baseUrl)
            const out = await apiPrompt(baseUrl, sessionId.value, messageId, content)
            if (out.status === 'NO_OP') {
              messages.value.push({ role: 'assistant', content: '（该消息已处理过：worker 重启后同 messageId 重试被幂等拒绝）' })
              working.value = false
            }
            return
          } catch (resumeErr) {
            working.value = false
            lastError.value = resumeErr instanceof Error ? resumeErr.message : String(resumeErr)
            return
          }
        }
        working.value = false
        lastError.value = e instanceof Error ? e.message : String(e)
      }
    } finally {
      sendInFlight = false
    }
  }

  /** 真实 Stop：转发 cancel，在飞轮次由通道如实投影 CANCELLED。 */
  async function requestStop(baseUrl = defaultBaseUrl()): Promise<void> {
    stopRequested.value = true
    if (sessionId.value === null) return
    try {
      await apiStop(baseUrl, sessionId.value)
      lastError.value = null
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** 新建会话：互斥防并发，彻底清理旧存储与流，等待旧会话关闭，显式调用 apiCreate 创建新 ID。 */
  async function restartSession(baseUrl = defaultBaseUrl()): Promise<void> {
    if (restartPromise !== null) {
      return restartPromise
    }
    restarting.value = true
    const myGen = ++sessionGen
    restartPromise = (async () => {
      try {
        const old = sessionId.value ?? (typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(DEMO_SESSION_STORAGE_KEY) : null)
        eventStream?.close()
        eventStream = null
        try {
          sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
        } catch {
          // ignore
        }
        sessionId.value = null
        newTurn()
        messages.value.splice(0, messages.value.length)
        streamFatal.value = false

        let closeError: string | null = null
        // R-Z5: 显式等待旧会话关闭
        if (old !== null) {
          try {
            await apiClose(baseUrl, old)
          } catch (err) {
            closeError = err instanceof Error ? err.message : String(err)
            lastError.value = closeError
          }
        }

        // R-Z8: 如果在等待关闭期间触发了 closeAndReset() / 退出演示，放弃新建
        if (myGen !== sessionGen) {
          return
        }

        // 显式创建全新会话（调用 apiCreate，绝不调用可能从缓存复用旧 ID 的 initSession）
        connState.value = 'connecting'
        try {
          const out = await apiCreate(baseUrl, runtimeMode.value)
          if (myGen !== sessionGen) return
          sessionId.value = out.sessionId
          try {
            if (runtimeMode.value === 'offline-mock') sessionStorage.setItem(DEMO_SESSION_STORAGE_KEY, out.sessionId)
          } catch {
            // ignore
          }
          if (closeError) {
            lastError.value = `Close error: ${closeError}`
          } else {
            lastError.value = null
          }
          ensureStream(baseUrl)
        } catch (e) {
          connState.value = 'disconnected'
          lastError.value = e instanceof Error ? e.message : String(e)
        }
      } finally {
        restarting.value = false
        restartPromise = null
      }
    })()
    return restartPromise
  }

  /** 演示退出或登出：彻底清理本模式会话、SSE、ID 与游标。 */
  async function closeAndReset(baseUrl = defaultBaseUrl()): Promise<void> {
    sessionGen++
    const old = sessionId.value ?? (typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(DEMO_SESSION_STORAGE_KEY) : null)
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    try {
      sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
    } catch {
      // ignore
    }
    newTurn()
    messages.value.splice(0, messages.value.length)
    streamFatal.value = false
    lastError.value = null
    if (old !== null) {
      try {
        await apiClose(baseUrl, old)
      } catch {
        // ignore
      }
    }
    if (hasTrialAuthorization(baseUrl)) {
      try { await logoutLocalTrial(baseUrl) }
      catch (e) { lastError.value = e instanceof Error ? e.message : String(e) }
    }
    keyConfigured.value = false
    budgetInfo.value = null
    runtimeMode.value = 'offline-mock'
  }

  /** 获取 API Key 配置与预算状态。 */
  async function refreshKeyStatus(baseUrl = defaultBaseUrl()): Promise<void> {
    try {
      const res = await apiGetKeyStatus(baseUrl)
      keyConfigured.value = res.configured
      budgetInfo.value = res.budget ?? null
    } catch (e) {
      keyConfigured.value = false
      budgetInfo.value = null
      lastError.value = e instanceof Error ? e.message : String(e)
      throw e
    }
  }

  /** 切换运行模式；若有活跃会话则重新创建，避免静默切换 provider。 */
  async function setRuntimeMode(mode: 'offline-mock' | 'deepseek-official', baseUrl = defaultBaseUrl()): Promise<void> {
    if (runtimeMode.value === mode) return
    if (mode === 'deepseek-official') await refreshKeyStatus(baseUrl)
    const previousMode = runtimeMode.value
    const previousSession = sessionId.value
    if (previousSession) {
      // Keep the previous provider selected unless its session was actually closed.
      await apiClose(baseUrl, previousSession)
      eventStream?.close()
      eventStream = null
      sessionId.value = null
      sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
      newTurn()
      messages.value = []
    }
    runtimeMode.value = mode
    if (previousMode !== mode && (mode === 'offline-mock' || keyConfigured.value)) await initSession(baseUrl)
  }

  /** 提交本地开发临时 API Key（提交后内存保存，清空前端临时值）。 */
  async function submitApiKey(key: string, baseUrl = defaultBaseUrl()): Promise<void> {
    await apiSubmitKey(baseUrl, key)
    await refreshKeyStatus(baseUrl)
    if (runtimeMode.value === 'deepseek-official' && sessionId.value === null) {
      await initSession(baseUrl)
    }
  }

  /** 撤销本地开发临时 API Key；若处于官方模式立即关闭活跃会话。 */
  async function revokeApiKey(baseUrl = defaultBaseUrl()): Promise<void> {
    await apiClearKey(baseUrl)
    keyConfigured.value = false
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
    newTurn()
    messages.value = []
    await refreshKeyStatus(baseUrl)
  }

  function toggleSettings(): void {
    showSettings.value = !showSettings.value
  }

  /** 组件卸载时释放事件流。 */
  function dispose(): void {
    eventStream?.close()
    eventStream = null
  }

  return {
    offlineDemo,
    runtimeMode,
    keyConfigured,
    budgetInfo,
    showSettings,
    toggleSettings,
    refreshKeyStatus,
    setRuntimeMode,
    submitApiKey,
    revokeApiKey,
    demoLabel,
    open,
    openPanel,
    closePanel,
    working,
    stopRequested,
    stop,
    newTurn,
    endReason,
    connState,
    markConnecting,
    markConnected,
    markDisconnected,
    lastSequence,
    seenEventIds,
    activeTurn,
    activeTurnId,
    toolCalls,
    applyEvent,
    // 网络（R-Z2 & R-Z5 & R-Z8）
    sessionId,
    lastError,
    streamFatal,
    restarting,
    messages,
    initSession,
    sendUserMessage,
    requestStop,
    restartSession,
    closeAndReset,
    dispose,
  }
})
