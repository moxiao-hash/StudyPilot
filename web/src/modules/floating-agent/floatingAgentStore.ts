// M1-Z1 薄前端 store：悬浮 Agent 状态机（离线演示合成数据）。
// 仅消费 M1 契约事件（ASSISTANT_DELTA, CALL_*, TURN_*, INTERACTION_REQUIRED 等）。
// 不订阅第二套 AgentHandle；后端唯一 TS 控制插件负责真实 Runtime。
// R-Z2：网络动作经 floatingAgentClient 走真实 Python 管理面 API。
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import {
  clearKey as apiClearKey,
  closeSession as apiClose,
  createSession as apiCreate,
  getKeyStatus as apiGetKeyStatus,
  listSessions as apiListSessions,
  resumeSession as apiResume,
  sendRespond as apiRespond,
  sendSteer as apiSteer,
  submitKey as apiSubmitKey,
  defaultBaseUrl,
  getSessionData,
  decideTaskAction,
  hasTrialAuthorization,
  logoutLocalTrial,
  openEventStream,
  sendPrompt as apiPrompt,
  setBusinessTokenSupplier,
  stopTurn as apiStop,
  uploadAttachment as apiUploadAttachment,
  MAX_ATTACHMENT_BYTES,
  type AgentAttachment,
  type EventStreamHandle,
  type KeyStatusResult,
  type RuntimeSource,
  type SessionSummary,
  type WireEvent,
} from './floatingAgentClient'
import type { TaskActionView } from './AgentTaskActionCard.vue'
import type { PendingQuestionView } from './AgentQuestionCard.vue'
import { extractPageContextFromWindow, type PageContextPayload } from './pageContext'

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
  attachments?: AgentAttachment[]
}

export type RuntimeMode = 'offline-mock' | 'deepseek-official'
interface SessionMetadata {
  mode: RuntimeMode
  baseUrl: string
  owner: string
  sessionId: string | null
  configVersion: string | null
}
const METADATA_PREFIX = 'studypilot.m1.floatingSession.v2:'
const PANEL_OPEN_STORAGE_KEY = 'studypilot.m1.floatingPanelOpen'
function metadataKey(baseUrl: string) { return METADATA_PREFIX + encodeURIComponent(baseUrl) }
function readMetadata(baseUrl: string): SessionMetadata | null {
  try {
    const raw = sessionStorage.getItem(metadataKey(baseUrl))
    if (!raw) return null
    const data = JSON.parse(raw) as SessionMetadata
    if (Object.keys(data).some(key => !['mode', 'baseUrl', 'owner', 'sessionId', 'configVersion'].includes(key))
      || data.baseUrl !== baseUrl || !['offline-mock', 'deepseek-official'].includes(data.mode)
      || typeof data.owner !== 'string' || !(data.sessionId === null || typeof data.sessionId === 'string')
      || !(data.configVersion === null || typeof data.configVersion === 'string')) throw Error('会话恢复信息无效')
    return data
  } catch (error) {
    if (error instanceof SyntaxError) throw Error('会话恢复信息损坏，请明确退出或重新选择模式')
    throw error
  }
}

function hasRetainedSession(baseUrl = defaultBaseUrl()): boolean {
  try {
    return readMetadata(baseUrl)?.sessionId != null
  } catch {
    return false
  }
}

function shouldAutoRestorePanel(baseUrl = defaultBaseUrl()): boolean {
  try {
    if (typeof sessionStorage === 'undefined') return false
    return sessionStorage.getItem(PANEL_OPEN_STORAGE_KEY) === '1' && hasRetainedSession(baseUrl)
  } catch {
    return false
  }
}

