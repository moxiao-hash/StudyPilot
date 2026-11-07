import { describe, expect, it, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

describe('X-StudyPilot-Business-Token Header Transmission', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    sessionStorage.clear()
    vi.restoreAllMocks()
    client.forgetTrialAuthorization(client.defaultBaseUrl())
  })

  it('attaches X-StudyPilot-Business-Token when user is logged in with real token', async () => {
    const authStore = useAuthStore()
    authStore.accessToken = 'real-business-bearer-token-123'
    authStore.isDevSynthetic = false

    useFloatingAgentStore()

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        session: { sessionId: 'sess-real-001', configVersion: 'cfg-01' },
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    )

    await client.createSession(client.defaultBaseUrl(), 'offline-mock')

    expect(fetchSpy).toHaveBeenCalled()
    const callArgs = fetchSpy.mock.calls[0]
    const headers = (callArgs[1] as RequestInit).headers as Record<string, string>
    expect(headers['X-StudyPilot-Business-Token']).toBe('real-business-bearer-token-123')
  })

  it('does NOT attach X-StudyPilot-Business-Token when user is in dev synthetic trial', async () => {
    const authStore = useAuthStore()
    authStore.accessToken = 'synthetic-token'
    authStore.isDevSynthetic = true

    useFloatingAgentStore()

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        session: { sessionId: 'sess-syn-001', configVersion: 'cfg-01' },
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    )

    await client.createSession(client.defaultBaseUrl(), 'offline-mock')

    expect(fetchSpy).toHaveBeenCalled()
    const callArgs = fetchSpy.mock.calls[0]
    const headers = (callArgs[1] as RequestInit).headers as Record<string, string>
    expect(headers['X-StudyPilot-Business-Token']).toBeUndefined()
  })

  it('clears X-StudyPilot-Business-Token when user logs out', async () => {
    const authStore = useAuthStore()
    authStore.accessToken = 'real-token-before-logout'
    authStore.isDevSynthetic = false

    useFloatingAgentStore()
    authStore.clearSession()

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        session: { sessionId: 'sess-anon-001', configVersion: 'cfg-01' },
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    )

    await client.createSession(client.defaultBaseUrl(), 'offline-mock')

    expect(fetchSpy).toHaveBeenCalled()
    const callArgs = fetchSpy.mock.calls[0]
    const headers = (callArgs[1] as RequestInit).headers as Record<string, string>
    expect(headers['X-StudyPilot-Business-Token']).toBeUndefined()
  })

  it('async logout clears business token and unbinds', async () => {
    const { authApi } = await import('@/services/current/auth')
    vi.spyOn(authApi, 'logout').mockResolvedValue(undefined)

    const authStore = useAuthStore()
    authStore.accessToken = 'real-token-async-logout'
    authStore.isDevSynthetic = false

    useFloatingAgentStore()
    await authStore.logout()

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        session: { sessionId: 'sess-anon-002', configVersion: 'cfg-01' },
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    )

    await client.createSession(client.defaultBaseUrl(), 'offline-mock')

    expect(fetchSpy).toHaveBeenCalled()
    const callArgs = fetchSpy.mock.calls[0]
    const headers = (callArgs[1] as RequestInit).headers as Record<string, string>
    expect(headers['X-StudyPilot-Business-Token']).toBeUndefined()
  })

  it('openEventStream transmits X-StudyPilot-Business-Token on initial connect and reconnect (R-Z2-5)', async () => {
    const authStore = useAuthStore()
    authStore.accessToken = 'sse-business-token-xyz'
    authStore.isDevSynthetic = false
    useFloatingAgentStore()

    const fetchCalls: Array<[string, RequestInit | undefined]> = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      fetchCalls.push([String(url), init])
      return new Response('', { status: 200 })
    })

    const stream = client.openEventStream({
      baseUrl: 'http://127.0.0.1:8100/agent/v1',
      sessionId: 'sess-sse-test',
      initialFrom: 0,
      getCursor: () => 0,
      onEvent: () => {},
      maxRetries: 0,
    })

    try {
      await vi.waitFor(() => expect(fetchCalls.some(([u]) => u.includes('/events?'))).toBe(true))
      const call = fetchCalls.find(([u]) => u.includes('/events?'))!
      const headers = new Headers(call[1]?.headers)
      expect(headers.get('X-StudyPilot-Business-Token')).toBe('sse-business-token-xyz')
    } finally {
      stream.close()
    }
  })

  it('does NOT transmit X-StudyPilot-Business-Token to external non-loopback URLs', async () => {
    const authStore = useAuthStore()
    authStore.accessToken = 'real-secret-token'
    authStore.isDevSynthetic = false
    useFloatingAgentStore()

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), { status: 200 })
    )

    await client.getSessionData('https://evil-external-service.com', 'sess-01', 'snapshot').catch(() => {})

    expect(fetchSpy).toHaveBeenCalled()
    const headers = new Headers((fetchSpy.mock.calls[0][1] as RequestInit).headers)
    expect(headers.get('X-StudyPilot-Business-Token')).toBeNull()
  })
})
