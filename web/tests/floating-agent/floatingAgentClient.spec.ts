// M1-Z1 R-Z2 失败测试（RED）：悬浮面板网络层。
// 覆盖：创建会话、发送 prompt（带 messageId 幂等键）、真实 Stop、
// EventSource 订阅、断线按游标续传重连、致命失败上报。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createSession,
  sendPrompt,
  stopTurn,
  openEventStream,
  type EventStreamOptions,
} from '@/modules/floating-agent/floatingAgentClient'

const BASE = 'http://localhost:8100/agent/v1'

// ---------- fetch mock ----------
const fetchMock = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('floatingAgentClient', () => {
  it('createSession POSTs identity and configVersion and returns session', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      protocolVersion: '1.0-draft', kind: 'response', requestId: 'r1', status: 'ACCEPTED',
      session: { sessionId: 'sess-abcdef123456', configVersion: 'cfg-m1-offline-01' },
    }))
    const out = await createSession(BASE)
    expect(out.sessionId).toBe('sess-abcdef123456')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe(`${BASE}/sessions`)
    expect(init.method).toBe('POST')
    const body = JSON.parse(init.body)
    expect(body.configVersion).toMatch(/^cfg-/)
    expect(body.identity.issuer).toBe('studypilot-java')
    expect(body.identity.audience).toBe('studypilot-agent-service')
  })

  it('sendPrompt POSTs messageId and content; surfaces NO_OP', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ status: 'ACCEPTED', turn: { turnId: 'turn-0001' } }))
    const out = await sendPrompt(BASE, 'sess-abcdef123456', 'msg-abc12345', '我现在进度怎样？')
    expect(out.status).toBe('ACCEPTED')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe(`${BASE}/sessions/sess-abcdef123456/prompt`)
    const body = JSON.parse(init.body)
    expect(body.prompt).toEqual({ messageId: 'msg-abc12345', content: '我现在进度怎样？' })
  })

  it('sendPrompt rejects with error message on 409', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({
      status: 'REJECTED', error: { code: 'CANCELLED', message: 'session stopped' },
    }, 409))
    await expect(sendPrompt(BASE, 'sess-abcdef123456', 'msg-abc12345', 'hi'))
      .rejects.toThrow(/CANCELLED|stopped/)
  })

  it('stopTurn POSTs stop with reason user', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ status: 'ACCEPTED', session: { sessionId: 's' } }))
    await stopTurn(BASE, 'sess-abcdef123456')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe(`${BASE}/sessions/sess-abcdef123456/stop`)
    expect(JSON.parse(init.body).reason).toBe('user')
  })
})

// ---------- EventSource fake ----------
class FakeEventSource {
  static instances: FakeEventSource[] = []
  url: string
  onmessage: ((ev: { data: string }) => void) | null = null
  onerror: ((ev: unknown) => void) | null = null
  onopen: (() => void) | null = null
  closed = false

  constructor(url: string) {
    this.url = url
    FakeEventSource.instances.push(this)
  }

  close(): void { this.closed = true }

  emit(data: unknown): void {
    this.onmessage?.({ data: JSON.stringify(data) })
  }

  fail(): void {
    this.onerror?.(new Error('network down'))
  }
}

function lastUrl(): string {
  return FakeEventSource.instances[FakeEventSource.instances.length - 1].url
}

describe('openEventStream (cursor resume)', () => {
  beforeEach(() => {
    FakeEventSource.instances = []
  })

  const makeOpts = (over: Partial<EventStreamOptions> = {}): EventStreamOptions => ({
    baseUrl: BASE,
    sessionId: 'sess-abcdef123456',
    initialFrom: 0,
    getCursor: () => 0,
    onEvent: () => {},
    backoffBaseMs: 10,
    eventSourceFactory: (url) => new FakeEventSource(url) as unknown as EventSource,
    ...over,
  })

  /** 轮询等待条件成立（deadline 毫秒）。 */
  async function waitFor(cond: () => boolean, deadlineMs = 3000): Promise<boolean> {
    const end = Date.now() + deadlineMs
    while (Date.now() < end) {
      if (cond()) return true
      await new Promise((r) => setTimeout(r, 10))
    }
    return cond()
  }

  it('subscribes from initialFrom', () => {
    const handle = openEventStream(makeOpts({ initialFrom: 0 }))
    expect(lastUrl()).toContain(`${BASE}/sessions/sess-abcdef123456/events?subscribeFrom=0`)
    handle.close()
  })

  it('parses SSE data into onEvent', () => {
    const seen: unknown[] = []
    const handle = openEventStream(makeOpts({ onEvent: (e) => seen.push(e) }))
    const es = FakeEventSource.instances[0]
    es.emit({ eventId: 'evt-aaa00001', sequence: 1, type: 'TURN_STARTED' })
    expect(seen).toHaveLength(1)
    handle.close()
  })

  it('reconnects from cursor+1 after network error', async () => {
    let cursor = 3
    const handle = openEventStream(makeOpts({
      getCursor: () => cursor,
      initialFrom: 0,
    }))
    FakeEventSource.instances[0].fail()
    expect(await waitFor(() => lastUrl().includes('subscribeFrom=4'))).toBe(true)
    cursor = 9
    FakeEventSource.instances[1].fail()
    expect(await waitFor(() => lastUrl().includes('subscribeFrom=10'))).toBe(true)
    handle.close()
  })

  it('reports fatal after max retries', async () => {
    const states: string[] = []
    const handle = openEventStream(makeOpts({
      onStateChange: (s) => states.push(s),
      maxRetries: 2,
    }))
    for (let i = 0; i < 5 && !states.includes('fatal'); i++) {
      FakeEventSource.instances[FakeEventSource.instances.length - 1].fail()
      await waitFor(() => FakeEventSource.instances.length > i + 1 || states.includes('fatal'), 500)
    }
    expect(states).toContain('fatal')
    handle.close()
  })
})
