import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as client from '@/modules/floating-agent/floatingAgentClient'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'

const BASE = 'http://localhost:8100/agent/v1'
let authorized = true
let owner = 'owner-a'
let status = 'READY'
let failSnapshot = false
let config = 'official-v1'
function store() { setActivePinia(createPinia()); return useFloatingAgentStore() }
async function official() {
  const s = store()
  await s.setRuntimeMode('deepseek-official', BASE)
  return s
}
beforeEach(() => {
  sessionStorage.clear(); vi.restoreAllMocks()
  authorized = true; owner = 'owner-a'; status = 'READY'; failSnapshot = false; config = 'official-v1'
  vi.spyOn(client, 'hasTrialAuthorization').mockImplementation(() => authorized)
  vi.spyOn(client, 'getKeyStatus').mockImplementation(async () => ({ configured: true, owner, provider: 'deepseek-official', model: 'deepseek-flash' }))
  vi.spyOn(client, 'createSession').mockResolvedValue({ sessionId: 'session-official-1', configVersion: 'official-v1' })
  vi.spyOn(client, 'resumeSession').mockResolvedValue({ sessionId: 'session-official-1', configVersion: 'official-v1' })
  vi.spyOn(client, 'closeSession').mockResolvedValue()
  vi.spyOn(client, 'clearKey').mockResolvedValue()
  vi.spyOn(client, 'logoutLocalTrial').mockResolvedValue()
  vi.spyOn(client, 'openEventStream').mockReturnValue({ close: vi.fn() })
  vi.spyOn(client, 'getSessionData').mockImplementation(async (_base, sid, resource) => {
    if (failSnapshot) throw Error('401 unauthorized')
    return resource === 'snapshot' ? { sessionId: sid, configVersion: config, mode: 'deepseek-official', owner: 'owner-a', status } : { events: [
      { eventId: 'e1', sequence: 1, type: 'ASSISTANT_MESSAGE', payload: { content: '合成历史回答' } },
      { eventId: 'e2', sequence: 2, type: 'TURN_FINISHED', payload: { endReason: 'COMPLETED' } },
    ] }
  })
})

