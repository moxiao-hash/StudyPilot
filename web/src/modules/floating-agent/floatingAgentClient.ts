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

export interface CreateSessionResult {
  sessionId: string
  configVersion: string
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

/** 默认 Agent 服务地址；可用 VITE_AGENT_API_BASE 覆盖。 */
export function defaultBaseUrl(): string {
  return (import.meta.env.VITE_AGENT_API_BASE as string | undefined) ?? 'http://localhost:8100/agent/v1'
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
    throw new Error(`${err.code ?? resp.status}: ${err.message ?? resp.statusText}`)
  }
  return body
}

function postJson(url: string, body: unknown): Promise<Response> {
  return fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export interface KeyStatusResult {
  configured: boolean
  provider: string
  model: string
  budget?: {
    totalBudgetCny: number
    spentCny: number
    remainingCny: number
    dispatches: number
  }
}

/** 获取本地开发临时 API Key 状态与预算信息（不含明文 Key）。 */
export async function getKeyStatus(baseUrl: string, owner = 'offline-demo'): Promise<KeyStatusResult> {
  const resp = await fetch(`${baseUrl}/settings/key?owner=${encodeURIComponent(owner)}`)
  return (await parseEnvelope(resp)) as unknown as KeyStatusResult
}

/** 提交本地开发临时 API Key（纯内存暂存，服务重启或撤销后清空）。 */
export async function submitKey(baseUrl: string, owner: string, key: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/settings/key`, { owner, key })
  await parseEnvelope(resp)
}

/** 撤销本地开发临时 API Key 并清空。 */
export async function clearKey(baseUrl: string, owner = 'offline-demo'): Promise<void> {
  const resp = await fetch(`${baseUrl}/settings/key?owner=${encodeURIComponent(owner)}`, {
    method: 'DELETE',
  })
  await parseEnvelope(resp)
}

/** 创建离线演示会话（真实 worker 由服务端启动并被控制插件确认）。 */
export async function createSession(
  baseUrl: string,
  mode: 'offline-mock' | 'deepseek-official' = 'offline-mock',
  configVersion = 'cfg-m1-z1-offline01',
): Promise<CreateSessionResult> {
  const resp = await postJson(`${baseUrl}/sessions`, {
    protocolVersion: '1.0-draft',
    requester: { owner: 'offline-demo' },
    identity: offlineIdentity(),
    configVersion,
    mode,
  })
  const body = await parseEnvelope(resp)
  const session = (body.session ?? {}) as { sessionId?: string; configVersion?: string }
  if (!session.sessionId) throw new Error('createSession: missing sessionId in response')
  return { sessionId: session.sessionId, configVersion: session.configVersion ?? configVersion }
}

/** 恢复会话（原 session ID resume，不重发旧 prompt，无工具重放）。 */
export async function resumeSession(baseUrl: string, sessionId: string): Promise<CreateSessionResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/resume`, {
    protocolVersion: '1.0-draft',
    requester: { owner: 'offline-demo' },
    identity: offlineIdentity(),
  })
  const body = await parseEnvelope(resp)
  const session = (body.session ?? {}) as { sessionId?: string; configVersion?: string }
  if (!session.sessionId) throw new Error('resumeSession: missing sessionId in response')
  return { sessionId: session.sessionId, configVersion: session.configVersion ?? '' }
}

/** 发送一轮用户输入；messageId 为幂等键（worker 重启后重试返回 NO_OP）。 */
export async function sendPrompt(baseUrl: string, sessionId: string, messageId: string, content: string): Promise<PromptResult> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/prompt`, {
    protocolVersion: '1.0-draft',
    prompt: { messageId, content },
    identity: offlineIdentity(),
  })
  const body = await parseEnvelope(resp)
  const turn = body.turn as { turnId?: string } | undefined
  return { status: (body.status as PromptResult['status']) ?? 'ACCEPTED', turnId: turn?.turnId }
}

/** 请求停止当前轮次（真实 cancel：在飞结果如实投影为 CANCELLED）。 */
export async function stopTurn(baseUrl: string, sessionId: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/stop`, {
    reason: 'user',
    identity: offlineIdentity(),
  })
  await parseEnvelope(resp)
}

/** 关闭会话（幂等）。 */
export async function closeSession(baseUrl: string, sessionId: string): Promise<void> {
  const resp = await postJson(`${baseUrl}/sessions/${encodeURIComponent(sessionId)}/close`, {
    identity: offlineIdentity(),
  })
  await parseEnvelope(resp)
}

/**
 * 订阅会话事件流。断线后自动按 `getCursor()+1` 续传重连（有界退避），
 * 超过 maxRetries 上报 fatal，由界面显示真实故障状态。
 */
export function openEventStream(opts: EventStreamOptions): EventStreamHandle {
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
      retries = 0
      opts.onStateChange?.('connected')
    }
    es.onmessage = (ev: MessageEvent<string>) => {
      try {
        const parsed = JSON.parse(ev.data) as WireEvent
        if (parsed && typeof parsed.sequence === 'number') {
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
