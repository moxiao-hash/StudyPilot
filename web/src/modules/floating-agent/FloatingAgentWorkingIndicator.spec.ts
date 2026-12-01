import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import FloatingAgentHost from './FloatingAgentHost.vue'
import { useFloatingAgentStore } from './floatingAgentStore'
import { openEventStream, sendPrompt } from './floatingAgentClient'

vi.mock('./floatingAgentClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./floatingAgentClient')>()
  return {
    ...actual,
    openEventStream: vi.fn(),
    sendPrompt: vi.fn(),
  }
})

describe('FloatingAgentHost working indicator', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('shows spinner and dynamic status labels while waiting, running tools, and streaming reply', async () => {
    const store = useFloatingAgentStore()
    store.open = true

    const wrapper = mount(FloatingAgentHost, {
      global: {
        plugins: [createPinia()],
        stubs: {
          RouterLink: true,
        },
      },
    })
    // Re-use the active pinia store bound to the mounted component
    const activeStore = useFloatingAgentStore()
    activeStore.open = true
    await nextTick()

    expect(wrapper.find('[data-testid="agent-working-indicator"]').exists()).toBe(false)

    // Waiting for first response token
    activeStore.working = true
    await nextTick()
    const indicator = wrapper.get('[data-testid="agent-working-indicator"]')
    expect(indicator.find('.thinking-spinner').exists()).toBe(true)
    expect(indicator.text()).toContain('正在思考中…')

    // Running a tool call
    activeStore.toolCalls = [{ callId: 'c-1', toolName: 'assessment.wrong_questions.list', status: 'RUNNING' }]
    await nextTick()
    expect(wrapper.get('[data-testid="agent-working-indicator"]').text()).toContain('正在查询与处理…')

    // Tool finished, streaming text reply
    activeStore.toolCalls = [{ callId: 'c-1', toolName: 'assessment.wrong_questions.list', status: 'SUCCEEDED' }]
    activeStore.activeTurn = { turnId: 't-1', textContent: '已为你查询到' } as never
    await nextTick()
    expect(wrapper.get('[data-testid="agent-working-indicator"]').text()).toContain('正在生成回复…')

    // Turn completed
    activeStore.working = false
    await nextTick()
    expect(wrapper.find('[data-testid="agent-working-indicator"]').exists()).toBe(false)
  })

  it('reconnects SSE event stream before sending a new message when previous stream went fatal', async () => {
    let capturedOnStateChange: ((s: 'connected' | 'reconnecting' | 'fatal') => void) | undefined
    const closeMock = vi.fn()
    vi.mocked(openEventStream).mockImplementation((opts) => {
      capturedOnStateChange = opts.onStateChange
      return { close: closeMock }
    })
    vi.mocked(sendPrompt).mockResolvedValue({ status: 'ACCEPTED', turnId: 'turn-reconnect-1' })

    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useFloatingAgentStore(pinia)
    store.sessionId = 'sess-reconnect-1'
    store.runtimeMode = 'offline-mock'

    // Simulate opening panel -> stream opens and then enters fatal state
    store.openPanel()
    expect(openEventStream).toHaveBeenCalledTimes(1)
    capturedOnStateChange?.('fatal')
    expect(store.streamFatal).toBe(true)

    // Sending a message must reopen the SSE stream
    await store.sendUserMessage('你好')
    expect(openEventStream).toHaveBeenCalledTimes(2)
    expect(store.streamFatal).toBe(false)
  })
})
