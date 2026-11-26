import test from 'node:test'
import assert from 'node:assert/strict'
import { registerCompactionBudgetPolicy } from '../../app/integration/worker_driver.mjs'

function createHarness({ payloadBytes, compactImpl, hasCompaction = true }) {
  let preStepHandler = null
  const compactionCalls = []
  const ctx = {
    on(event, handler) {
      if (event === 'agent/pre-step') preStepHandler = handler
    },
    get(service) {
      if (service !== 'compaction') return undefined
      if (!hasCompaction) return undefined
      return {
        async compactIfNeeded(agent, trigger, signal) {
          compactionCalls.push({ agent, trigger, signal })
          if (compactImpl) return compactImpl(agent, trigger, signal)
          return null
        },
      }
    },
  }
  const bigText = 'x'.repeat(payloadBytes)
  const agent = {
    session: {
      requestHeader() {
        return { config: { provider: 'deepseek-official', model: 'codex/gpt-6.2-sol' } }
      },
      deriveMessages() {
        return [{ role: 'system', content: [{ type: 'text', text: bigText }] }]
      },
    },
  }
  return {
    ctx,
    agent,
    compactionCalls,
    run(config, { aborted = false } = {}) {
      registerCompactionBudgetPolicy(ctx, config)
      const controller = new AbortController()
      if (aborted) controller.abort(new Error('user aborted'))
      let nextCalled = false
      const promise = preStepHandler(
        { agent, messages: [], signal: controller.signal },
        async () => {
          nextCalled = true
          return { kind: 'continue' }
        },
      )
      return promise.then((res) => ({ res, nextCalled, controller }))
    },
  }
}

test('customProvider skips compaction for ~45KB payload below 192KB threshold', async () => {
  const h = createHarness({ payloadBytes: 45_000 })
  const { res, nextCalled } = await h.run({ customProvider: true })
  assert.equal(h.compactionCalls.length, 0)
  assert.equal(nextCalled, true)
  assert.deepEqual(res, { kind: 'continue' })
})

test('customProvider triggers compaction for >=192KB payload', async () => {
  const h = createHarness({ payloadBytes: 195_000 })
  const { nextCalled } = await h.run({ customProvider: true })
  assert.equal(h.compactionCalls.length, 1)
  assert.equal(h.compactionCalls[0].trigger, 'context-overflow')
  assert.equal(nextCalled, true)
})

test('default (non-custom) triggers compaction for ~45KB payload at 32KB threshold', async () => {
  const h = createHarness({ payloadBytes: 45_000 })
  const { nextCalled } = await h.run({ customProvider: false })
  assert.equal(h.compactionCalls.length, 1)
  assert.equal(nextCalled, true)
})

test('non-fatal compaction error does not fail turn when signal is not aborted', async () => {
  const h = createHarness({
    payloadBytes: 45_000,
    compactImpl: async () => {
      throw new Error('summary is not smaller than the shadowed content (223 estimated framed tokens >= 9)')
    },
  })
  const { res, nextCalled } = await h.run({ customProvider: false })
  assert.equal(h.compactionCalls.length, 1)
  assert.equal(nextCalled, true)
  assert.deepEqual(res, { kind: 'continue' })
})

test('aborted signal during compaction failure propagates abort and skips next()', async () => {
  const controller = new AbortController()
  let preStepHandler = null
  const ctx = {
    on(event, handler) {
      if (event === 'agent/pre-step') preStepHandler = handler
    },
    get(service) {
      if (service !== 'compaction') return undefined
      return {
        async compactIfNeeded(_agent, _trigger, _signal) {
          controller.abort(new DOMException('Aborted', 'AbortError'))
          throw new Error('compaction aborted mid-flight')
        },
      }
    },
  }
  const agent = {
    session: {
      requestHeader: () => ({ config: { provider: 'deepseek-official', model: 'deepseek-flash' } }),
      deriveMessages: () => [{ role: 'user', content: 'x'.repeat(45_000) }],
    },
  }
  registerCompactionBudgetPolicy(ctx, { customProvider: false })
  let nextCalled = false
  await assert.rejects(
    preStepHandler({ agent, messages: [], signal: controller.signal }, async () => {
      nextCalled = true
      return { kind: 'continue' }
    }),
    (err) => err?.name === 'AbortError',
  )
  assert.equal(nextCalled, false)
})

test('missing compaction service above threshold still throws fail-closed error', async () => {
  const h = createHarness({ payloadBytes: 45_000, hasCompaction: false })
  await assert.rejects(
    h.run({ customProvider: false }),
    /native compaction unavailable at transport pressure/,
  )
})
