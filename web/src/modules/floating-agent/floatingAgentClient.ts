import type { PageContextPayload } from './pageContext'
// M1-Z1 R-Z2：悬浮面板 → Python 管理面网络层。
// 真实 fetch（会话/prompt/Stop/关闭）+ EventSource（事件订阅、断线按游标续传重连）。
// 离线 M1：identity 为合成断言（服务端不校验 Java 签名），页面显著标注离线演示。
export interface AgentApiConfig {
  baseUrl?: string
}

export interface IdentityAssertion {
  subjectRef: string
  issuer: 'studypilot-java'
  audience: 'studypilot-agent-service'
  scopes: string[]
  issuedAt: string
  expiresAt: string
}

export interface RuntimeSource {
  transport: 'offline-mock' | 'fake-wire' | 'official' | 'unavailable'
  status: 'mock' | 'engineering-test' | 'awaiting-key' | 'configured' | 'request-confirmed' | 'request-failed'
  provider: string | null
  model: string | null
  protocol: string | null
  endpoint: string | null
  sessionId: string | null
  configVersion: string | null
  attempts?: number
  lastHttpStatus?: number
  businessSource?: BusinessSource
}

export interface CreateSessionResult {
  sessionId: string
  configVersion: string
  runtimeSource?: RuntimeSource
}

export interface PromptResult {
  status: 'ACCEPTED' | 'NO_OP'
  turnId?: string
}

export interface WireEvent {
  eventId: string
  sequence: number
  type: string
  turnId?: string
  callId?: string
  payload?: Record<string, unknown>
}

export type StreamState = 'connected' | 'reconnecting' | 'fatal'

export interface EventStreamOptions {
  baseUrl: string
  sessionId: string
  initialFrom: number
  getCursor: () => number
  onEvent: (e: WireEvent) => void
  onStateChange?: (s: StreamState) => void
  maxRetries?: number
  /** 重连退避基数（毫秒）；默认 500，指数递增、上限 5s。测试可调小。 */
  backoffBaseMs?: number
  eventSourceFactory?: (url: string) => EventSource
}

export interface EventStreamHandle {
  close(): void
}

/** 默认 Agent 服务地址；可用 VITE_AGENT_API_BASE 覆盖（支持 `/agent/v1` 同源相对路径）。 */
export function defaultBaseUrl(): string {
  const raw = (import.meta.env.VITE_AGENT_API_BASE as string | undefined) ?? 'http://localhost:8100/agent/v1'
  if (raw.startsWith('/') && typeof window !== 'undefined') {
    return `${window.location.origin}${raw}`
  }
  return raw
}

/** M1 离线演示合成身份断言（不携带任何真实用户数据）。 */
function offlineIdentity(): IdentityAssertion {
  const now = new Date()
  const fmt = (d: Date): string => d.toISOString().replace(/\.\d{3}Z$/, 'Z')
  return {
    subjectRef: 'subject-offline-demo',
    issuer: 'studypilot-java',
    audience: 'studypilot-agent-service',
    scopes: ['agent.session'],
    issuedAt: fmt(now),
    expiresAt: fmt(new Date(now.getTime() + 3600_000)),
  }
}

async function parseEnvelope(resp: Response): Promise<Record<string, unknown>> {
  const text = await resp.text()
  let body: Record<string, unknown> = {}
  try {
    body = text.length > 0 ? (JSON.parse(text) as Record<string, unknown>) : {}
  } catch {
    body = {}
  }
  if (!resp.ok) {
    const err = (body.error ?? {}) as { code?: string; message?: string }
    throw new Error(`${err.code ?? resp.status}: ${err.message ?? body.detail ?? resp.statusText}`)
  }
  return body
}

// Local control authorization lives only in this client's memory, never in Pinia or storage.
const trialTokens = new Map<string, string>()
const trialTokenExpiry = new Map<string, number>()
// local-direct mode (verified loopback Origin/Host) requires no Bearer control token.
const directMode = new Map<string, boolean>()

export function forgetTrialAuthorization(baseUrl: string): void {
  trialTokens.delete(baseUrl)
  trialTokenExpiry.delete(baseUrl)
}

export function setDirectMode(baseUrl: string, enabled: boolean): void {
  if (enabled) directMode.set(baseUrl, true)
  else directMode.delete(baseUrl)
}

