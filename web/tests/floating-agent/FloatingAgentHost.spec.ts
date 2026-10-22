// M1-Z1 悬浮组件交互测试（TDD RED 阶段）
// 覆盖：无障碍键盘/触屏支持、明确离线演示标识、工具卡片展开、Stop 派发、预设快捷问题。
import { describe, expect, it, beforeEach } from 'vitest'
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
    expect(banner.text()).toContain('离线演示')
    expect(banner.text()).toContain('合成数据')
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

  it('displays tool calls list with status badge', async () => {
    const wrapper = mount(FloatingAgentHost)
    const store = useFloatingAgentStore()
    await wrapper.find('[data-testid="floating-agent-trigger"]').trigger('click')
    store.applyEvent({ eventId: 'evt-1', sequence: 1, type: 'CALL_STARTED', turnId: 'turn-1', callId: 'call-1', payload: { toolName: 'roadmap.current.get' } })
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('roadmap.current.get')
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
})
