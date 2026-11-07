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
})