export function isDirectMode(baseUrl: string): boolean {
  return directMode.get(baseUrl) === true
}

export function hasTrialAuthorization(baseUrl: string): boolean {
  const expiresAt = trialTokenExpiry.get(baseUrl)
  if (expiresAt !== undefined && Date.now() >= expiresAt) {
    forgetTrialAuthorization(baseUrl)
    return false
  }
  // 直连模式不需要内存控制令牌即可授权
  if (isDirectMode(baseUrl)) return true
  return trialTokens.has(baseUrl)
}

export function installPairedAuthorization(baseUrl: string, token: string, expiresAt?: number): void {
  const url = new URL(baseUrl)
  if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error('本地试用授权仅支持回环地址')
  }
  trialTokens.set(baseUrl, token)
  if (expiresAt !== undefined) trialTokenExpiry.set(baseUrl, expiresAt)
  else trialTokenExpiry.delete(baseUrl)
}

export function revokePairedAuthorization(baseUrl: string): void {
  forgetTrialAuthorization(baseUrl)
}

export function authHeaders(baseUrl: string): Record<string, string> {
  if (isDirectMode(baseUrl)) return {}
  if (!hasTrialAuthorization(baseUrl)) return {}
  const token = trialTokens.get(baseUrl)
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function authorizeLocalTrial(baseUrl: string, token: string): Promise<void> {
  const url = new URL(baseUrl)
  if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
    throw new Error('本地试用授权仅支持回环地址')
  }
  trialTokens.set(baseUrl, token)
  try {
    await getKeyStatus(baseUrl)
  } catch (error) {
    forgetTrialAuthorization(baseUrl)
    throw error
  }
}

// M2-Z2: 真实业务 Bearer 凭据仅通过专用请求头向已校验可信回环本机 Agent 服务传递
let businessTokenSupplier: (() => string | null) | null = null

export function setBusinessTokenSupplier(supplier: (() => string | null) | null): void {
  businessTokenSupplier = supplier
}

function isTrustedAgentTarget(urlStr: string): boolean {
  try {
    const base = typeof window !== 'undefined' ? window.location.origin : undefined
    const parsed = new URL(urlStr, base)
    if (!['http:', 'https:'].includes(parsed.protocol)) return false
    if (['localhost', '127.0.0.1', '[::1]'].includes(parsed.hostname)) return true
    return typeof window !== 'undefined' && parsed.origin === window.location.origin
  } catch {
    return false
  }
}

function businessHeaders(targetUrl?: string): Record<string, string> {
  if (targetUrl && !isTrustedAgentTarget(targetUrl)) return {}
  const token = businessTokenSupplier?.()
  return token ? { 'X-StudyPilot-Business-Token': token } : {}
}

export type BusinessSource = 'java-real' | 'synthetic-fixture'

/**
 * Resolve one token snapshot and the explicit business source derived from it.
 *
 * The same snapshot drives both the request header and the body field, so an
 * account switch while the request is in flight cannot make them disagree, and
 * a missing credential can never open a real-business session. Model `mode`
 * (offline-mock/deepseek-official) is deliberately independent of this source.
 */
export function resolveBusinessSource(targetUrl?: string): { token: string | null; businessSource: BusinessSource } {
  const token = targetUrl && !isTrustedAgentTarget(targetUrl) ? null : (businessTokenSupplier?.() ?? null)
  return { token, businessSource: token ? 'java-real' : 'synthetic-fixture' }
}

function businessHeadersFrom(token: string | null): Record<string, string> {
  return token ? { 'X-StudyPilot-Business-Token': token } : {}
}

function requestBase(url: string): string {
  return url.split('/sessions')[0]!.split('/settings')[0]!
}

