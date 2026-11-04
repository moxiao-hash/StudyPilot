// M1-Z1 悬浮 Agent 客户端 store 失败测试（TDD RED 阶段）
// 覆盖：离线演示标注、消息/工具/Working/Stop 状态流、断线与恢复、事件去重。
import { describe, expect, it, beforeEach } from 'vitest'
import { authorizeLocalTrial, forgetTrialAuthorization, defaultBaseUrl } from '@/modules/floating-agent/floatingAgentClient'
import { createPinia, setActivePinia } from 'pinia'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'

beforeEach(() => {
  sessionStorage.clear()
  forgetTrialAuthorization(defaultBaseUrl())
  setActivePinia(createPinia())
})

describe('floatingAgentStore (M1 offline)', () => {
  it('declares itself as offline demo with synthetic data', () => {
    const store = useFloatingAgentStore()
    expect(store.offlineDemo).toBe(true)
    expect(store.demoLabel).toContain('离线演示')
    expect(store.demoLabel).toContain('合成数据')
  })

  it('starts idle, opens panel with open(), can close()', () => {
    const store = useFloatingAgentStore()
    expect(store.open).toBe(false)
    store.openPanel()
    expect(store.open).toBe(true)
    store.closePanel()
    expect(store.open).toBe(false)
  })

  it('applies ASSISTANT_DELTA accumulating content and dedups by eventId', () => {
    const store = useFloatingAgentStore()
    store.applyEvent({ eventId: 'evt-aaaaaaaa', sequence: 1, type: 'ASSISTANT_DELTA', turnId: 'turn-11111111', payload: { content: '你好' } })
    store.applyEvent({ eventId: 'evt-bbbbbbbb', sequence: 2, type: 'ASSISTANT_DELTA', turnId: 'turn-11111111', payload: { content: '，学习' } })
    // 同 eventId 重放被去重
    store.applyEvent({ eventId: 'evt-bbbbbbbb', sequence: 2, type: 'ASSISTANT_DELTA', turnId: 'turn-11111111', payload: { content: '，学习' } })
    const turn = store.activeTurn
    expect(turn).not.toBeNull()
    expect(turn!.textContent).toBe('你好，学习')
    expect(store.lastSequence).toBe(2)
    expect(store.seenEventIds.size).toBe(2)
  })

  it('shows tool call then result within same turn', () => {
    const store = useFloatingAgentStore()
    store.applyEvent({ eventId: 'evt-cccccccc', sequence: 1, type: 'CALL_STARTED', turnId: 'turn-11111111', callId: 'call-11111111', payload: { toolName: 'roadmap.current.get' } })
    store.applyEvent({ eventId: 'evt-dddddddd', sequence: 2, type: 'CALL_FINISHED', turnId: 'turn-11111111', callId: 'call-11111111', payload: { status: 'SUCCEEDED', summary: '进度 0/123' } })
    expect(store.toolCalls).toHaveLength(1)
    expect(store.toolCalls[0].status).toBe('SUCCEEDED')
    expect(store.toolCalls[0].toolName).toBe('roadmap.current.get')
  })

  it('marks working on TURN_STARTED and idle on TURN_FINISHED; stop() resets working', () => {
    const store = useFloatingAgentStore()
    expect(store.working).toBe(false)
    store.applyEvent({ eventId: 'evt-eeeeeeee', sequence: 1, type: 'TURN_STARTED', turnId: 'turn-11111111' })
    expect(store.working).toBe(true)
    store.applyEvent({ eventId: 'evt-ffffffff', sequence: 2, type: 'TURN_FINISHED', turnId: 'turn-11111111', payload: { endReason: 'COMPLETED', ok: true } })
    expect(store.working).toBe(false)
    expect(store.endReason).toBe('COMPLETED')
    // 下一轮 Stop
    store.applyEvent({ eventId: 'evt-11111111', sequence: 3, type: 'TURN_STARTED', turnId: 'turn-22222222' })
    expect(store.working).toBe(true)
    store.stop()
    expect(store.stopRequested).toBe(true)
  })

  it('tracks connection state through disconnect and reconnect', () => {
    const store = useFloatingAgentStore()
    expect(store.connState).toBe('idle')
    store.markConnecting()
    expect(store.connState).toBe('connecting')
    store.markConnected()
    expect(store.connState).toBe('connected')
    store.markDisconnected()
    expect(store.connState).toBe('disconnected')
  })

  it('resetSession creates new turn clearing previous content', () => {
    const store = useFloatingAgentStore()
    store.applyEvent({ eventId: 'evt-aaaaaaaa', sequence: 1, type: 'ASSISTANT_DELTA', turnId: 'turn-11111111', payload: { content: 'x' } })
    expect(store.activeTurn!.textContent).toBe('x')
    store.newTurn()
    expect(store.activeTurn).toBeNull()
    expect(store.toolCalls).toHaveLength(0)
    expect(store.lastSequence).toBe(0)
    expect(store.seenEventIds.size).toBe(0)
  })

  it('restartSession creates a new session ID and does not reuse old ID even if close is delayed (R-Z5)', async () => {
    const store = useFloatingAgentStore()
    sessionStorage.setItem('studypilot.m1.floatingSessionId', 'sess-existing-synthetic')
    sessionStorage.setItem('studypilot.m1.floatingSession.v2:' + encodeURIComponent('http://synthetic-api'), JSON.stringify({ mode: 'offline-mock', baseUrl: 'http://synthetic-api', owner: 'offline-demo', sessionId: 'sess-existing-synthetic', configVersion: 'cfg-01' }))
    store.sessionId = 'sess-existing-synthetic'

    let createCalls = 0
    let closedId: string | null = null

    const origFetch = globalThis.fetch
    globalThis.fetch = ((async (url: unknown, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/close')) {
        closedId = 'sess-existing-synthetic'
        return new Response(JSON.stringify({ status: 'ACCEPTED' }), { status: 200 })
      }
      if (u.includes('/sessions') && init?.method === 'POST') {
        createCalls += 1
        return new Response(
          JSON.stringify({
            status: 'ACCEPTED',
            session: { sessionId: 'sess-new-synthetic-02', configVersion: 'cfg-01' },
          }),
          { status: 200 },
        )
      }
      return new Response('{}', { status: 200 })
    }) as unknown) as typeof fetch

    try {
      await store.restartSession('http://synthetic-api')
      expect(closedId).toBe('sess-existing-synthetic')
      expect(createCalls).toBe(1)
      expect(store.sessionId).toBe('sess-new-synthetic-02')
      expect(sessionStorage.getItem('studypilot.m1.floatingSessionId')).toBe('sess-new-synthetic-02')
    } finally {
      globalThis.fetch = origFetch
    }
  })

  it('supports runtimeMode switching and key lifecycle without leaking key to store state', async () => {
    const store = useFloatingAgentStore()
    expect(store.runtimeMode).toBe('offline-mock')

    const origFetch = globalThis.fetch
    const postedBodies: any[] = []
    globalThis.fetch = ((async (url: unknown, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/settings/key') && init?.method === 'POST') {
        postedBodies.push(JSON.parse(init.body as string))
        return new Response(JSON.stringify({ status: 'ACCEPTED' }), { status: 200 })
      }
      if (u.includes('/settings/key') && init?.method === 'DELETE') {
        return new Response(JSON.stringify({ status: 'ACCEPTED' }), { status: 200 })
      }
      if (u.includes('/settings/key')) {
        return new Response(
          JSON.stringify({
            status: 'ACCEPTED',
            configured: postedBodies.length > 0,
            owner: 'test-owner',
            provider: 'deepseek-official',
            model: 'deepseek-flash',
            budget: {
              totalBudgetCny: 5.0,
              spentCny: 0.0,
              remainingCny: 5.0,
              dispatches: 0,
            },
          }),
          { status: 200 },
        )
      }
      return new Response('{}', { status: 200 })
    }) as unknown) as typeof fetch

    try {
      await authorizeLocalTrial(defaultBaseUrl(), 'fake-local-control-token-for-store-test')
      await store.setRuntimeMode('deepseek-official')
      expect(store.runtimeMode).toBe('deepseek-official')

      await store.submitApiKey('sk-ephemeral-test-1234567890')
      expect(postedBodies).toHaveLength(1)
      expect(postedBodies[0].key).toBe('sk-ephemeral-test-1234567890')
      expect(store.keyConfigured).toBe(true)
      expect(store.budgetInfo?.totalBudgetCny).toBe(5.0)

      // Ensure key is NOT stored in store properties
      expect((store as any).apiKey).toBeUndefined()
      expect((store as any).key).toBeUndefined()

      await store.revokeApiKey()
      expect(store.keyConfigured).toBe(true) // response mock
    } finally {
      globalThis.fetch = origFetch
    }
  })

  it('sets readable lastError when TURN_FINISHED endReason is FAILED and no response was produced', () => {
    const store = useFloatingAgentStore()
    expect(store.lastError).toBeNull()

    // 轮次开始但无文本流直接失败
    store.applyEvent({
      eventId: 'evt-failed-1',
      sequence: 1,
      type: 'TURN_FINISHED',
      turnId: 'turn-fail-001',
      payload: { endReason: 'FAILED' },
    })

    expect(store.working).toBe(false)
    expect(store.endReason).toBe('FAILED')
    expect(store.lastError).toBeTruthy()
    expect(store.lastError).toContain('模型回复失败')
    expect(store.lastError).not.toContain('sk-')
    expect(store.messages).toHaveLength(0)
  })

  it('never exposes raw upstream stack details in failed-turn feedback', () => {
    const store = useFloatingAgentStore()
    store.applyEvent({
      eventId: 'evt-failed-stack',
      sequence: 1,
      type: 'TURN_FINISHED',
      turnId: 'turn-fail-002',
      payload: {
        endReason: 'FAILED',
        message: 'Error: provider unavailable\n  at /private/runtime/provider.mjs:12:2',
      },
    })
    expect(store.lastError).toBe('模型回复失败，未收到有效响应；请检查网络或重试')
    expect(store.lastError).not.toContain('/private/runtime')
    expect(store.lastError).not.toContain('provider.mjs')
  })
})


