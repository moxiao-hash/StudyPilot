// M3 gate: native compaction must share the fixed endpoint, request bounds, and budget ledger.
// Uses an in-memory fetch stub only; never calls a real model or a network endpoint.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createGuardedFetch } from '../../app/integration/official_transport.mjs'

test('explicit M3 compaction is metered through the same constrained transport', async () => {
  const calls = []
  const rpc = []
  const endpoint = 'http://127.0.0.1:12345/chat/completions'
  const fetch = createGuardedFetch({ endpoint, sessionId: 'sess-compact-bound', apiKey: 'synthetic-only',
    allowCompaction: true,
    rpc: async (action, payload) => { rpc.push({ action, ...payload }); return action === 'reserve' ? { reservationId: 'r-compaction' } : {} },
    fetchImpl: async (...args) => { calls.push(args); return new Response('data: [DONE]\n\n', { headers: { 'content-type': 'text/event-stream' } }) },
  })
  const request = { method: 'POST', headers: { 'x-deepseek-harness-compact': '1', 'x-deepseek-harness-session-id': 'sess-compact-bound' },
    body: JSON.stringify({ model: 'deepseek-flash', max_tokens: 2048, stream: true, stream_options: { include_usage: true }, thinking: { type: 'disabled' }, messages: [{ role: 'user', content: 'Summarize synthetic learning preferences.' }] }),
  }
  await (await fetch(endpoint, request)).text()
  assert.equal(calls.length, 1)
  assert.equal(rpc.filter(row => row.action === 'reserve').length, 1)
  assert.equal(rpc.filter(row => row.action === 'attempt').length, 1)
  assert.equal(new Headers(calls[0][1].headers).get('x-deepseek-harness-compact'), null)
  const before = calls.length
  await assert.rejects(fetch(endpoint, { ...request, headers: { ...request.headers, 'x-deepseek-harness-session-id': 'different-session' } }))
  assert.equal(calls.length, before)
})

function compactRequest(overrides = {}) {
  return { method: 'POST', headers: { 'x-deepseek-harness-compact': '1', 'x-deepseek-harness-session-id': 'session-a' },
    body: JSON.stringify({ model: 'deepseek-flash', max_tokens: 2048, stream: true,
      stream_options: { include_usage: true }, thinking: { type: 'disabled' },
      messages: [{ role: 'user', content: 'Synthetic summary' }] }), ...overrides }
}

for (const [name, options, headers] of [
  ['default deny', {}, { 'x-deepseek-harness-compact': '1', 'x-deepseek-harness-session-id': 'session-a' }],
  ['invalid marker', { allowCompaction: true }, { 'x-deepseek-harness-compact': 'true', 'x-deepseek-harness-session-id': 'session-a' }],
  ['missing session', { allowCompaction: true }, { 'x-deepseek-harness-compact': '1' }],
  ['foreign session', { allowCompaction: true }, { 'x-deepseek-harness-compact': '1', 'x-deepseek-harness-session-id': 'session-b' }],
]) test(`native compaction rejects ${name} before budget or wire dispatch`, async () => {
  let sideEffects = 0
  const fetch = createGuardedFetch({ endpoint: 'http://127.0.0.1:12345/chat/completions',
    sessionId: 'session-a', apiKey: 'synthetic', ...options,
    rpc: async () => { sideEffects++; throw Error('unexpected rpc') },
    fetchImpl: async () => { sideEffects++; throw Error('unexpected wire') } })
  await assert.rejects(fetch('http://127.0.0.1:12345/chat/completions', compactRequest({ headers })), /compaction blocked/)
  assert.equal(sideEffects, 0)
})

test('native compaction respects pre-abort and budget refusal without wire dispatch', async () => {
  for (const aborted of [true, false]) {
    let reservations = 0, dispatches = 0
    const controller = new AbortController()
    if (aborted) controller.abort()
    const fetch = createGuardedFetch({ endpoint: 'http://127.0.0.1:12345/chat/completions',
      sessionId: 'session-a', apiKey: 'synthetic', allowCompaction: true,
      rpc: async () => { reservations++; throw Error('budget exhausted') },
      fetchImpl: async () => { dispatches++; throw Error('unexpected wire') } })
    await assert.rejects(fetch('http://127.0.0.1:12345/chat/completions', compactRequest({ signal: controller.signal })))
    assert.equal(reservations, aborted ? 0 : 1)
    assert.equal(dispatches, 0)
  }
})

test('native compaction cancels reservation when stop arrives during reserve', async () => {
  const controller = new AbortController()
  const actions = []
  let dispatches = 0
  const fetch = createGuardedFetch({ endpoint: 'http://127.0.0.1:12345/chat/completions',
    sessionId: 'session-a', apiKey: 'synthetic', allowCompaction: true,
    rpc: async action => { actions.push(action); if (action === 'reserve') { controller.abort(); return { reservationId: 'reserved' } } return {} },
    fetchImpl: async () => { dispatches++; throw Error('unexpected wire') } })
  await assert.rejects(fetch('http://127.0.0.1:12345/chat/completions', compactRequest({ signal: controller.signal })))
  assert.deepEqual(actions, ['reserve', 'notSent'])
  assert.equal(dispatches, 0)
})
