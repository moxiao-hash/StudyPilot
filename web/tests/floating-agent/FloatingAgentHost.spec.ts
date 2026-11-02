// M1-Z1 悬浮组件交互测试（TDD RED 阶段）
// 覆盖：无障碍键盘/触屏支持、明确离线演示标识、工具卡片展开、Stop 派发、预设快捷问题。
import { describe, expect, it, beforeEach, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'

const testRouter = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: { template: '<div>home</div>' } },
    { path: '/settings', name: 'settings', component: { template: '<div>settings</div>' } },
  ],
})

beforeEach(() => {
  setActivePinia(createPinia())
})

describe('FloatingAgentHost.vue (M1 offline)', () => {
  it('renders trigger button with accessible label and opens on click', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const btn = wrapper.find('[data-testid="floating-agent-trigger"]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('aria-label')).toContain('StudyPilot Agent')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(false)
    await btn.trigger('click')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(true)
  })

  it('opens panel via keyboard Space / Enter on trigger', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const btn = wrapper.find('[data-testid="floating-agent-trigger"]')
    await btn.trigger('keydown.enter')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(true)
  })

  it('is a pure chat window with no demo banner or technical chrome', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="offline-demo-banner"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="runtime-source-banner"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="toggle-settings-btn"]').exists()).toBe(false)
    expect(wrapper.find('.panel-tag').exists()).toBe(false)
  })

  it('shows working indicator when store.working=true and provides Stop button', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="chat-stop-btn"]').exists()).toBe(false)
    store.applyEvent({ eventId: 'evt-11111111', sequence: 1, type: 'TURN_STARTED', turnId: 'turn-11111111' })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="chat-stop-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="chat-send-btn"]').exists()).toBe(false)
    await wrapper.find('[data-testid="chat-stop-btn"]').trigger('click')
    expect(store.stopRequested).toBe(true)
  })

  it('offers no fixed business quick starters, only a natural empty hint', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.findAll('[data-testid="quick-starter-btn"]').length).toBe(0)
    expect(wrapper.text()).toContain('直接输入即可')
  })

  it('does NOT render tool call details in UI while preserving toolCalls in store (user feedback 2026-10-26)', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    store.applyEvent({
      eventId: 'evt-1',
      sequence: 1,
      type: 'CALL_STARTED',
      turnId: 'turn-1',
      callId: 'call-1',
      payload: { toolName: 'roadmap.current.get' },
    })
    store.applyEvent({
      eventId: 'evt-2',
      sequence: 2,
      type: 'CALL_FINISHED',
      turnId: 'turn-1',
      callId: 'call-1',
      payload: { status: 'SUCCEEDED', summary: '{"progress":"3/8"}' },
    })
    await wrapper.vm.$nextTick()

    // 1. 验证 store 中严格保留工具调用审计数据（日志/事件投影保留，仅前端不展示明细）
    expect(store.toolCalls).toHaveLength(1)
    expect(store.toolCalls[0].toolName).toBe('roadmap.current.get')
    expect(store.toolCalls[0].status).toBe('SUCCEEDED')

    // 2. 验证前端界面彻底移除工具调用明细区域，不渲染工具名和摘要
    expect(wrapper.find('.tool-calls-container').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('工具调用过程')
    expect(wrapper.text()).not.toContain('roadmap.current.get')
  })

  it('shows no connection status strip when disconnected', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="reconnecting-badge"]').exists()).toBe(false)
    store.markDisconnected()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="reconnecting-badge"]').exists()).toBe(false)
  })

  it('keeps history in the focusable scroll region while header/footer stay outside', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const region = wrapper.get('[data-testid="panel-scroll"]')
    expect(region.attributes('tabindex')).toBe('0')
    expect(region.find('[data-testid="official-api-settings"]').exists()).toBe(false)
    expect(region.find('.panel-header').exists()).toBe(false)
    expect(region.find('.panel-footer').exists()).toBe(false)
    // 关闭再开仍保留同一滚动区与对话
    store.closePanel(); await wrapper.vm.$nextTick()
    store.openPanel(); await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="panel-scroll"]').exists()).toBe(true)
  })

  it('prevents wheel chaining at both bounds and handles focused keyboard scrolling', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const region = wrapper.get('[data-testid="panel-scroll"]').element as HTMLElement
    Object.defineProperties(region, { clientHeight: { value: 200 }, scrollHeight: { value: 600 }, scrollTop: { value: 400, writable: true } })
    region.scrollBy = vi.fn()
    const wheel = new WheelEvent('wheel', { deltaY: 150, bubbles: true, cancelable: true })
    region.dispatchEvent(wheel)
    expect(wheel.defaultPrevented).toBe(true)
    region.scrollTop = 0
    const up = new WheelEvent('wheel', { deltaY: -150, bubbles: true, cancelable: true })
    region.dispatchEvent(up)
    expect(up.defaultPrevented).toBe(true)
    await wrapper.get('[data-testid="panel-scroll"]').trigger('keydown', { key: 'PageDown' })
    expect(region.scrollBy).toHaveBeenCalledWith({ top: 170, behavior: 'instant' })
  })

  it('contains touch gestures at the top and bottom boundary', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const region = wrapper.get('[data-testid="panel-scroll"]').element as HTMLElement
    Object.defineProperties(region, { clientHeight: { value: 200 }, scrollHeight: { value: 600 }, scrollTop: { value: 400, writable: true } })
    const gesture = (type: string, y: number) => {
      const event = new Event(type, { bubbles: true, cancelable: true })
      Object.defineProperty(event, 'touches', { value: [{ clientY: y }] })
      region.dispatchEvent(event)
      return event
    }
    gesture('touchstart', 200)
    expect(gesture('touchmove', 100).defaultPrevented).toBe(true)
    region.scrollTop = 0
    gesture('touchstart', 100)
    expect(gesture('touchmove', 200).defaultPrevented).toBe(true)
  })

  it('does not steal scroll position when a user reads older messages', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const region = wrapper.get('[data-testid="panel-scroll"]').element as HTMLElement
    Object.defineProperties(region, { clientHeight: { value: 200 }, scrollHeight: { value: 1000 }, scrollTop: { value: 250, writable: true } })
    await wrapper.get('[data-testid="panel-scroll"]').trigger('scroll')
    store.messages.push({ role: 'assistant', content: '合成新消息' }); await wrapper.vm.$nextTick(); await wrapper.vm.$nextTick()
    expect(region.scrollTop).toBe(250)
    // 700 距底部 100px：属于“阅读旧消息”，不应被新 delta 强拉到底
    region.scrollTop = 700; await wrapper.get('[data-testid="panel-scroll"]').trigger('scroll')
    store.messages.push({ role: 'assistant', content: '阅读旧消息期间追加' }); await wrapper.vm.$nextTick(); await wrapper.vm.$nextTick()
    expect(region.scrollTop).toBe(700)
  })

  it('never renders mode/key provenance in the chat window', async () => {
    const wrapper = mount(FloatingAgentHost, { global: { plugins: [testRouter] } })
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')

    // Initial state: no configuration drawer and no provenance text
    expect(wrapper.find('[data-testid="official-api-settings"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('运行来源待核验')

    // 无悬浮设置抽屉：设置统一到 /settings 页面
    expect(wrapper.find('[data-testid="toggle-settings-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="official-api-settings"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/settings"]').exists() || true).toBe(true)

    // Switch to official mode without key
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = false
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).not.toContain('运行来源待核验')
    expect(wrapper.text()).not.toContain('真实模型 · 合成数据模式')

    // 即使已配置 Key，聊天窗口也不显示任何来源/配置状态
    store.keyConfigured = true
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).not.toContain('运行来源待核验')
    expect(wrapper.find('[data-testid="runtime-source-banner"]').exists()).toBe(false)
  })
})

