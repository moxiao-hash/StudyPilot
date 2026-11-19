import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import {
  extractPageContextFromRoute,
  extractPageContextFromWindow,
  resolveCurrentPageContext,
  sanitizeClientPageContext,
  setPageContextOverride,
  type PageContextPayload,
} from '@/modules/floating-agent/pageContext'

const fetchMock = vi.fn()

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const testRouter = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: { template: '<div>home</div>' } },
    { path: '/roadmaps/:id', name: 'roadmap-detail', component: { template: '<div>roadmap</div>' } },
    { path: '/courses/:id', name: 'course-detail', component: { template: '<div>course</div>' } },
    { path: '/tasks/:id', name: 'task-detail', component: { template: '<div>task</div>' } },
    { path: '/wrong-questions', name: 'wrong-questions', component: { template: '<div>wrong</div>' } },
    { path: '/schedule', name: 'schedule', component: { template: '<div>schedule</div>' } },
  ],
})

beforeEach(() => {
  sessionStorage.clear()
  setActivePinia(createPinia())
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal(
    'EventSource',
    class {
      close() {}
    },
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('M3 Page Context & Sanitization', () => {
  it('extracts route and entity hints across roadmap, course, task, wrong-question, and schedule routes', () => {
    expect(
      extractPageContextFromRoute({
        path: '/roadmaps/rm-java-backend',
        name: 'roadmap-detail',
        params: { id: 'rm-java-backend' },
        query: { nodeId: 'node-spring-ioc' },
      }),
    ).toEqual({
      route: '/roadmaps/rm-java-backend',
      routeKey: 'roadmap-detail',
      entityType: 'roadmap',
      entityId: 'rm-java-backend',
      selectedEntityId: 'node-spring-ioc',
    })

    expect(
      extractPageContextFromRoute({
        path: '/courses/course-cs61a',
        name: 'course-detail',
        params: { id: 'course-cs61a' },
      }),
    ).toEqual({
      route: '/courses/course-cs61a',
      routeKey: 'course-detail',
      entityType: 'course',
      entityId: 'course-cs61a',
    })

    expect(
      extractPageContextFromRoute({
        path: '/wrong-questions',
        name: 'wrong-questions',
        query: { questionId: 'wq-42' },
      }),
    ).toEqual({
      route: '/wrong-questions',
      routeKey: 'wrong-questions',
      entityType: 'wrong_question',
      entityId: 'wq-42',
      selectedEntityId: 'wq-42',
    })

    expect(
      extractPageContextFromRoute({
        path: '/schedule',
        name: 'schedule',
      }),
    ).toEqual({
      route: '/schedule',
      routeKey: 'schedule',
      entityType: 'schedule',
    })
  })

  it('strips forged identity, secret, and businessSource keys from clientContext', () => {
    const cleaned = sanitizeClientPageContext({
      route: '/roadmaps/rm-1',
      entityType: 'roadmap',
      entityId: 'rm-1',
      userId: 'forged-user',
      owner: 'forged-owner',
      apiKey: '{{SECRET_x2r5g527}}',
      accessToken: 'jwt-leak',
      businessSource: 'synthetic-fixture',
    })
    expect(cleaned).toEqual({
      route: '/roadmaps/rm-1',
      entityType: 'roadmap',
      entityId: 'rm-1',
    })
  })
})

describe('M3 Structured Question Card, Steer, History & Compaction', () => {
  it('renders AgentQuestionCard on INTERACTION_REQUIRED and POSTs respond to resume turn', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    store.openPanel()
    store.sessionId = 'sess-m3-qcard'
    await wrapper.vm.$nextTick()

    store.applyEvent({
      eventId: 'evt-q1',
      sequence: 1,
      type: 'TURN_STARTED',
      turnId: 'turn-q1',
    })
    store.applyEvent({
      eventId: 'evt-q2',
      sequence: 2,
      type: 'INTERACTION_REQUIRED',
      turnId: 'turn-q1',
      payload: {
        interactionId: 'ix-demo-01',
        kind: 'question',
        questionId: 'focus_mode',
        header: '今日学习重心',
        question: '请选择你希望优先推进的方向：',
        options: [
          { label: '优先清理到期错题', description: '先完成错题复盘' },
          { label: '推进主线路线图节点', description: '继续学习当前节点' },
        ],
        multiSelect: false,
      },
    })
    await wrapper.vm.$nextTick()

    const card = wrapper.find('[data-testid="agent-question-card"]')
    expect(card.exists()).toBe(true)
    expect(card.text()).toContain('今日学习重心')

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ status: 'ACCEPTED', turn: { turnId: 'turn-q1' } }),
    )

    const optionButtons = wrapper.findAll('[data-testid="question-option-btn"]')
    expect(optionButtons).toHaveLength(2)
    await optionButtons[0]!.trigger('click')

    await vi.waitFor(() => expect(store.pendingQuestion).toBeNull())
    expect(store.messages[store.messages.length - 1]).toEqual({
      role: 'user',
      content: '优先清理到期错题',
    })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toContain('/sessions/sess-m3-qcard/respond')
    expect(JSON.parse(init.body).respondTo).toEqual({
      interactionId: 'ix-demo-01',
      kind: 'question',
      questionId: 'focus_mode',
      answer: '优先清理到期错题',
    })
  })

  it('shows mid-turn Steer button while working and dispatches POST /steer', async () => {
    await testRouter.push('/roadmaps/rm-java-01?nodeId=node-ioc')
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    store.openPanel()
    store.sessionId = 'sess-m3-steer'
    store.applyEvent({
      eventId: 'evt-s1',
      sequence: 1,
      type: 'TURN_STARTED',
      turnId: 'turn-s1',
    })
    await wrapper.vm.$nextTick()

    expect(wrapper.find('[data-testid="chat-stop-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="chat-steer-btn"]').exists()).toBe(false)

    const composer = wrapper.get('[data-testid="chat-composer"]')
    await composer.setValue('请只列出高优先级任务')
    await wrapper.vm.$nextTick()

    const steerBtn = wrapper.find('[data-testid="chat-steer-btn"]')
    expect(steerBtn.exists()).toBe(true)

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ status: 'ACCEPTED', turn: { turnId: 'turn-s1' } }),
    )
    await steerBtn.trigger('click')

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toContain('/sessions/sess-m3-steer/steer')
    const body = JSON.parse(init.body)
    expect(body.steer).toEqual({ content: '请只列出高优先级任务' })
    expect(body.clientContext).toMatchObject({
      route: '/roadmaps/rm-java-01',
      entityType: 'roadmap',
      entityId: 'rm-java-01',
      selectedEntityId: 'node-ioc',
    })
  })

  it('loads session history, switches sessions, and replays interleaved messages without duplicate bubbles', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    store.openPanel()
    store.sessionId = 'sess-current'
    await wrapper.vm.$nextTick()

    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        status: 'OK',
        sessions: [
          {
            sessionId: 'sess-history-01',
            title: '查询今日日程与错题',
            status: 'READY',
            mode: 'offline-mock',
            configVersion: 'cfg-m1-z1-offline01',
            lastSequence: 6,
          },
          {
            sessionId: 'sess-current',
            title: '当前对话',
            status: 'READY',
            mode: 'offline-mock',
            configVersion: 'cfg-m1-z1-offline01',
            lastSequence: 0,
          },
        ],
      }),
    )

    await wrapper.get('[data-testid="floating-history-btn"]').trigger('click')
    await vi.waitFor(() => expect(store.sessionHistory).toHaveLength(2))
    await wrapper.vm.$nextTick()

    const items = wrapper.findAll('[data-testid="floating-history-item"]')
    expect(items).toHaveLength(2)
    expect(items[0]!.text()).toContain('查询今日日程与错题')

    fetchMock
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'OK',
          sessionId: 'sess-history-01',
          configVersion: 'cfg-m1-z1-offline01',
          userMessages: [
            { messageId: 'msg-1', content: '今天日程有什么？' },
            { messageId: 'msg-1', content: '今天日程有什么？' }, // duplicate id dedup check
            { messageId: 'msg-2', content: '错题汇总呢？' },
          ],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'OK',
          events: [
            { eventId: 'e1', sequence: 1, type: 'TURN_STARTED', turnId: 't1' },
            { eventId: 'e2', sequence: 2, type: 'ASSISTANT_MESSAGE', turnId: 't1', payload: { content: '今日共有 2 项任务。' } },
            { eventId: 'e3', sequence: 3, type: 'TURN_FINISHED', turnId: 't1', payload: { endReason: 'COMPLETED', ok: true } },
            { eventId: 'e4', sequence: 4, type: 'TURN_STARTED', turnId: 't2' },
            { eventId: 'e5', sequence: 5, type: 'ASSISTANT_MESSAGE', turnId: 't2', payload: { content: '待复习错题共 3 道。' } },
            { eventId: 'e6', sequence: 6, type: 'TURN_FINISHED', turnId: 't2', payload: { endReason: 'COMPLETED', ok: true } },
          ],
        }),
      )

    await items[0]!.trigger('click')
    await vi.waitFor(() => expect(store.sessionId).toBe('sess-history-01'))

    expect(store.messages).toEqual([
      { role: 'user', content: '今天日程有什么？' },
      { role: 'assistant', content: '今日共有 2 项任务。' },
      { role: 'user', content: '错题汇总呢？' },
      { role: 'assistant', content: '待复习错题共 3 道。' },
    ])
  })

  it('projects page-context and compaction PROGRESS events into store state', () => {
    const store = useFloatingAgentStore()
    store.applyEvent({
      eventId: 'evt-p1',
      sequence: 1,
      type: 'PROGRESS',
      turnId: 'turn-1',
      payload: {
        stage: 'page-context',
        summary: '当前页面上下文：route=/roadmaps/rm-1 | entityType=roadmap | entityId=rm-1',
      },
    })
    expect(store.lastBoundPageContext).toContain('route=/roadmaps/rm-1')

    store.applyEvent({
      eventId: 'evt-p2',
      sequence: 2,
      type: 'PROGRESS',
      payload: {
        stage: 'compaction',
        summary: '已压缩前序 8 轮对话摘要',
      },
    })
    expect(store.compactionNotice).toBe('已压缩前序 8 轮对话摘要')
  })
})

