import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { openEventStream, setDirectMode } from '@/modules/floating-agent/floatingAgentClient'
const BASE = 'http://127.0.0.1:8100/agent/v1'
beforeEach(() => setDirectMode(BASE, true))
afterEach(() => { setDirectMode(BASE, false); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('bounds reconnects even when a server repeatedly returns HTTP200 with no events', async () => {
  const fetchMock = vi.fn(() => Promise.resolve(new Response(new ReadableStream({ start(c) { c.close() } }))))
  vi.stubGlobal('fetch', fetchMock)
  const states: string[] = []
  const handle = openEventStream({ baseUrl: BASE, sessionId: 'sess-bounded', initialFrom: 0,
    getCursor: () => 0, onEvent: () => {}, onStateChange: s => states.push(s), maxRetries: 2, backoffBaseMs: 1 })
  try {
    await vi.waitFor(() => expect(states).toContain('fatal'), { timeout: 300 })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  } finally { handle.close() }
})

it('rejects an oversized unterminated frame and cancels its reader', async () => {
  const cancelled = vi.fn()
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(new ReadableStream({
    start(c) { c.enqueue(new TextEncoder().encode('data: ' + 'x'.repeat(1_048_577))) },
    cancel: cancelled,
  })))))
  const states: string[] = []
  const handle = openEventStream({ baseUrl: BASE, sessionId: 'sess-oversize', initialFrom: 0,
    getCursor: () => 0, onEvent: () => {}, onStateChange: s => states.push(s), maxRetries: 0 })
  try {
    await vi.waitFor(() => expect(states).toContain('fatal'), { timeout: 300 })
    expect(cancelled).toHaveBeenCalledTimes(1)
  } finally { handle.close() }
})
