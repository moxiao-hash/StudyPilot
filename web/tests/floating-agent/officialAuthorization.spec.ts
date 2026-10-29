import { afterEach, describe, expect, it, vi } from 'vitest'
import { authorizeLocalTrial, clearKey, createSession, forgetTrialAuthorization, getKeyStatus, hasTrialAuthorization, logoutLocalTrial, openEventStream, submitKey } from '@/modules/floating-agent/floatingAgentClient'

const BASE = 'http://localhost:8100/agent/v1'
const TOKEN = 'fake-local-control-token-for-client-probes'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
afterEach(() => { forgetTrialAuthorization(BASE); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('official authenticated client boundary', () => {
  it('rejects remote targets and invalid authorization without retaining token', async () => {
    const fetch = vi.fn().mockResolvedValue(json({ detail: 'unauthorized' }, 401))
    vi.stubGlobal('fetch', fetch)
    await expect(authorizeLocalTrial('https://evil.invalid/agent/v1', TOKEN)).rejects.toThrow('回环')
    expect(fetch).not.toHaveBeenCalled()
    await expect(authorizeLocalTrial(BASE, TOKEN)).rejects.toThrow('unauthorized')
    expect(hasTrialAuthorization(BASE)).toBe(false)
  })

  it('bounds a stalled status request including its response body and retains an existing token', async () => {
    vi.useFakeTimers()
    try {
      const fetch = vi.fn().mockResolvedValueOnce(json({ configured: false }))
        .mockResolvedValueOnce({ ok: true, text: () => new Promise(() => {}) })
      vi.stubGlobal('fetch', fetch)
      await authorizeLocalTrial(BASE, TOKEN)
      const status = expect(getKeyStatus(BASE)).rejects.toThrow('超时')
      await vi.advanceTimersByTimeAsync(5_001)
      await status
      expect(hasTrialAuthorization(BASE)).toBe(true)
      expect(fetch.mock.calls[1]![1].signal.aborted).toBe(true)
    } finally { vi.useRealTimers() }
  })

  it('rejects malformed status rather than treating HTTP 200 as verification', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({})))
    await expect(authorizeLocalTrial(BASE, TOKEN)).rejects.toThrow('状态')
    expect(hasTrialAuthorization(BASE)).toBe(false)
  })

  it('sends auth only in headers and lets server bind owner for key and session operations', async () => {
    const fetch = vi.fn().mockImplementation(async (url: string) => url.endsWith('/sessions') ? json({ session: { sessionId: 'sess-test', configVersion: 'cfg-m1-official-01' } }) : json({ configured: true }))
    vi.stubGlobal('fetch', fetch)
    await authorizeLocalTrial(BASE, TOKEN)
    await submitKey(BASE, 'sk-fake-not-real-client-key')
    await createSession(BASE, 'deepseek-official')
    await clearKey(BASE)
    for (const [url, init] of fetch.mock.calls) {
      expect(url).not.toContain(TOKEN)
      expect(init.headers.Authorization).toBe(`Bearer ${TOKEN}`)
      expect(init.redirect).toBe('error')
      expect(String(init.body ?? '')).not.toContain('owner')
      expect(String(init.body ?? '')).not.toContain(TOKEN)
    }
    await logoutLocalTrial(BASE)
    expect(hasTrialAuthorization(BASE)).toBe(false)
  })

  it('uses authenticated fetch SSE and cancels it without putting token in URL', async () => {
    const encoder = new TextEncoder()
    let calls = 0
    const fetch = vi.fn().mockImplementation(async () => {
      calls++
      if (calls === 1) return json({ configured: true })
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(encoder.encode('data: {"sequence":1,"eventId":"evt-test","type":"TURN_STARTED"}\n\n'))
      } }))
    })
    vi.stubGlobal('fetch', fetch)
    await authorizeLocalTrial(BASE, TOKEN)
    const seen: unknown[] = []
    const handle = openEventStream({ baseUrl: BASE, sessionId: 'sess-test', initialFrom: 0, getCursor: () => 0, onEvent: e => seen.push(e) })
    await vi.waitFor(() => expect(seen).toHaveLength(1))
    const [url, init] = fetch.mock.calls[1]!
    expect(url).toBe(`${BASE}/sessions/sess-test/events?subscribeFrom=0`)
    expect(init.headers.Authorization).toBe(`Bearer ${TOKEN}`)
    handle.close()
    expect(init.signal.aborted).toBe(true)
  })
})