export const useFloatingAgentStore = defineStore('floatingAgent', () => {
  try {
    const authStore = useAuthStore()
    setBusinessTokenSupplier(() => authStore.accessToken)
  } catch {
    // 单元测试中 pinia 未激活时安全忽略
  }

  // 离线演示与运行模式
  const offlineDemo = ref(true)
  const runtimeMode = ref<RuntimeMode>('offline-mock')
  const awaitingAuthorization = ref(false)
  const restorePending = ref(false)
  const configVersion = ref<string | null>(null)
  const sessionOwner = ref('offline-demo')
  let activeBaseUrl = defaultBaseUrl()
  // 设置分区复用同一个悬浮 Agent 服务地址，避免设置与聊天使用不同目标。
  const baseUrlForSettings = defaultBaseUrl()
  let retained: SessionMetadata | null = null
  let initialized = false
  let initPromise: Promise<void> | null = null
  const keyConfigured = ref(false)
  const budgetInfo = ref<KeyStatusResult['budget'] | null>(null)
  const showSettings = ref(false)
  const runtimeSource = ref<RuntimeSource | null>(null)
  const settingsSource = ref<RuntimeSource | null>(null)
  const trialConnectionVerifiedAt = ref<number | null>(null)
  const trialConnectionBaseUrl = ref<string | null>(null)
  // 响应式直连模式：首次核验服务 accessMode=local-direct 后置真，不依赖非响应式 Map
  const directMode = ref(false)
  let verificationGeneration = 0
  function invalidateTrialConnection(): void {
    verificationGeneration++
    trialConnectionVerifiedAt.value = null
    trialConnectionBaseUrl.value = null
  }
  const sourceLabel = computed(() => {
    const source = runtimeSource.value
    const validSession = source && source.sessionId !== null && source.configVersion !== null && source.sessionId === sessionId.value && source.configVersion === configVersion.value
    const current = validSession ? source : sessionId.value === null && runtimeMode.value === 'deepseek-official' ? settingsSource.value : null
    if (!current) return '运行来源待核验'
    if (current.transport === 'fake-wire') return '工程测试 · Fake Wire'
    if (current.transport === 'offline-mock') return '离线演示 · 模拟响应'
    if (current.transport !== 'official' || current.provider !== 'deepseek-official' || current.model !== 'deepseek-flash'
      || current.protocol !== 'chat-completions' || current.endpoint !== 'https://api.deepseek.com') return '运行来源待核验'
    if (current.status === 'awaiting-key') return '官方接线 · 等待 Key'
    if (current.status === 'request-confirmed' && validSession) return '官方请求已确认'
    if (current.status === 'request-failed' && validSession) return '官方请求失败'
    return '官方接线 · 尚未确认请求'
  })
  const sourceDescription = computed(() => {
    const source = runtimeSource.value
    const synthetic = source?.businessSource === 'synthetic-fixture'
    if (sourceLabel.value === '工程测试 · Fake Wire') return '固定模拟回包，仅用于工程链路测试，不代表真实模型能力。'
    if (sourceLabel.value === '官方请求已确认') {
      if (source?.businessSource === 'java-real') return '服务端已确认本会话已接入真实业务工具与官方模型接口。'
      return `服务端已确认本会话收到官方接口完整响应${synthetic ? '；业务工具仍为合成只读数据' : ''}。`
    }
    if (sourceLabel.value === '官方请求失败') {
      const httpStatus = source?.lastHttpStatus ? `（HTTP ${source.lastHttpStatus}）` : ''
      return `本次官方请求失败${httpStatus}，未回退模拟回答；请查看错误状态。${synthetic ? '业务工具仍为合成只读数据。' : ''}`
    }
    if (sourceLabel.value === '官方接线 · 等待 Key') return '等待用户本机录入 API Key；尚未验证真实请求。'
    if (sourceLabel.value === '官方接线 · 尚未确认请求') return '已装配官方接口，尚未确认本会话真实请求；配置状态不代表连通或模型效果。'
    if (sourceLabel.value === '运行来源待核验') return '等待服务端核验当前会话运行来源；模式选择与 Key 配置不代表真实模型已调用。'
    return '固定离线响应，不使用真实模型。'
  })

  const demoLabel = ref('离线演示 · 合成数据')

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
  const pendingQuestion = ref<PendingQuestionView | null>(null)
  const questionSubmitting = ref(false)
  const taskActions = ref<Record<string, TaskActionView>>({})
  const taskActionBusy = ref<Record<string, boolean>>({})

  const TERMINAL_TASK_ACTION_STATUSES = new Set<TaskActionView['status']>([
    'SUCCEEDED',
    'FAILED',
    'REJECTED',
    'EXPIRED',
  ])

  function dismissTerminalTaskActions(): void {
    let changed = false
    const next: Record<string, TaskActionView> = {}
    for (const [id, action] of Object.entries(taskActions.value)) {
      if (TERMINAL_TASK_ACTION_STATUSES.has(action.status)) {
        changed = true
        delete taskActionBusy.value[id]
      } else {
        next[id] = action
      }
    }
    if (changed) {
      taskActions.value = next
    }
  }

  function readTaskAction(value: unknown): TaskActionView | null {
    if (!value || typeof value !== 'object') return null
    const entry = value as TaskActionView
    if (typeof entry.actionId !== 'string' || !/^[0-9a-f-]{36}$/.test(entry.actionId)
      || typeof entry.summary !== 'string' || typeof entry.status !== 'string') return null
    if ((entry.status === 'WAITING_CONFIRMATION' || entry.status === 'WAITING_AUTHORIZATION')
      && entry.expiresAt && Date.parse(entry.expiresAt) <= Date.now()) {
      return { ...entry, status: 'EXPIRED' }
    }
    return entry
  }

  async function updateTaskAction(actionId: string, decision: 'confirm' | 'reject' | 'refresh') {
    const sid = sessionId.value
    const generation = sessionGen
    const entry = taskActions.value[actionId]
    if (!sid || !entry || taskActionBusy.value[actionId]) return
    if (decision !== 'refresh' && entry.status !== 'WAITING_CONFIRMATION') return
    taskActionBusy.value[actionId] = true
    try {
      const data = decision === 'refresh'
        ? await getSessionData(activeBaseUrl, sid, `task-actions/${encodeURIComponent(actionId)}`)
        : await decideTaskAction(activeBaseUrl, sid, actionId, decision)
      const action = readTaskAction(data)
      if (!action || action.actionId !== actionId) throw Error('Invalid task action')
      if (generation === sessionGen) {
        taskActions.value[actionId] = action
        const newlySucceeded = action.status === 'SUCCEEDED'
          && (decision === 'confirm' || entry.status !== 'SUCCEEDED')
        if (newlySucceeded && typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('studypilot:business-data-changed', {
            detail: { toolName: action.toolName ?? 'learning.task.update', actionId, result: action.result },
          }))
        }
      }
    } catch {
      if (generation === sessionGen) taskActions.value[actionId] = { ...entry, status: 'UNKNOWN' }
    } finally {
      if (generation === sessionGen) taskActionBusy.value[actionId] = false
    }
  }
  const sessionHistory = ref<SessionSummary[]>([])
  const showHistory = ref(false)
  const lastBoundPageContext = ref<string | null>(null)
  const compactionNotice = ref<string | null>(null)
  const currentPageContext = ref<PageContextPayload>({})
  const pendingAttachments = ref<AgentAttachment[]>([])
  const uploadingAttachment = ref(false)
  const attachmentError = ref('')

  async function uploadFiles(files: File[], baseUrl = defaultBaseUrl()): Promise<void> {
    if (!files.length || uploadingAttachment.value) return
    attachmentError.value = ''
    for (const file of files) {
      if (file.size > MAX_ATTACHMENT_BYTES) {
        attachmentError.value = `「${file.name}」超过 100MB 上限，无法上传`
        return
      }
      if (file.size === 0) {
        attachmentError.value = `「${file.name}」是空文件，无法上传`
        return
      }
    }
    uploadingAttachment.value = true
    try {
      if (sessionId.value === null || restorePending.value || runtimeMode.value === 'deepseek-official') {
        await initSession(baseUrl)
      }
      if (sessionId.value === null || awaitingAuthorization.value || restorePending.value) {
        attachmentError.value = '会话尚未就绪，请稍后再试'
        return
      }
      for (const file of files) {
        const uploaded = await apiUploadAttachment(baseUrl, sessionId.value, file)
        pendingAttachments.value.push(uploaded)
      }
    } catch (e) {
      attachmentError.value = e instanceof Error ? e.message : '附件上传失败，请稍后重试'
    } finally {
      uploadingAttachment.value = false
    }
  }

  function removePendingAttachment(attachmentId: string): void {
    pendingAttachments.value = pendingAttachments.value.filter((item) => item.attachmentId !== attachmentId)
  }

  function recoverTaskActions() {
    for (const action of Object.values(taskActions.value)) {
      if (['SUCCEEDED', 'FAILED', 'REJECTED', 'EXPIRED'].includes(action.status)) continue
      taskActions.value[action.actionId] = { ...action, status: 'UNKNOWN' }
      void updateTaskAction(action.actionId, 'refresh')
    }
  }

  function setPageContext(ctx: PageContextPayload): void {
    currentPageContext.value = ctx
  }

  function getEffectivePageContext(): PageContextPayload {
    if (Object.keys(currentPageContext.value).length > 0) return currentPageContext.value
    return extractPageContextFromWindow()
  }

  function openPanel() {
    open.value = true
    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.setItem(PANEL_OPEN_STORAGE_KEY, '1')
      }
    } catch {
      // ignore storage failure
    }
    if (sessionId.value !== null && (eventStream === null || streamFatal.value)) {
      ensureStream(activeBaseUrl, true)
    }
  }
  function closePanel() {
    open.value = false
    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.removeItem(PANEL_OPEN_STORAGE_KEY)
      }
    } catch {
      // ignore storage failure
    }
  }

  function applyEvent(e: FloatingAgentEvent, options?: { replay?: boolean }) {
    if (seenEventIds.value.has(e.eventId)) return
    seenEventIds.value.add(e.eventId)
    if (e.sequence > lastSequence.value) lastSequence.value = e.sequence
    switch (e.type) {
      case 'TURN_STARTED':
        // 轮次边界：上一轮的流式视图落盘为历史消息，避免新轮 delta 拼接旧文本；已终态的审批卡片在开启下一轮对话时自动收起
        dismissTerminalTaskActions()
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
      case 'INTERACTION_REQUIRED': {
        const p = e.payload ?? {}
        const native = p.question && typeof p.question === 'object' && !Array.isArray(p.question)
          ? p.question as Record<string, unknown> : null
        const text = native?.text ?? p.question
        const questionId = native?.questionId ?? p.questionId
        const rawOptions = native?.options ?? p.options
        if (typeof p.interactionId === 'string' && typeof text === 'string' && typeof questionId === 'string') {
          pendingQuestion.value = {
            interactionId: p.interactionId,
            questionId,
            ...(typeof p.header === 'string' ? { header: p.header } : {}),
            text,
            options: Array.isArray(rawOptions) ? rawOptions.filter(
              (option): option is { label: string; description?: string } => !!option
                && typeof option.label === 'string'
                && (option.description === undefined || typeof option.description === 'string'),
            ) : [],
            selectionMode: native?.selectionMode === 'multiple' || p.multiSelect === true ? 'multiple' : 'single',
          }
        }
        break
      }
      case 'PROGRESS': {
        const stage = e.payload?.stage
        if (stage === 'task-action') {
          const action = readTaskAction(e.payload?.action)
          if (action) taskActions.value[action.actionId] = action
        } else if (stage === 'business-mutation') {
          const toolName = typeof e.payload?.toolName === 'string' ? e.payload.toolName : ''
          const data = e.payload?.data
          if (!options?.replay && typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent('studypilot:business-data-changed', {
              detail: { toolName, data },
            }))
          }
        }
        if (stage === 'interaction') {
          pendingQuestion.value = null
        } else if (stage === 'page-context' || stage === 'compaction') {
          const details = e.payload?.details as Record<string, unknown> | undefined
          const summary = e.payload?.summary ?? details?.summary ?? e.payload?.description
          if (typeof summary === 'string') {
            if (stage === 'page-context') lastBoundPageContext.value = summary
            else compactionNotice.value = summary
          }
        }
        break
      }
      case 'TURN_FINISHED': {
        working.value = false
        stopRequested.value = false
        pendingQuestion.value = null
        const reason = (e.payload?.endReason as string) ?? 'FAILED'
        endReason.value = reason
        void refreshRuntimeSource(activeBaseUrl)
        const hasText = activeTurn.value !== null && activeTurn.value.textContent.length > 0
        if (hasText) {
          messages.value.push({ role: 'assistant', content: activeTurn.value!.textContent })
          activeTurn.value = null
        } else if (reason === 'FAILED') {
          // 官方轮次失败且无任何助手回复：固定公共可读提示，不展示 payload.message（可能含底层堆栈/路径），不回退 Mock
          lastError.value = '模型回复失败，未收到有效响应；请检查网络或重试'
        }
        break
      }
      case 'ERROR':
        invalidateTrialConnection()
        working.value = false
        endReason.value = 'FAILED'
        lastError.value = typeof e.payload?.message === 'string' ? e.payload.message : 'Agent 请求失败，请检查运行来源与服务状态'
        void refreshRuntimeSource(activeBaseUrl)
        break
    }
  }

  function markConnecting() { connState.value = 'connecting' }
  function markConnected() { connState.value = 'connected' }
  function markDisconnected() {
    connState.value = 'disconnected'
    invalidateTrialConnection()
  }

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
    pendingQuestion.value = null
    compactionNotice.value = null
    taskActions.value = {}
    taskActionBusy.value = {}
  }

  function replayHistoryWithUserMessages(
    snap: Record<string, unknown>,
    events: WireEvent[],
  ): void {
    newTurn()
    messages.value = []
    const rawUserMsgs = Array.isArray(snap.userMessages)
      ? snap.userMessages as Array<{ messageId?: string; content?: string; afterSequence?: number }> : []
    const seenIds = new Set<string>()
    const legacy: string[] = []
    const anchored: Array<{ content: string; after: number }> = []
    for (const item of rawUserMsgs) {
      if (!item || typeof item.content !== 'string') continue
      const key = item.messageId || `legacy:${legacy.length}:${item.content}`
      if (seenIds.has(key)) continue
      seenIds.add(key)
      if (Number.isSafeInteger(item.afterSequence) && item.afterSequence! >= 0) {
        anchored.push({ content: item.content, after: item.afterSequence! })
      } else legacy.push(item.content)
    }
    anchored.sort((a, b) => a.after - b.after)
    let userIdx = 0
    let anchorIdx = 0
    for (const event of events) {
      while (anchorIdx < anchored.length && anchored[anchorIdx]!.after < event.sequence) {
        messages.value.push({ role: 'user', content: anchored[anchorIdx++]!.content })
      }
      if (event.type === 'TURN_STARTED' && userIdx < legacy.length) {
        messages.value.push({ role: 'user', content: legacy[userIdx++]! })
      }
      applyEvent(event, { replay: true })
    }
    while (userIdx < legacy.length) messages.value.push({ role: 'user', content: legacy[userIdx++]! })
    while (anchorIdx < anchored.length) messages.value.push({ role: 'user', content: anchored[anchorIdx++]!.content })
  }

  // ---------------- 网络状态（R-Z2：真实 API / SSE） ----------------
  const sessionId = ref<string | null>(null)
  const lastError = ref<string | null>(null)
  const streamFatal = ref(false)
  const messages = ref<ChatMessage[]>([])
  let eventStream: EventStreamHandle | null = null
  let sendInFlight = false
  let sessionGen = 0

  async function refreshRuntimeSource(baseUrl = defaultBaseUrl()): Promise<void> {
    const sid = sessionId.value
    const cfg = configVersion.value
    const generation = sessionGen
    if (!sid) return
    try {
      const snap = await getSessionData(baseUrl, sid, 'snapshot')
      if (generation === sessionGen && sid === sessionId.value && cfg === configVersion.value) {
        runtimeSource.value = snap.sessionId === sid && snap.configVersion === cfg ? (snap.runtimeSource as RuntimeSource | undefined) ?? null : null
      }
    } catch {
      if (generation === sessionGen && sid === sessionId.value) {
        runtimeSource.value = null
        markDisconnected()
      }
    }
  }

  function ensureStream(baseUrl: string, forceReconnect = false): void {
    if (sessionId.value === null) return
    if (forceReconnect && eventStream !== null) {
      eventStream.close()
      eventStream = null
    }
    if (eventStream !== null) return
    const sid = sessionId.value
    streamFatal.value = false
    eventStream = openEventStream({
      baseUrl,
      sessionId: sid,
      initialFrom: lastSequence.value,
      getCursor: () => lastSequence.value,
      onEvent: (e: WireEvent) => applyEvent(e),
      onStateChange: (s) => {
        if (s === 'connected') { connState.value = 'connected'; streamFatal.value = false }
        else if (s === 'reconnecting') markDisconnected()
        else {
          eventStream?.close()
          eventStream = null
          markDisconnected()
          streamFatal.value = true
          lastError.value = '事件流连接失败（Agent 服务不可达）'
        }
      },
    })
  }

  const DEMO_SESSION_STORAGE_KEY = 'studypilot.m1.floatingSessionId'
  const restarting = ref(false)
  let restartPromise: Promise<void> | null = null

  function retain(baseUrl: string): void {
    retained = { mode: runtimeMode.value, baseUrl, owner: sessionOwner.value, sessionId: sessionId.value, configVersion: configVersion.value }
    sessionStorage.setItem(metadataKey(baseUrl), JSON.stringify(retained))
    if (runtimeMode.value === 'offline-mock' && sessionId.value) sessionStorage.setItem(DEMO_SESSION_STORAGE_KEY, sessionId.value)
  }

  function selectService(baseUrl: string): void {
    if (initialized && activeBaseUrl === baseUrl) return
    sessionGen++
    invalidateTrialConnection()
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    runtimeSource.value = null
    settingsSource.value = null
    configVersion.value = null
    newTurn()
    messages.value = []
    activeBaseUrl = baseUrl
    retained = readMetadata(baseUrl)
    initialized = true
    runtimeMode.value = retained?.mode ?? 'offline-mock'
    sessionOwner.value = retained?.owner ?? 'offline-demo'
    configVersion.value = retained?.configVersion ?? null
    restorePending.value = retained?.sessionId != null
    // 直连模式（服务已确认本机来源）无需内存令牌即视为已授权；其他官方模式仍需本机令牌
    awaitingAuthorization.value = runtimeMode.value === 'deepseek-official' && !hasTrialAuthorization(baseUrl)
    if (awaitingAuthorization.value) showSettings.value = true
  }

  function clearRetained(baseUrl: string): void {
    sessionStorage.removeItem(metadataKey(baseUrl))
    sessionStorage.removeItem(DEMO_SESSION_STORAGE_KEY)
    retained = null
    runtimeSource.value = null
    settingsSource.value = null
    configVersion.value = null
    restorePending.value = false
  }

  async function officialAccess(baseUrl: string): Promise<void> {
    const generation = sessionGen
    // 先只读探测服务模式与本机来源，直连模式无需内存令牌即可授权
    let status: KeyStatusResult | null = null
    try {
      status = await apiGetKeyStatus(baseUrl)
    } catch (error) {
      if (!hasTrialAuthorization(baseUrl)) {
        awaitingAuthorization.value = true
        showSettings.value = true
        throw Error('等待本机授权恢复官方会话；不会自动创建 Mock 或新会话')
      }
      throw error
    }
    if (generation !== sessionGen) throw Error('本机授权恢复已取消')
    // 直连模式（本机来源已校验）：响应式置位并切换官方模式，不要求 token
    if (status.accessMode === 'local-direct') {
      directMode.value = true
      if (runtimeMode.value === 'offline-mock') runtimeMode.value = 'deepseek-official'
    } else if (!hasTrialAuthorization(baseUrl)) {
      awaitingAuthorization.value = true
      showSettings.value = true
      throw Error('等待本机授权恢复官方会话；不会自动创建 Mock 或新会话')
    }
    if (!status.owner) throw Error('服务未返回授权 owner，不能恢复官方会话')
    if (retained?.sessionId && retained.mode === 'deepseek-official' && retained.owner && retained.owner !== status.owner) throw Error('授权 owner 与已保存会话不匹配；请使用原 owner 授权或明确退出')
    sessionOwner.value = status.owner
    keyConfigured.value = status.configured
    settingsSource.value = status.runtimeSource ?? null
    budgetInfo.value = status.budget ?? null
    if (!status.configured) throw Error('官方 Key 未配置；保留原会话等待本机录入')
    awaitingAuthorization.value = false
  }

  /** Only nonsecret metadata is restored before authorization; reads/resume never create a replacement. */
  async function initSession(baseUrl = defaultBaseUrl()): Promise<void> {
    if (initPromise) return initPromise
    initPromise = (async () => {
      try {
        selectService(baseUrl)
        const generation = sessionGen
        const stillCurrent = () => generation === sessionGen && activeBaseUrl === baseUrl
        // 真实冷启动：先只读探测服务模式；直连模式直接进官方，不回 Mock/不要求 token
        if (runtimeMode.value === 'offline-mock' && !retained?.mode) {
          try {
            const status = await apiGetKeyStatus(baseUrl)
            if (!stillCurrent()) return
            if (status.accessMode === 'local-direct') {
              directMode.value = true
              runtimeMode.value = 'deepseek-official'
              if (status.owner) sessionOwner.value = status.owner
            }
          } catch { /* 服务不可达或旧模式则保持离线；不自动发请求 */ }
        }
        if (runtimeMode.value === 'deepseek-official') await officialAccess(baseUrl)
        if (!stillCurrent()) return
        if (sessionId.value !== null) { ensureStream(baseUrl); return }
        connState.value = 'connecting'
        const saved = retained?.sessionId
        if (saved) {
          const snap = await getSessionData(baseUrl, saved, 'snapshot')
          if (!stillCurrent()) return
          if (snap.sessionId !== saved || snap.configVersion !== retained?.configVersion) throw Error('原会话标识或配置版本不匹配')
          if (!['READY', 'RUNNING', 'CANCELLING', 'LOST'].includes(String(snap.status))) throw Error(`原会话不可恢复（${String(snap.status)}）；请明确新建或退出`)
          if (snap.owner !== undefined && snap.owner !== sessionOwner.value) throw Error('原会话 owner 不匹配')
          if (snap.mode !== undefined && snap.mode !== runtimeMode.value) throw Error('原会话模式不匹配')
          if (snap.status === 'LOST') {
            const resumed = await apiResume(baseUrl, saved)
            if (resumed.sessionId !== saved || resumed.configVersion !== retained?.configVersion) throw Error('resume 返回了不同会话或配置')
          }
          const history = await getSessionData(baseUrl, saved, 'events/range?frm=1')
          if (!stillCurrent()) return
          replayHistoryWithUserMessages(snap, (history.events ?? []) as WireEvent[])
          working.value = snap.status === 'RUNNING' || snap.status === 'CANCELLING'
          sessionId.value = saved
          recoverTaskActions()
          runtimeSource.value = (snap.runtimeSource as RuntimeSource | undefined) ?? null
          restorePending.value = false
          lastError.value = null
          ensureStream(baseUrl)
          return
        }
        const out = await apiCreate(baseUrl, runtimeMode.value)
        if (!stillCurrent()) { await apiClose(baseUrl, out.sessionId); return }
        sessionId.value = out.sessionId
        configVersion.value = out.configVersion
        runtimeSource.value = out.runtimeSource ?? null
        retain(baseUrl)
        lastError.value = null
        ensureStream(baseUrl)
      } catch (error) {
        runtimeSource.value = null
        settingsSource.value = null
        markDisconnected()
        lastError.value = error instanceof Error ? error.message : String(error)
      }
    })().finally(() => { initPromise = null })
    return initPromise
  }

  /** 发送用户输入：乐观上屏，messageId 幂等键。 */
  async function sendUserMessage(text: string, baseUrl = defaultBaseUrl()): Promise<void> {
    const content = text.trim()
    const attachments = pendingAttachments.value.slice()
    // 同步 in-flight 守卫：keydown 与表单 submit 双触发时只发一次
    if ((content.length === 0 && attachments.length === 0) || working.value || sendInFlight || uploadingAttachment.value) return
    sendInFlight = true
    try {
      if (sessionId.value === null || restorePending.value || runtimeMode.value === 'deepseek-official') await initSession(baseUrl)
      if (sessionId.value === null || awaitingAuthorization.value || restorePending.value) return
      if (eventStream === null || streamFatal.value || connState.value !== 'connected') {
        ensureStream(baseUrl, true)
      }
      const messageId = `msg-${crypto.randomUUID()}`
      const displayContent = content.length > 0 ? content : '请查看我上传的附件。'
      dismissTerminalTaskActions()
      messages.value.push({
        role: 'user',
        content: displayContent,
        ...(attachments.length > 0 ? { attachments } : {}),
      })
      pendingAttachments.value = []
      attachmentError.value = ''
      working.value = true
      endReason.value = null
      const pageCtx = getEffectivePageContext()
      const ctxArg = Object.keys(pageCtx).length > 0 ? pageCtx : undefined
      try {
        const out = await apiPrompt(baseUrl, sessionId.value, messageId, content, ctxArg, attachments)
        lastError.value = null
        if (out.status === 'NO_OP') {
          messages.value.push({ role: 'assistant', content: '（该消息已处理过：worker 重启后同 messageId 重试被幂等拒绝）' })
          working.value = false
        }
      } catch (e: unknown) {
        markDisconnected()
        // 如果 worker 进程死亡或会话因 stop 停止，自动调用 resumeSession 恢复同一 session 后重发
        const errStr = String(e)
        if ((errStr.includes('resume') || errStr.includes('stopped')) && sessionId.value) {
          try {
            const resumed = await apiResume(baseUrl, sessionId.value)
            runtimeSource.value = resumed.runtimeSource ?? null
            lastError.value = null
            ensureStream(baseUrl)
            const out = await apiPrompt(baseUrl, sessionId.value, messageId, content, ctxArg, attachments)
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
        markDisconnected(); lastError.value = e instanceof Error ? e.message : String(e)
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
      markDisconnected(); lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** 新建会话：互斥防并发，彻底清理旧存储与流，等待旧会话关闭，显式调用 apiCreate 创建新 ID。 */
  async function restartSession(baseUrl = defaultBaseUrl()): Promise<void> {
    if (restartPromise !== null) {
      return restartPromise
    }
    restarting.value = true
    let myGen = ++sessionGen
    restartPromise = (async () => {
      try {
        selectService(baseUrl)
        myGen = sessionGen
        if (runtimeMode.value === 'deepseek-official') await officialAccess(baseUrl)
        const old = sessionId.value ?? retained?.sessionId ?? null
        if (old !== null) await apiClose(baseUrl, old)
        if (myGen !== sessionGen) return
        clearRetained(baseUrl)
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

        // Close was acknowledged before discarding the retained session.
        const closeError: string | null = null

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
          configVersion.value = out.configVersion
          runtimeSource.value = out.runtimeSource ?? null
          retain(baseUrl)
          if (closeError) {
            lastError.value = `Close error: ${closeError}`
          } else {
            lastError.value = null
          }
          ensureStream(baseUrl)
        } catch (e) {
          markDisconnected()
          lastError.value = e instanceof Error ? e.message : String(e)
        }
      } catch (error) {
        markDisconnected()
        lastError.value = error instanceof Error ? error.message : String(error)
      } finally {
        restarting.value = false
        restartPromise = null
      }
    })()
    return restartPromise
  }

  /** 演示退出或登出：彻底清理本模式会话、SSE、ID 与游标。支持保留本机 Provider Key。 */
  async function closeAndReset(baseUrl = defaultBaseUrl(), { preserveProviderKey = false } = {}): Promise<void> {
    try { selectService(baseUrl) }
    catch { initialized = true; activeBaseUrl = baseUrl }
    sessionGen++
    invalidateTrialConnection()
    const old = sessionId.value ?? retained?.sessionId ?? null
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    clearRetained(baseUrl)
    try {
      if (typeof sessionStorage !== 'undefined') {
        sessionStorage.removeItem(PANEL_OPEN_STORAGE_KEY)
      }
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
    if (!preserveProviderKey && hasTrialAuthorization(baseUrl)) {
      try { await logoutLocalTrial(baseUrl) }
      catch (e) { markDisconnected(); lastError.value = e instanceof Error ? e.message : String(e) }
      keyConfigured.value = false
      budgetInfo.value = null
    }
    runtimeMode.value = 'offline-mock'
    awaitingAuthorization.value = false
    sessionOwner.value = 'offline-demo'
  }

  /** 获取 API Key 配置与预算状态。 */
  async function refreshKeyStatus(baseUrl = defaultBaseUrl()): Promise<void> {
    const generation = ++verificationGeneration
    trialConnectionVerifiedAt.value = null
    trialConnectionBaseUrl.value = null
    try {
      const res = await apiGetKeyStatus(baseUrl)
      if (generation !== verificationGeneration) return
      keyConfigured.value = res.configured
      settingsSource.value = res.runtimeSource ?? null
      budgetInfo.value = res.budget ?? null
      // 直连模式（本机来源已校验）：响应式置位并同步服务端 owner，默认真实官方模式
      directMode.value = res.accessMode === 'local-direct'
      if (directMode.value) {
        if (runtimeMode.value === 'offline-mock') {
          runtimeMode.value = 'deepseek-official'
        }
        if (res.owner && !retained?.sessionId) {
          sessionOwner.value = res.owner
        }
        awaitingAuthorization.value = false
      }
      if (hasTrialAuthorization(baseUrl)) {
        trialConnectionBaseUrl.value = baseUrl
        trialConnectionVerifiedAt.value = Date.now()
      }
    } catch (e) {
      if (generation === verificationGeneration) {
        markDisconnected()
        keyConfigured.value = false
        runtimeSource.value = null
        settingsSource.value = null
        budgetInfo.value = null
        lastError.value = e instanceof Error ? e.message : String(e)
      }
      throw e
    }
  }

  /** 切换运行模式；若有活跃会话则重新创建，避免静默切换 provider。 */
  async function setRuntimeMode(mode: 'offline-mock' | 'deepseek-official', baseUrl = defaultBaseUrl()): Promise<void> {
    invalidateTrialConnection()
    selectService(baseUrl)
    sessionGen++
    if (runtimeMode.value === mode) return
    let selectedSource: RuntimeSource | null = null
    if (mode === 'deepseek-official') {
      const status = await apiGetKeyStatus(baseUrl)
      selectedSource = status.runtimeSource ?? null
      if (!hasTrialAuthorization(baseUrl) || !status.owner) throw Error('官方模式需要本机授权和服务端 owner')
      keyConfigured.value = status.configured
      budgetInfo.value = status.budget ?? null
      sessionOwner.value = status.owner
    }
    const previousMode = runtimeMode.value
    const previousSession = sessionId.value ?? retained?.sessionId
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
    clearRetained(baseUrl)
    runtimeMode.value = mode
    settingsSource.value = selectedSource
    if (mode === 'offline-mock') sessionOwner.value = 'offline-demo'
    awaitingAuthorization.value = false
    retain(baseUrl)
    if (previousMode !== mode && (mode === 'offline-mock' || keyConfigured.value)) await initSession(baseUrl)
  }

  /** 提交本地开发临时 API Key（提交后内存保存，清空前端临时值）。 */
  async function submitApiKey(key: string, baseUrl = defaultBaseUrl()): Promise<void> {
    try {
      await apiSubmitKey(baseUrl, key)
      await refreshKeyStatus(baseUrl)
      if (runtimeMode.value === 'deepseek-official' && sessionId.value === null) {
        await initSession(baseUrl)
      }
    } catch (error) {
      markDisconnected()
      throw error
    }
  }

  /** 撤销本地开发临时 API Key；若处于官方模式立即关闭活跃会话。 */
  async function revokeApiKey(baseUrl = defaultBaseUrl()): Promise<void> {
    invalidateTrialConnection()
    await apiClearKey(baseUrl)
    keyConfigured.value = false
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    clearRetained(baseUrl)
    if (runtimeMode.value === 'deepseek-official') retain(baseUrl)
    newTurn()
    messages.value = []
    await refreshKeyStatus(baseUrl)
  }

  function toggleSettings(): void {
    showSettings.value = !showSettings.value
  }

  /** M3：响应结构化提问卡片并恢复挂起轮次。 */
  async function respondToQuestion(answer: string | string[], baseUrl = defaultBaseUrl()): Promise<void> {
    const q = pendingQuestion.value
    if (!q || !sessionId.value) return
    if (questionSubmitting.value) return
    questionSubmitting.value = true
    try {
      await apiRespond(baseUrl, sessionId.value, {
        interactionId: q.interactionId,
        kind: 'question',
        questionId: q.questionId,
        answer,
      })
      if (pendingQuestion.value?.interactionId === q.interactionId) pendingQuestion.value = null
      messages.value.push({ role: 'user', content: Array.isArray(answer) ? answer.join(', ') : answer })
      lastError.value = null
    } catch (e) {
      // Keep a still-pending question retryable; never claim a failed delivery was answered.
      lastError.value = e instanceof Error ? e.message : String(e)
    } finally {
      questionSubmitting.value = false
    }
  }

  /** M3：轮次中插话（steer），不中断当前会话。 */
  async function steerUserMessage(text: string, baseUrl = defaultBaseUrl()): Promise<void> {
    const content = text.trim()
    if (!content || !sessionId.value || !working.value) return
    dismissTerminalTaskActions()
    messages.value.push({ role: 'user', content })
    const pageCtx = getEffectivePageContext()
    const ctxArg = Object.keys(pageCtx).length > 0 ? pageCtx : undefined
    try {
      await apiSteer(baseUrl, sessionId.value, content, ctxArg)
      lastError.value = null
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** M3：加载当前 owner 的会话历史列表。 */
  async function loadHistory(baseUrl = defaultBaseUrl()): Promise<void> {
    try {
      sessionHistory.value = await apiListSessions(baseUrl)
    } catch {
      // ignore transient error
    }
  }

  /** M3：切换会话历史抽屉。 */
  async function toggleHistory(baseUrl = defaultBaseUrl()): Promise<void> {
    showHistory.value = !showHistory.value
    if (showHistory.value) {
      await loadHistory(baseUrl)
    }
  }

  /** M3：切换到历史会话并按序恢复对话（不重复渲染气泡）。 */
  async function switchSession(targetSessionId: string, baseUrl = defaultBaseUrl()): Promise<void> {
    if (!targetSessionId) return
    if (targetSessionId === sessionId.value && !restorePending.value) {
      showHistory.value = false
      return
    }
    const myGen = ++sessionGen
    eventStream?.close()
    eventStream = null
    connState.value = 'connecting'
    try {
      const snap = await getSessionData(baseUrl, targetSessionId, 'snapshot')
      if (myGen !== sessionGen) return
      if (snap.status === 'LOST') {
        await apiResume(baseUrl, targetSessionId)
      }
      const history = await getSessionData(baseUrl, targetSessionId, 'events/range?frm=1')
      if (myGen !== sessionGen) return
      replayHistoryWithUserMessages(snap, (history.events ?? []) as WireEvent[])
      working.value = snap.status === 'RUNNING' || snap.status === 'CANCELLING'
      sessionId.value = targetSessionId
      recoverTaskActions()
      configVersion.value = typeof snap.configVersion === 'string' ? snap.configVersion : configVersion.value
      runtimeSource.value = (snap.runtimeSource as RuntimeSource | undefined) ?? null
      restorePending.value = false
      lastError.value = null
      showHistory.value = false
      pendingAttachments.value = []
      attachmentError.value = ''
      retain(baseUrl)
      ensureStream(baseUrl)
    } catch (e) {
      markDisconnected()
      lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** M3：新建会话但保留旧会话在历史列表中可切换。 */
  async function startNewSession(baseUrl = defaultBaseUrl()): Promise<void> {
    selectService(baseUrl)
    const myGen = ++sessionGen
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    newTurn()
    messages.value = []
    pendingAttachments.value = []
    attachmentError.value = ''
    streamFatal.value = false
    showHistory.value = false
    connState.value = 'connecting'
    try {
      if (runtimeMode.value === 'offline-mock' && !retained?.mode) {
        try {
          const status = await apiGetKeyStatus(baseUrl)
          if (myGen !== sessionGen) return
          if (status.accessMode === 'local-direct') {
            directMode.value = true
            runtimeMode.value = 'deepseek-official'
            if (status.owner) sessionOwner.value = status.owner
          }
        } catch { /* 服务不可达或旧模式则保持离线；不自动发请求 */ }
      }
      if (runtimeMode.value === 'deepseek-official') {
        await officialAccess(baseUrl)
        if (myGen !== sessionGen) return
      }
      clearRetained(baseUrl)
      const pageCtx = getEffectivePageContext()
      const ctxArg = Object.keys(pageCtx).length > 0 ? pageCtx : undefined
      const out = await apiCreate(baseUrl, runtimeMode.value, undefined, ctxArg)
      if (myGen !== sessionGen) return
      sessionId.value = out.sessionId
      configVersion.value = out.configVersion
      runtimeSource.value = out.runtimeSource ?? null
      retain(baseUrl)
      lastError.value = null
      ensureStream(baseUrl)
      await loadHistory(baseUrl)
    } catch (e) {
      markDisconnected()
      lastError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** 切换模型提供商后清空当前与持久化的旧会话绑定，下次发送自动以新配置开启新会话。 */
  function resetSessionForProviderChange(baseUrl = defaultBaseUrl()): void {
    sessionGen++
    eventStream?.close()
    eventStream = null
    sessionId.value = null
    clearRetained(baseUrl)
    newTurn()
    messages.value = []
    pendingAttachments.value = []
    attachmentError.value = ''
    streamFatal.value = false
    lastError.value = null
    connState.value = 'disconnected'
    runtimeMode.value = 'deepseek-official'
  }

  /** 组件卸载时释放事件流。 */
  function dispose(): void {
    eventStream?.close()
    eventStream = null
  }

  return {
    baseUrlForSettings,
    offlineDemo,
    runtimeSource,
    sourceLabel,
    sourceDescription,
    refreshRuntimeSource,
    awaitingAuthorization,
    restorePending,
    configVersion,
    sessionOwner,
    runtimeMode,
    keyConfigured,
    budgetInfo,
    showSettings,
    toggleSettings,
    trialConnectionVerifiedAt,
    trialConnectionBaseUrl,
    directMode,
    invalidateTrialConnection,
    refreshKeyStatus,
    setRuntimeMode,
    submitApiKey,
    revokeApiKey,
    demoLabel,
    open,
    openPanel,
    closePanel,
    hasRetainedSession,
    shouldAutoRestorePanel,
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
    pendingQuestion,
    taskActions,
    taskActionBusy,
    updateTaskAction,
    sessionHistory,
    showHistory,
    lastBoundPageContext,
    compactionNotice,
    currentPageContext,
    setPageContext,
    pendingAttachments,
    uploadingAttachment,
    attachmentError,
    uploadFiles,
    removePendingAttachment,
    respondToQuestion,
    questionSubmitting,
    steerUserMessage,
    loadHistory,
    toggleHistory,
    switchSession,
    startNewSession,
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
    resetSessionForProviderChange,
    dispose,
  }
})
