import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LocalPairingServerFixture } from './fixtures/localPairingServerFixture'
import {
  forgetTrialAuthorization,
  hasTrialAuthorization,
} from '@/modules/floating-agent/floatingAgentClient'
import {
  PAIRING_PROTOCOL_VERSION,
  base64urlEncode,
  startLocalPairing,
  type LocalPairingHandle,
} from '@/modules/floating-agent/localPairing'

const BASE_URL = 'http://localhost:8100/agent/v1'

describe('Local Pairing Protocol (WebCrypto native interoperability)', () => {
  let server: LocalPairingServerFixture
  let handles: LocalPairingHandle[] = []

  beforeEach(() => {
    handles = []
    forgetTrialAuthorization(BASE_URL)
    server = new LocalPairingServerFixture({
      owner: 'developer-alice',
      instanceId: 'inst-test-42',
      origin: 'http://localhost:5173',
      host: 'localhost:8100',
    })

    // Mock global window location if needed in test environment
    if (typeof window !== 'undefined') {
      Object.defineProperty(window, 'location', {
        value: { origin: 'http://localhost:5173' },
        writable: true,
        configurable: true,
      })
      // Ensure window.crypto.subtle uses globalThis.crypto.subtle in jsdom
      if (!window.crypto?.subtle && globalThis.crypto?.subtle) {
        Object.defineProperty(window, 'crypto', {
          value: globalThis.crypto,
          configurable: true,
        })
      }
    }

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const res = await server.handleFetch(url, init)
      if (res) return res
      return new Response(JSON.stringify({ error: { message: `Unhandled test route: ${url}` } }), { status: 404 })
    })
  })

  afterEach(() => {
    for (const h of handles) {
      void h.cancel()
    }
    handles = []
    forgetTrialAuthorization(BASE_URL)
    vi.restoreAllMocks()
  })

  it('successfully starts, displays comparison metadata, polls, decrypts grant and installs memory token', async () => {
    const handle = await startLocalPairing(BASE_URL)
    handles.push(handle)

    // Verify comparison metadata
    expect(handle.version).toBe(PAIRING_PROTOCOL_VERSION)
    expect(handle.instanceId).toBe('inst-test-42')
    expect(handle.owner).toBe('developer-alice')
    expect(handle.origin).toBe('http://localhost:5173')
    expect(handle.host).toBe('localhost:8100')
    expect(handle.compareCode).toMatch(/^\d{4}-\d{4}$/)
    expect(handle.expiresAt).toBeGreaterThan(Date.now())
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)

    // While pending, poll returns pending
    const poll1 = await handle.poll()
    expect(poll1.status).toBe('pending')
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)

    // CLI/Operator approves on server side
    const approved = await server.approve(handle.pairId, {
      token: 'ephemeral-bearer-granted-42',
    })
    expect(approved.token).toBe('ephemeral-bearer-granted-42')

    // Next poll receives approved payload, decrypts and validates
    const poll2 = await handle.poll()
    expect(poll2.status).toBe('approved')
    expect(hasTrialAuthorization(BASE_URL)).toBe(true)

    // Verify secret is NOT in localStorage or sessionStorage or global objects
    expect(sessionStorage.getItem('studypilot.m1.trialToken')).toBeNull()
    if (typeof localStorage !== 'undefined') {
      expect(localStorage.getItem('studypilot.m1.trialToken')).toBeNull()
    }
  })

  it('rejects non-loopback base URLs before sending network requests', async () => {
    await expect(startLocalPairing('https://external-service.org/agent/v1')).rejects.toThrow('回环')
    await expect(startLocalPairing('http://192.168.1.100:8100/agent/v1')).rejects.toThrow('回环')
  })

  it('rejects start response when server returns mismatched origin or host', async () => {
    vi.spyOn(server, 'handleStart').mockImplementationOnce(async (body) => {
      const standard = await server.handleStart(body, { origin: 'http://evil-origin.example.com' })
      return standard
    })
    await expect(startLocalPairing(BASE_URL)).rejects.toThrow(/Origin|origin/)

    vi.spyOn(server, 'handleStart').mockImplementationOnce(async (body) => {
      const standard = await server.handleStart(body, { host: 'otherhost:9999' })
      return standard
    })
    await expect(startLocalPairing(BASE_URL)).rejects.toThrow(/Host|host/)
  })

  it('rejects start response when server returns invalid public key', async () => {
    vi.spyOn(server, 'handleStart').mockImplementationOnce(async (body) => {
      const standard = await server.handleStart(body)
      return {
        ...standard,
        serverPublicKey: base64urlEncode(new Uint8Array(32)), // Not a 65-byte P-256 key
      }
    })
    await expect(startLocalPairing(BASE_URL)).rejects.toThrow(/公钥|public key/i)
  })

  it('strictly increments counter and signs HMAC proof for every poll and cancel', async () => {
    const handle = await startLocalPairing(BASE_URL)
    handles.push(handle)

    const spyPoll = vi.spyOn(server, 'handlePoll')
    await handle.poll()
    expect(spyPoll).toHaveBeenLastCalledWith(expect.objectContaining({
      pairId: handle.pairId,
      counter: 1,
      proof: expect.any(String),
    }))

    await handle.poll()
    expect(spyPoll).toHaveBeenLastCalledWith(expect.objectContaining({
      pairId: handle.pairId,
      counter: 2,
      proof: expect.any(String),
    }))

    const spyCancel = vi.spyOn(server, 'handleCancel')
    await handle.cancel()
    expect(spyCancel).toHaveBeenLastCalledWith(expect.objectContaining({
      pairId: handle.pairId,
      counter: 3,
      proof: expect.any(String),
    }))
  })

  it('rejects approved payload if AAD or ciphertext was tampered with on the wire', async () => {
    const handle = await startLocalPairing(BASE_URL)
    handles.push(handle)

    // Approve with tampered AAD
    await server.approve(handle.pairId, { tamperAad: true })

    await expect(handle.poll()).rejects.toThrow()
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)
  })

  it('rejects approved payload if decrypted plaintext bindings do not match start session', async () => {
    const handle = await startLocalPairing(BASE_URL)
    handles.push(handle)

    // Tamper owner inside the decrypted plaintext
    await server.approve(handle.pairId, {
      customPlaintext: JSON.stringify({
        token: 'stolen-token',
        expiresAt: Date.now() + 1800_000,
        owner: 'malicious-attacker', // Mismatch!
        instanceId: handle.instanceId,
        origin: handle.origin,
        host: handle.host,
      }),
    })

    await expect(handle.poll()).rejects.toThrow(/owner/)
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)
  })

  it('correctly handles server denial and expiration states', async () => {
    const handle1 = await startLocalPairing(BASE_URL)
    handles.push(handle1)
    server.deny(handle1.pairId)
    const res1 = await handle1.poll()
    expect(res1.status).toBe('denied')
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)

    const handle2 = await startLocalPairing(BASE_URL)
    handles.push(handle2)
    server.expire(handle2.pairId)
    const res2 = await handle2.poll()
    expect(res2.status).toBe('expired')
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)
  })

  it('drops an expired installed grant so no stale bearer is reused', async () => {
    const { installPairedAuthorization } = await import('@/modules/floating-agent/floatingAgentClient')
    installPairedAuthorization(BASE_URL, 'expired-grant-token', Date.now() - 1)
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)
  })

  it('rejects a grant whose decrypted expiry is already past', async () => {
    const handle = await startLocalPairing(BASE_URL)
    handles.push(handle)
    await server.approve(handle.pairId, { token: 'should-never-install', expiresAt: Date.now() - 1000 })
    await expect(handle.poll()).rejects.toThrow(/过期/)
    expect(hasTrialAuthorization(BASE_URL)).toBe(false)
  })
})