export async function getSessionData(baseUrl: string, sessionId: string, resource: string): Promise<Record<string, unknown>> {
  return parseEnvelope(await fetch(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/${resource}`, {
    headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) }, redirect: 'error', credentials: 'omit',
  }))
}

export async function decideTaskAction(
  baseUrl: string, sessionId: string, actionId: string, decision: 'confirm' | 'reject',
): Promise<Record<string, unknown>> {
  const path = `/sessions/${encodeURIComponent(sessionId)}/task-actions/${encodeURIComponent(actionId)}/${decision}`
  return parseEnvelope(await postJson(baseUrl + path, {}))
}

export async function logoutLocalTrial(baseUrl: string): Promise<void> {
  try {
    await parseEnvelope(await postJson(`${baseUrl}/settings/logout`, {}))
  } finally {
    forgetTrialAuthorization(baseUrl)
  }
}

function postJson(url: string, body: unknown): Promise<Response> {
  return fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders(requestBase(url)), ...businessHeaders(url) },
    redirect: 'error',
    credentials: 'omit',
    body: JSON.stringify(body),
  })
}

export interface KeyStatusResult {
  configured: boolean
  owner?: string
  provider: string
  model: string
  runtimeSource?: RuntimeSource
  accessMode?: string
  budget?: {
    totalBudgetCny: number
    spentCny: number
    remainingCny: number
    dispatches: number
  }
}

/** 获取本地开发临时 API Key 状态与预算信息（不含明文 Key）。 */
export async function getKeyStatus(baseUrl: string): Promise<KeyStatusResult> {
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    const body = await Promise.race([
      (async () => {
        const resp = await fetch(`${baseUrl}/settings/key`, {
          headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) },
          signal: controller.signal,
          redirect: 'error',
          credentials: 'omit',
        })
        return parseEnvelope(resp)
      })(),
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => {
          reject(new Error('连接状态核验超时，请重新核验'))
          controller.abort()
        }, 5_000)
      }),
    ])
    if (typeof body.configured !== 'boolean') throw new Error('服务返回的连接状态无效，请重新核验')
    const mode = (body.accessMode as string | undefined) ?? undefined
    if (mode === 'local-direct') setDirectMode(baseUrl, true)
    else setDirectMode(baseUrl, false)
    return body as unknown as KeyStatusResult
  } finally {
    clearTimeout(timer)
  }
}

/** 提交本地开发临时 API Key（纯内存暂存，服务重启或撤销后清空）。 */
export async function submitKey(baseUrl: string, key: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/settings/key`, { key })
  await parseEnvelope(resp)
}

/** 撤销本地开发临时 API Key 并清空。 */
export async function clearKey(baseUrl: string): Promise<void> {
  const resp = await fetch(`${baseUrl}/settings/key`, {
    method: 'DELETE',
    headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) },
    redirect: 'error',
    credentials: 'omit',
  })
  await parseEnvelope(resp)
}

export type ReasoningEffort = 'off' | 'low' | 'high' | 'max'

export interface ModelConfigItem {
  id: string
  reasoningEffort: ReasoningEffort
  contextWindow: number
  maxTokens: number
}

export interface ModelProviderProfile {
  id: string
  name: string
  baseUrl: string
  activeModel: string
  models: ModelConfigItem[]
  keyConfigured: boolean
  keyMask: string | null
}

export interface ProviderListResponse {
  activeProviderId: string
  providers: ModelProviderProfile[]
  accessMode?: string
}

export async function listModelProviders(baseUrl: string): Promise<ProviderListResponse> {
  const resp = await fetch(`${baseUrl}/settings/providers`, {
    headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) },
    redirect: 'error',
    credentials: 'omit',
  })
  const body = await parseEnvelope(resp)
  if (body.accessMode === 'local-direct') setDirectMode(baseUrl, true)
  return body as unknown as ProviderListResponse
}

export async function saveModelProvider(
  baseUrl: string,
  payload: {
    id?: string
    name: string
    baseUrl: string
    activeModel: string
    models: ModelConfigItem[]
    apiKey?: string
    clearKey?: boolean
    activate?: boolean
  },
): Promise<{ activeProviderId: string; provider: ModelProviderProfile; providers: ModelProviderProfile[] }> {
  const resp = await postJson(`${baseUrl}/settings/providers`, payload)
  return (await parseEnvelope(resp)) as unknown as {
    activeProviderId: string
    provider: ModelProviderProfile
    providers: ModelProviderProfile[]
  }
}

export async function activateModelProvider(baseUrl: string, providerId: string): Promise<ProviderListResponse> {
  const resp = await postJson(`${baseUrl}/settings/providers/${encodeURIComponent(providerId)}/activate`, {})
  return (await parseEnvelope(resp)) as unknown as ProviderListResponse
}

export async function deleteModelProvider(baseUrl: string, providerId: string): Promise<ProviderListResponse> {
  const resp = await fetch(`${baseUrl}/settings/providers/${encodeURIComponent(providerId)}`, {
    method: 'DELETE',
    headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) },
    redirect: 'error',
    credentials: 'omit',
  })
  return (await parseEnvelope(resp)) as unknown as ProviderListResponse
}