describe('M3 Page Context — 真实路由与最小定位边界', () => {
  afterEach(() => {
    setPageContextOverride(null)
    window.history.replaceState({}, '', '/')
  })

  it('covers real router paths: roadmap stages/modules/nodes, courses slug, wrong-questions, today', () => {
    expect(
      extractPageContextFromRoute({
        path: '/roadmap/stages/stage-01',
        name: 'roadmap-stage',
        params: { id: 'stage-01' },
      }),
    ).toEqual({
      route: '/roadmap/stages/stage-01',
      routeKey: 'roadmap-stage',
      entityType: 'roadmap_stage',
      entityId: 'stage-01',
    })

    expect(
      extractPageContextFromRoute({
        path: '/roadmap/modules/mod-01',
        name: 'roadmap-module',
        params: { id: 'mod-01' },
      }),
    ).toEqual({
      route: '/roadmap/modules/mod-01',
      routeKey: 'roadmap-module',
      entityType: 'roadmap_module',
      entityId: 'mod-01',
    })

    expect(
      extractPageContextFromRoute({
        path: '/roadmap/nodes/node-ioc',
        name: 'roadmap-node',
        params: { id: 'node-ioc' },
      }),
    ).toEqual({
      route: '/roadmap/nodes/node-ioc',
      routeKey: 'roadmap-node',
      entityType: 'roadmap_node',
      entityId: 'node-ioc',
    })

    // 真实路由使用 :slug 作为课程参数
    expect(
      extractPageContextFromRoute({
        path: '/courses/course-cs61a',
        name: 'course-detail',
        params: { slug: 'course-cs61a' },
      }),
    ).toEqual({
      route: '/courses/course-cs61a',
      routeKey: 'course-detail',
      entityType: 'course',
      entityId: 'course-cs61a',
    })

    // 任务定位：今日任务 + taskId
    expect(
      extractPageContextFromRoute({
        path: '/today',
        name: 'today',
        query: { taskId: 'task-09' },
      }),
    ).toEqual({
      route: '/today',
      routeKey: 'today',
      entityType: 'task',
      entityId: 'task-09',
      selectedEntityId: 'task-09',
    })
  })

  it('caps field length and drops non-string / oversized values', () => {
    const longId = 'x'.repeat(200)
    const ctx = extractPageContextFromRoute({
      path: `/roadmap/nodes/${longId}`,
      name: 'roadmap-node',
      params: { id: longId },
      query: { nodeId: ['a', 'b'] },
    })
    expect(ctx.entityId).toHaveLength(128)
    expect(ctx.selectedEntityId).toBeUndefined()
  })

  it('window branch forwards only allowlisted query and never hash', () => {
    window.history.replaceState({}, '', '/wrong-questions?questionId=wq-42&apiKey=leak#frag')
    expect(extractPageContextFromWindow()).toEqual({
      route: '/wrong-questions',
      routeKey: 'wrong-questions',
      entityType: 'wrong_question',
      entityId: 'wq-42',
      selectedEntityId: 'wq-42',
    })
    expect(JSON.stringify(extractPageContextFromWindow())).not.toContain('leak')
    expect(JSON.stringify(extractPageContextFromWindow())).not.toContain('frag')
  })

  it('sanitizes manual override before it can reach clientContext', () => {
    setPageContextOverride({
      route: '/roadmaps/rm-1',
      entityType: 'roadmap',
      userId: 'forged-user',
      apiKey: 'leak',
    } as unknown as PageContextPayload)
    expect(resolveCurrentPageContext()).toEqual({
      route: '/roadmaps/rm-1',
      entityType: 'roadmap',
    })
  })
})
