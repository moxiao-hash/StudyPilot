// M2-Z5 K1: explicit businessSource for session creation.
//
// The request body must declare `businessSource` derived from the SAME token
// snapshot used for the header: token -> 'java-real', no token -> 'synthetic-fixture'.
// Model `mode` (offline-mock/deepseek-official) is independent from data source.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createSession,
  setBusinessTokenSupplier,
} from '@/modules/floating-agent/floatingAgentClient'

const BASE = 'http://127.0.0.1:8100/agent/v1'
const fetchMock = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  setBusinessTokenSupplier(null)
})

afterEach(() => {
  setBusinessTokenSupplier(null)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function accepted() {
  return new Response(JSON.stringify({
    protocolVersion: '1.0-draft', kind: 'response', requestId: 'r1', status: 'ACCEPTED',
    session: { sessionId: 'sess-m2z5-000001', configVersion: 'cfg-m1-z1-offline01' },
  }), { status: 200, headers: { 'Content-Type': 'application/json' } })
}

function bodyOf(callIndex = 0) {
  return JSON.parse(String((fetchMock.mock.calls[callIndex]![1] as RequestInit).body))
}

describe('explicit businessSource on session creation (M2-Z5)', () => {
  it('sends businessSource=java-real with the token header when a real token exists', async () => {
    setBusinessTokenSupplier(() => 'real-login-token-abc')
    fetchMock.mockResolvedValueOnce(accepted())

    await createSession(BASE, 'deepseek-official')

    const init = fetchMock.mock.calls[0]![1] as RequestInit
    expect(new Headers(init.headers).get('X-StudyPilot-Business-Token')).toBe('real-login-token-abc')
    expect(bodyOf().businessSource).toBe('java-real')
    // Model mode stays independent of the data source.
    expect(bodyOf().mode).toBe('deepseek-official')
  })

  it('sends businessSource=synthetic-fixture and no header when no token exists', async () => {
    setBusinessTokenSupplier(() => null)
    fetchMock.mockResolvedValueOnce(accepted())

    await createSession(BASE, 'offline-mock')

    const init = fetchMock.mock.calls[0]![1] as RequestInit
    expect(new Headers(init.headers).has('X-StudyPilot-Business-Token')).toBe(false)
    // No credential must never open a real-business session.
    expect(bodyOf().businessSource).toBe('synthetic-fixture')
  })

  it('keeps body source and header from one token snapshot even if the supplier flips mid-request', async () => {
    let current: string | null = 'first-real-token'
    setBusinessTokenSupplier(() => current)
    fetchMock.mockImplementation(async () => {
      // Simulate an account switch happening while the request is in flight.
      current = null
      return accepted()
    })

    await createSession(BASE, 'deepseek-official')

    const init = fetchMock.mock.calls[0]![1] as RequestInit
    expect(new Headers(init.headers).get('X-StudyPilot-Business-Token')).toBe('first-real-token')
    expect(bodyOf().businessSource).toBe('java-real')
  })

  it('never sends a business token or java-real to a non-loopback target', async () => {
    setBusinessTokenSupplier(() => 'real-login-token-abc')
    fetchMock.mockResolvedValueOnce(accepted())

    await createSession('https://external.example.com/agent/v1', 'deepseek-official')

    const init = fetchMock.mock.calls[0]![1] as RequestInit
    expect(new Headers(init.headers).has('X-StudyPilot-Business-Token')).toBe(false)
    expect(bodyOf().businessSource).toBe('synthetic-fixture')
  })

  it('does not leak the token into the request URL or body', async () => {
    setBusinessTokenSupplier(() => 'secret-token-should-not-leak')
    fetchMock.mockResolvedValueOnce(accepted())

    await createSession(BASE, 'deepseek-official')

    const [url, init] = fetchMock.mock.calls[0]!
    expect(String(url)).not.toContain('secret-token-should-not-leak')
    expect(String((init as RequestInit).body)).not.toContain('secret-token-should-not-leak')
  })
})