export async function fetchRemoteModelsDirect(
  baseUrl: string,
  payload: { baseUrl?: string; apiKey?: string; providerId?: string },
): Promise<{ fetchedCount: number; models: string[]; resolvedEndpoint: string; suggestedBaseUrl: string }> {
  const resp = await postJson(`${baseUrl}/settings/providers/fetch-models`, payload)
  return (await parseEnvelope(resp)) as unknown as {
    fetchedCount: number
    models: string[]
    resolvedEndpoint: string
    suggestedBaseUrl: string
  }
}

export interface SessionSummary {
  sessionId: string
  title: string
  status: string
  mode: string
  businessSource?: BusinessSource
  configVersion: string
  createdAt?: number
  updatedAt?: number
  lastSequence: number
  pendingInteraction?: Record<string, unknown> | null
  clientContext?: PageContextPayload | null
}

export interface RespondPayload {
  interactionId: string
  kind: 'question'
  questionId: string
  answer: string | string[]
}

/** 获取当前 owner 的会话历史列表（M3）。 */
export async function listSessions(baseUrl: string): Promise<SessionSummary[]> {
  const body = await parseEnvelope(await fetch(`${baseUrl}/sessions`, {
    headers: { ...authHeaders(baseUrl), ...businessHeaders(baseUrl) },
    redirect: 'error',
    credentials: 'omit',
  }))
  return ((body.sessions ?? []) as SessionSummary[])
}

/** 创建离线演示会话（真实 worker 由服务端启动并被控制插件确认）。 */
export async function createSession(
  baseUrl: string,
  mode: 'offline-mock' | 'deepseek-official' = 'offline-mock',
  configVersion = mode === 'deepseek-official' ? 'cfg-m1-official-01' : 'cfg-m1-z1-offline01',
  clientContext?: PageContextPayload,
): Promise<CreateSessionResult> {
  // One token snapshot for both the header and the declared data source.
  const { token, businessSource } = resolveBusinessSource(baseUrl)
  const resp = await fetch(`${baseUrl}/sessions`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(requestBase(baseUrl)),
      ...businessHeadersFrom(token),
    },
    redirect: 'error',
    credentials: 'omit',
    body: JSON.stringify({
      protocolVersion: '1.0-draft',
      ...(mode === 'offline-mock' ? { requester: { owner: 'offline-demo' }, identity: offlineIdentity() } : {}),
      configVersion,
      mode,
      businessSource,
      ...(clientContext && Object.keys(clientContext).length > 0 ? { clientContext } : {}),
    }),
  })
  const body = await parseEnvelope(resp)
  const session = (body.session ?? {}) as { sessionId?: string; configVersion?: string; runtimeSource?: RuntimeSource }
  if (!session.sessionId) throw new Error('createSession: missing sessionId in response')
  return { sessionId: session.sessionId, configVersion: session.configVersion ?? configVersion, runtimeSource: session.runtimeSource }
}