describe('official real Pinia reload boundary R-O5', () => {
  it('invalidates a checked connection on prompt failure and fatal SSE without dropping credentials', async () => {
    const s = await official()
    await s.refreshKeyStatus(BASE)
    expect(s.trialConnectionVerifiedAt).toEqual(expect.any(Number))
    vi.spyOn(client, 'sendPrompt').mockRejectedValue(Error('network offline'))
    await s.sendUserMessage('synthetic connection check', BASE)
    expect(s.trialConnectionVerifiedAt).toBeNull()
    expect(s.connState).toBe('disconnected')
    await s.refreshKeyStatus(BASE)
    const options = vi.mocked(client.openEventStream).mock.calls[0]![0]
    options.onStateChange?.('fatal')
    expect(s.trialConnectionVerifiedAt).toBeNull()
    expect(s.connState).toBe('disconnected')
    expect(client.hasTrialAuthorization(BASE)).toBe(true)
  })

  it('does not let a stale successful status response undo a later connection failure', async () => {
    const s = store()
    let resolve!: (value: client.KeyStatusResult) => void
    vi.mocked(client.getKeyStatus).mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const pending = s.refreshKeyStatus(BASE)
    s.markDisconnected()
    resolve({ configured: true, provider: 'deepseek-official', model: 'deepseek-flash' })
    await pending
    expect(s.trialConnectionVerifiedAt).toBeNull()
  })
  it('waits without token and reauthorizes SAME session/history over repeated reloads', async () => {
    const before = await official(); before.dispose()
    expect(before.sessionId).toBe('session-official-1')
    const saved = JSON.stringify(sessionStorage)
    expect(saved).toContain('deepseek-official')
    expect(saved).toContain('owner-a')
    authorized = false
    const after = store()
    await after.initSession(BASE)
    expect(after.runtimeMode).toBe('deepseek-official')
    expect(after.awaitingAuthorization).toBe(true)
    expect(client.getSessionData).not.toHaveBeenCalled()
    expect(client.createSession).toHaveBeenCalledTimes(1)
    await after.sendUserMessage('不应派发', BASE)
    expect(client.createSession).toHaveBeenCalledTimes(1)
    authorized = true
    await after.initSession(BASE)
    expect(after.sessionId).toBe('session-official-1')
    expect(after.messages.map(m => m.content)).toContain('合成历史回答')
    expect(after.awaitingAuthorization).toBe(false)
    after.dispose()
    const third = store(); await Promise.all([third.initSession(BASE), third.initSession(BASE)])
    expect(third.sessionId).toBe('session-official-1')
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(client.resumeSession).not.toHaveBeenCalled()
  })

  it.each(['CLOSED', 'FAILED', 'INVALID', '401', 'owner', 'config'])('never silently creates on failed restoration: %s', async failure => {
    const original = await official(); original.dispose()
    if (failure === 'owner') owner = 'owner-b'
    else if (failure === 'config') config = 'other-config'
    else if (failure === '401') failSnapshot = true
    else status = failure
    const after = store(); await after.initSession(BASE)
    expect(after.runtimeMode).toBe('deepseek-official')
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(after.sessionId).toBeNull()
    expect(after.lastError).toBeTruthy()
    expect(JSON.stringify(sessionStorage)).toContain('session-official-1')
  })

  it('resumes LOST original once without sending old prompts or creating', async () => {
    const original = await official(); original.dispose(); status = 'LOST'
    const after = store(); await after.initSession(BASE)
    expect(client.resumeSession).toHaveBeenCalledWith(BASE, 'session-official-1')
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(after.sessionId).toBe('session-official-1')
  })

  it('isolates another service and keeps original metadata available', async () => {
    const before = await official(); before.dispose()
    const after = store(); await after.initSession('http://localhost:18100/agent/v1')
    expect(client.getSessionData).not.toHaveBeenCalled()
    expect(client.createSession).toHaveBeenLastCalledWith('http://localhost:18100/agent/v1', 'offline-mock')
    expect(JSON.stringify(sessionStorage)).toContain('owner-a')
  })

  it('new conversation requires authorization and closes original before explicit new ID', async () => {
    const before = await official(); before.dispose(); authorized = false
    const after = store(); await after.restartSession(BASE)
    expect(client.createSession).toHaveBeenCalledTimes(1)
    authorized = true
    vi.mocked(client.createSession).mockResolvedValue({ sessionId: 'session-new-2', configVersion: 'official-v1' })
    await after.restartSession(BASE)
    expect(client.closeSession).toHaveBeenCalledWith(BASE, 'session-official-1')
    expect(after.sessionId).toBe('session-new-2')
    expect(JSON.stringify(sessionStorage)).not.toContain('session-official-1')
  })

  it('logout during pending history load cannot resurrect the session', async () => {
    const original = await official(); original.dispose()
    const normal = vi.mocked(client.getSessionData).getMockImplementation()!
    let release!: () => void
    const pending = new Promise<void>(resolve => { release = resolve })
    vi.mocked(client.getSessionData).mockImplementation(async (base, sid, resource) => {
      if (resource !== 'snapshot') await pending
      return normal(base, sid, resource)
    })
    const after = store()
    const init = after.initSession(BASE)
    await vi.waitFor(() => expect(client.getSessionData).toHaveBeenCalledWith(BASE, 'session-official-1', 'events/range?frm=1'))
    await after.closeAndReset(BASE)
    release(); await init
    expect(after.sessionId).toBeNull()
    expect(sessionStorage.length).toBe(0)
    expect(after.messages).toEqual([])
  })

  it('does not replace the original when explicit close fails', async () => {
    const s = await official()
    vi.mocked(client.closeSession).mockRejectedValueOnce(Error('401 authorization expired'))
    await s.restartSession(BASE)
    expect(s.sessionId).toBe('session-official-1')
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(JSON.stringify(sessionStorage)).toContain('session-official-1')
  })

  it('keeps corrupted metadata blocked across repeated init until explicit exit', async () => {
    await official()
    const key = sessionStorage.key(0)!
    sessionStorage.setItem(key, '{corrupt')
    const after = store()
    await after.initSession(BASE); await after.initSession(BASE)
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(after.lastError).toContain('损坏')
    await after.closeAndReset(BASE)
    expect(sessionStorage.length).toBe(0)
  })

  it('new owner cannot overwrite or close saved metadata and secrets are never serialized', async () => {
    await official()
    const key = sessionStorage.key(0)!
    const metadata = JSON.parse(sessionStorage.getItem(key)!)
    expect(Object.keys(metadata).sort()).toEqual(['baseUrl', 'configVersion', 'mode', 'owner', 'sessionId'])
    owner = 'owner-b'
    const after = store(); await after.initSession(BASE); await after.restartSession(BASE)
    expect(client.createSession).toHaveBeenCalledTimes(1)
    expect(client.closeSession).not.toHaveBeenCalled()
    expect(JSON.parse(sessionStorage.getItem(key)!)).toEqual(metadata)
  })

  it('switch to mock is explicit and logout/revoke clear retained official identity', async () => {
    const original = await official()
    await original.setRuntimeMode('offline-mock', BASE)
    expect(client.closeSession).toHaveBeenCalledWith(BASE, 'session-official-1')
    expect(client.createSession).toHaveBeenLastCalledWith(BASE, 'offline-mock')
    expect(JSON.stringify(sessionStorage)).not.toContain('owner-a')
    await original.closeAndReset(BASE)
    expect(sessionStorage.length).toBe(0)
    const next = await official()
    await next.revokeApiKey(BASE)
    expect(JSON.stringify(sessionStorage)).not.toContain('session-official-1')
  })

  it('resetSessionForProviderChange clears sessionStorage without leaving stale offline-demo owner and initSession self-heals stale null-session metadata', async () => {
    const s = await official()
    const storageKey = sessionStorage.key(0)!
    expect(storageKey).toBeTruthy()
    s.resetSessionForProviderChange(BASE)
    expect(sessionStorage.length).toBe(0)
    expect(sessionStorage.getItem(storageKey)).toBeNull()

    // Simulate stale poisoned metadata left in sessionStorage (sessionId: null, owner: offline-demo)
    sessionStorage.setItem(storageKey, JSON.stringify({
      mode: 'deepseek-official',
      baseUrl: BASE,
      owner: 'offline-demo',
      sessionId: null,
      configVersion: null,
    }))
    authorized = false
    vi.mocked(client.getKeyStatus).mockResolvedValue({
      configured: true,
      accessMode: 'local-direct',
      owner: 'm4-live-demo-owner',
      provider: 'deepseek-official',
      model: 'group/mix-plus',
    })
    vi.mocked(client.createSession).mockResolvedValueOnce({
      sessionId: 'session-healed-1',
      configVersion: 'official-v1',
    })

    const healed = store()
    await healed.initSession(BASE)
    expect(healed.sessionOwner).toBe('m4-live-demo-owner')
    expect(healed.sessionId).toBe('session-healed-1')
    expect(client.createSession).toHaveBeenLastCalledWith(BASE, 'deepseek-official')
  })
})
