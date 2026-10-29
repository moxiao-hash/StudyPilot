// M1-Z1 悬浮组件交互测试（TDD RED 阶段）
// 覆盖：无障碍键盘/触屏支持、明确离线演示标识、工具卡片展开、Stop 派发、预设快捷问题。
import { describe, expect, it, beforeEach, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'

beforeEach(() => {
  setActivePinia(createPinia())
})

describe('FloatingAgentHost.vue (M1 offline)', () => {
  it('renders trigger button with accessible label and opens on click', async () => {
    const wrapper = mount(FloatingAgentHost)
    const btn = wrapper.find('[data-testid="floating-agent-trigger"]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('aria-label')).toContain('StudyPilot Agent')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(false)
    await btn.trigger('click')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(true)
  })

  it('opens panel via keyboard Space / Enter on trigger', async () => {
    const wrapper = mount(FloatingAgentHost)
    const btn = wrapper.find('[data-testid="floating-agent-trigger"]')
    await btn.trigger('keydown.enter')
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(true)
  })

  it('displays prominent offline demo banner with synthetic data disclaimer', async () => {
    const wrapper = mount(FloatingAgentHost)
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    const banner = wrapper.find('[data-testid="offline-demo-banner"]')
    expect(banner.exists()).toBe(true)
    expect(banner.text()).toContain('运行来源待核验')
    expect(banner.text()).not.toContain('真实模型已连接')
  })

  it('shows working indicator when store.working=true and provides Stop button', async () => {
    const wrapper = mount(FloatingAgentHost)
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="stop-turn-btn"]').exists()).toBe(false)
    store.applyEvent({ eventId: 'evt-11111111', sequence: 1, type: 'TURN_STARTED', turnId: 'turn-11111111' })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="stop-turn-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="working-indicator"]').exists()).toBe(true)
    await wrapper.find('[data-testid="stop-turn-btn"]').trigger('click')
    expect(store.stopRequested).toBe(true)
  })

  it('renders quick starter questions: 当前进度 / 下一步 / 只有30分钟', async () => {
    const wrapper = mount(FloatingAgentHost)
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    const starters = wrapper.findAll('[data-testid="quick-starter-btn"]')
    expect(starters.length).toBeGreaterThanOrEqual(3)
    const texts = starters.map(s => s.text())
    expect(texts.some(t => t.includes('进度'))).toBe(true)
    expect(texts.some(t => t.includes('下一步'))).toBe(true)
    expect(texts.some(t => t.includes('30分钟') || t.includes('三十分钟'))).toBe(true)
  })

  it('does NOT render tool call details in UI while preserving toolCalls in store (user feedback 2026-10-26)', async () => {
    const wrapper = mount(FloatingAgentHost)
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

  it('shows disconnected / reconnect banner when connState is disconnected', async () => {
    const wrapper = mount(FloatingAgentHost)
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    expect(wrapper.find('[data-testid="reconnecting-badge"]').exists()).toBe(false)
    store.markDisconnected()
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="reconnecting-badge"]').exists()).toBe(true)
  })

  it('contains settings and history in the same focusable scroll region while controls stay outside', async () => {
    const store = useFloatingAgentStore(); store.openPanel(); store.showSettings = true
    const wrapper = mount(FloatingAgentHost)
    const region = wrapper.get('[data-testid="floating-agent-scroll"]')
    expect(region.attributes('tabindex')).toBe('0')
    expect(region.find('[data-testid="official-api-settings"]').exists()).toBe(true)
    expect(region.find('.panel-body').exists()).toBe(true)
    expect(region.find('.panel-header').exists()).toBe(false)
    expect(region.find('.panel-footer').exists()).toBe(false)
  })

  it('prevents wheel chaining at both bounds and handles focused keyboard scrolling', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost)
    const region = wrapper.get('[data-testid="floating-agent-scroll"]').element as HTMLElement
    Object.defineProperties(region, { clientHeight: { value: 200 }, scrollHeight: { value: 600 }, scrollTop: { value: 400, writable: true } })
    region.scrollBy = vi.fn()
    const wheel = new WheelEvent('wheel', { deltaY: 150, bubbles: true, cancelable: true })
    region.dispatchEvent(wheel)
    expect(wheel.defaultPrevented).toBe(true)
    region.scrollTop = 0
    const up = new WheelEvent('wheel', { deltaY: -150, bubbles: true, cancelable: true })
    region.dispatchEvent(up)
    expect(up.defaultPrevented).toBe(true)
    await wrapper.get('[data-testid="floating-agent-scroll"]').trigger('keydown', { key: 'PageDown' })
    expect(region.scrollBy).toHaveBeenCalledWith({ top: 170, behavior: 'instant' })
  })

  it('contains touch gestures at the top and bottom boundary', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost)
    const region = wrapper.get('[data-testid="floating-agent-scroll"]').element as HTMLElement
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

  it('does not scroll incoming messages over settings or a user reading older messages', async () => {
    const store = useFloatingAgentStore(); store.openPanel()
    const wrapper = mount(FloatingAgentHost)
    const region = wrapper.get('[data-testid="floating-agent-scroll"]').element as HTMLElement
    Object.defineProperties(region, { clientHeight: { value: 200 }, scrollHeight: { value: 1000 }, scrollTop: { value: 250, writable: true } })
    await wrapper.get('[data-testid="floating-agent-scroll"]').trigger('scroll')
    store.messages.push({ role: 'assistant', content: '合成新消息' }); await wrapper.vm.$nextTick(); await wrapper.vm.$nextTick()
    expect(region.scrollTop).toBe(250)
    region.scrollTop = 800; await wrapper.get('[data-testid="floating-agent-scroll"]').trigger('scroll')
    store.showSettings = true
    store.messages.push({ role: 'assistant', content: '设置阅读期间追加' }); await wrapper.vm.$nextTick(); await wrapper.vm.$nextTick()
    expect(region.scrollTop).toBe(800)
  })

  it('toggles settings panel and updates banner dynamically based on mode and key status', async () => {
    const wrapper = mount(FloatingAgentHost)
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')

    // Initial state: mock mode
    expect(wrapper.find('[data-testid="official-api-settings"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('运行来源待核验')

    // Toggle settings
    const toggleBtn = wrapper.find('[data-testid="toggle-settings-btn"]')
    expect(toggleBtn.exists()).toBe(true)
    await toggleBtn.trigger('click')
    expect(wrapper.find('[data-testid="official-api-settings"]').exists()).toBe(true)

    // Switch to official mode without key
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = false
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('运行来源待核验')

    // A configured key does not establish the actual runtime source.
    store.keyConfigured = true
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('运行来源待核验')
    expect(wrapper.text()).not.toContain('真实模型 · 合成数据模式')
  })
})