/** 恢复会话（原 session ID resume，不重发旧 prompt，无工具重放）。 */
export async function resumeSession(baseUrl: string, sessionId: string): Promise<CreateSessionResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/resume`, {
    protocolVersion: '1.0-draft',
    ...(hasTrialAuthorization(baseUrl) ? {} : { requester: { owner: 'offline-demo' }, identity: offlineIdentity() }),
  })
  const body = await parseEnvelope(resp)
  const session = (body.session ?? {}) as { sessionId?: string; configVersion?: string; runtimeSource?: RuntimeSource }
  if (!session.sessionId) throw new Error('resumeSession: missing sessionId in response')
  return { sessionId: session.sessionId, configVersion: session.configVersion ?? '', runtimeSource: session.runtimeSource }
}

export const MAX_ATTACHMENT_BYTES = 100 * 1024 * 1024

export interface AgentAttachment {
  attachmentId: string
  filename: string
  contentType: string
  sizeBytes: number
  isImage: boolean
  previewUrl: string
}

export function resolveAttachmentUrl(baseUrl: string, previewUrl: string): string {
  try {
    return new URL(previewUrl, baseUrl).toString()
  } catch {
    return previewUrl
  }
}

/** 上传单个附件（最大 100MB，流式二进制上传，无需 multipart）。 */
export async function uploadAttachment(
  baseUrl: string,
  sessionId: string,
  file: File,
): Promise<AgentAttachment> {
  if (file.size > MAX_ATTACHMENT_BYTES) {
    throw new Error('单个文件不能超过 100MB')
  }
  const url = `${baseUrl}/sessions/${encodeURIComponent(sessionId)}/attachments?filename=${encodeURIComponent(file.name)}`
  const resp = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': file.type || 'application/octet-stream',
      ...authHeaders(requestBase(baseUrl)),
      ...businessHeaders(url),
    },
    redirect: 'error',
    credentials: 'omit',
    body: file,
  })
  const body = await parseEnvelope(resp)
  const attachment = body.attachment as AgentAttachment | undefined
  if (!attachment?.attachmentId) {
    throw new Error('附件上传失败，请稍后重试')
  }
  return attachment
}

/** 发送一轮用户输入；messageId 为幂等键（worker 重启后重试返回 NO_OP）。 */
export async function sendPrompt(
  baseUrl: string,
  sessionId: string,
  messageId: string,
  content: string,
  clientContext?: PageContextPayload,
  attachments?: AgentAttachment[],
): Promise<PromptResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/prompt`, {
    protocolVersion: '1.0-draft',
    prompt: {
      messageId,
      content,
      ...(attachments && attachments.length > 0 ? { attachments } : {}),
    },
    ...(clientContext && Object.keys(clientContext).length > 0 ? { clientContext } : {}),
    ...(hasTrialAuthorization(baseUrl) ? {} : { identity: offlineIdentity() }),
  })
  const body = await parseEnvelope(resp)
  const turn = body.turn as { turnId?: string } | undefined
  return { status: (body.status as PromptResult['status']) ?? 'ACCEPTED', turnId: turn?.turnId }
}

/** 轮次中插话（M3 steer）：不杀死会话，将补充指令合并进活跃轮次。 */
export async function sendSteer(
  baseUrl: string,
  sessionId: string,
  content: string,
  clientContext?: PageContextPayload,
): Promise<PromptResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/steer`, {
    protocolVersion: '1.0-draft',
    steer: { content },
    ...(clientContext && Object.keys(clientContext).length > 0 ? { clientContext } : {}),
    ...(hasTrialAuthorization(baseUrl) ? {} : { identity: offlineIdentity() }),
  })
  const body = await parseEnvelope(resp)
  const turn = body.turn as { turnId?: string } | undefined
  return { status: (body.status as PromptResult['status']) ?? 'ACCEPTED', turnId: turn?.turnId }
}

/** 响应结构化提问卡片（M3 respond）：恢复被挂起的轮次。 */
export async function sendRespond(
  baseUrl: string,
  sessionId: string,
  respondTo: RespondPayload,
): Promise<PromptResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/respond`, {
    protocolVersion: '1.0-draft',
    respondTo,
    ...(hasTrialAuthorization(baseUrl) ? {} : { identity: offlineIdentity() }),
  })
  const body = await parseEnvelope(resp)
  const turn = body.turn as { turnId?: string } | undefined
  return { status: (body.status as PromptResult['status']) ?? 'ACCEPTED', turnId: turn?.turnId }
}

/** 请求停止当前轮次（真实 cancel：在飞结果如实投影为 CANCELLED）。 */
export async function stopTurn(baseUrl: string, sessionId: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/stop`, {
    reason: 'user',
    ...(hasTrialAuthorization(baseUrl) ? {} : { identity: offlineIdentity() }),
  })
  await parseEnvelope(resp)
}

/** 关闭会话（幂等）。 */
export async function closeSession(baseUrl: string, sessionId: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/close`, {
    ...(hasTrialAuthorization(baseUrl) ? {} : { identity: offlineIdentity() }),
  })
  await parseEnvelope(resp)
}

/**
 * 订阅会话事件流。断线后自动按 `getCursor()+1` 续传重连（有界退避），
 * 超过 maxRetries 上报 fatal，由界面显示真实故障状态。
 */
/** Authenticated SSE uses fetch so authorization never appears in URLs or events. */
function openAuthorizedEventStream(opts: EventStreamOptions): EventStreamHandle {
  let closed = false
  let controller: AbortController | null = null
  let timer: ReturnType<typeof setTimeout> | null = null
  let retries = 0
  const maxFrameCharacters = 1_048_576
  const connect = async (from: number): Promise<void> => {
    if (closed) return
    controller = new AbortController()
    try {
      const response = await fetch(`${opts.baseUrl}/sessions/${encodeURIComponent(opts.sessionId)}/events?subscribeFrom=${from}`, {
        headers: { ...authHeaders(opts.baseUrl), ...businessHeaders(opts.baseUrl) }, signal: controller.signal, redirect: 'error', credentials: 'omit',
      })
      if (!response.ok) {
        if ([401, 403].includes(response.status)) {
          opts.onStateChange?.('fatal')
          return
        }
        throw new Error('event stream rejected')
      }
      const reader = response.body?.getReader()
      if (!reader) throw new Error('event stream unavailable')
      opts.onStateChange?.('connected')
      const decoder = new TextDecoder()
      let pending = ''
      try {
        while (!closed) {
          const chunk = await reader.read()
          if (chunk.done) break
          pending += decoder.decode(chunk.value, { stream: true }).replace(/\r\n/g, '\n')
          let boundary: number
          while ((boundary = pending.indexOf('\n\n')) >= 0) {
            if (boundary > maxFrameCharacters) throw new Error('event frame too large')
            const frame = pending.slice(0, boundary)
            pending = pending.slice(boundary + 2)
            const data = frame.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n')
            if (!data) continue
            try {
              const event = JSON.parse(data) as WireEvent
              if (typeof event.sequence === 'number') {
                if (event.sequence > opts.getCursor()) retries = 0
                opts.onEvent(event)
              }
            } catch { /* Ignore keepalive frames. */ }
          }
          if (pending.length > maxFrameCharacters) throw new Error('event frame too large')
        }
      } finally {
        await reader.cancel().catch(() => {})
        reader.releaseLock()
      }
    } catch {
      if (closed) return
    }
    if (closed) return
    retries++
    if (retries > (opts.maxRetries ?? 6)) { opts.onStateChange?.('fatal'); return }
    opts.onStateChange?.('reconnecting')
    timer = setTimeout(() => { void connect(Math.max(opts.getCursor(), 0) + 1) }, Math.min((opts.backoffBaseMs ?? 500) * 2 ** (retries - 1), 5000))
  }
  void connect(Math.max(opts.initialFrom, 0))
  return { close() { closed = true; controller?.abort(); if (timer) clearTimeout(timer) } }
}

export function openEventStream(opts: EventStreamOptions): EventStreamHandle {
  if (hasTrialAuthorization(opts.baseUrl) || !!businessTokenSupplier?.()) return openAuthorizedEventStream(opts)
  const maxRetries = opts.maxRetries ?? 6
  const backoffBaseMs = opts.backoffBaseMs ?? 500
  const factory = opts.eventSourceFactory ?? ((url: string) => new EventSource(url))
  let es: EventSource | null = null
  let closed = false
  let retries = 0
  let timer: ReturnType<typeof setTimeout> | null = null

  const connect = (from: number): void => {
    if (closed) return
    es = factory(`${opts.baseUrl}/sessions/${encodeURIComponent(opts.sessionId)}/events?subscribeFrom=${from}`)
    es.onopen = () => {
      opts.onStateChange?.('connected')
    }
    es.onmessage = (ev: MessageEvent<string>) => {
      try {
        const parsed = JSON.parse(ev.data) as WireEvent
        if (parsed && typeof parsed.sequence === 'number') {
          if (parsed.sequence > opts.getCursor()) retries = 0
          opts.onEvent(parsed)
        }
      } catch {
        // 非 JSON 帧（keepalive 等）忽略
      }
    }
    es.onerror = () => {
      if (closed) return
      es?.close()
      es = null
      retries += 1
      if (retries > maxRetries) {
        opts.onStateChange?.('fatal')
        return
      }
      opts.onStateChange?.('reconnecting')
      const backoffMs = Math.min(backoffBaseMs * 2 ** (retries - 1), 5000)
      timer = setTimeout(() => {
        connect(Math.max(opts.getCursor(), 0) + 1)
      }, backoffMs)
    }
  }

  connect(Math.max(opts.initialFrom, 0))
  return {
    close(): void {
      closed = true
      if (timer !== null) clearTimeout(timer)
      es?.close()
      es = null
    },
  }
}
