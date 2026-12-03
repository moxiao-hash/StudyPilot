import { mount } from '@vue/test-utils'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import { http } from '@/services/http'
import actualRouter from '@/app/router'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import UnifiedSettingsView from '@/modules/settings/UnifiedSettingsView.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import { useAuthStore } from '@/stores/auth'
import { defaultBaseUrl, forgetTrialAuthorization, hasTrialAuthorization, installPairedAuthorization } from '@/modules/floating-agent/floatingAgentClient'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: { template: '<div>home</div>' } },
    { path: '/settings', name: 'settings', component: { template: '<div>settings</div>' } },
  ],
})

function mountHost() {
  const store = useFloatingAgentStore()
  store.openPanel()
  store.messages.push({ role: 'assistant', content: '既有对话应保持' })
  return { wrapper: mount(FloatingAgentHost, { global: { plugins: [router] } }), store }
}

beforeEach(async () => {
  sessionStorage.clear()
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  // 真实 router 有登录守卫：使用测试用已认证身份夹具，不触碰真实账户
  const auth = useAuthStore()
  auth.accessToken = 'fixture-jwt'
  auth.user = {
    id: 'unified-fixture',
    email: 'fixture@example.invalid',
    displayName: '验收夹具',
    createdAt: null,
  }
  auth.restored = true
})

describe('FloatingAgentHost pure chat shell (unified-settings-chat)', () => {
  it('shows no settings entry, source/budget/status labels, or quick starters', () => {
    const { wrapper } = mountHost()
    expect(wrapper.find('[data-testid="toggle-settings-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="official-api-settings"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="runtime-source-banner"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="runtime-source-settings"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="quick-starter-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="reconnecting-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="stream-fatal-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="end-reason-badge"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('运行来源待核验')
    expect(wrapper.text()).not.toContain('本地保守计价')
    expect(wrapper.text()).not.toContain('调用次数')
    expect(wrapper.text()).toContain('既有对话应保持')
  })

  it('keeps conversation and does not reinitialize when closed and reopened', async () => {
    const { wrapper, store } = mountHost()
    const init = vi.spyOn(store, 'initSession')
    store.closePanel(); await flushPromises()
    store.openPanel(); await flushPromises()
    expect(init).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="floating-agent-panel"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('既有对话应保持')
  })

  it('uses a composer textarea with Enter send and Shift+Enter newline', async () => {
    const { wrapper, store } = mountHost()
    const send = vi.spyOn(store, 'sendUserMessage')
    const composer = wrapper.get('[data-testid="chat-composer"]')
    expect(composer.element.tagName).toBe('TEXTAREA')
    await composer.setValue('第一行')
    await composer.trigger('keydown.shift.enter')
    expect(send).not.toHaveBeenCalled()
    await composer.setValue('发送内容')
    await composer.trigger('keydown.enter')
    expect(send).toHaveBeenCalledWith('发送内容')
  })

  it('does not send during IME composition', async () => {
    const { wrapper, store } = mountHost()
    const send = vi.spyOn(store, 'sendUserMessage')
    const composer = wrapper.get('[data-testid="chat-composer"]')
    await composer.setValue('中文输入中')
    const event = new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true })
    composer.element.dispatchEvent(event)
    await flushPromises()
    expect(event.defaultPrevented).toBe(false)
    expect(send).not.toHaveBeenCalled()
  })

  it('replaces the send control with stop in place while generating', async () => {
    const { wrapper, store } = mountHost()
    store.applyEvent({ eventId: 'e-run', sequence: 1, type: 'TURN_STARTED' })
    await flushPromises()
    expect(wrapper.find('[data-testid="chat-send-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="chat-stop-btn"]').exists()).toBe(true)
    const stop = vi.spyOn(store, 'requestStop')
    await wrapper.get('[data-testid="chat-stop-btn"]').trigger('click')
    expect(stop).toHaveBeenCalled()
    expect(store.stopRequested).toBe(true)
  })

  it('distinguishes connection open failure from in-flight reply failure', async () => {
    const { wrapper, store } = mountHost()
    store.messages.length = 0
    store.lastError = 'Connection refused at http://127.0.0.1:8100'
    await flushPromises()
    expect(wrapper.get('[data-testid="chat-error-line"]').text()).toContain('无法连接到 Agent 服务')
    expect(wrapper.get('[data-testid="chat-error-line"]').text()).not.toContain('这次回复没有成功')

    store.messages.push({ role: 'user', content: '问题' })
    store.lastError = '500 Server error'
    await flushPromises()
    expect(wrapper.get('[data-testid="chat-error-line"]').text()).toContain('这次回复没有成功')
  })

  it('renders a readable retry/guide error in the conversation without technical secrets', async () => {
    const { wrapper, store } = mountHost()
    store.lastError = 'UNAUTHORIZED: sk-synthetic-secret-token leaked'.slice(0, 8)
    store.lastError = '连接失败：后端暂时不可用（token=synthetic-secret-abc）'
    await flushPromises()
    const error = wrapper.get('[data-testid="chat-error-line"]')
    expect(error.text()).toContain('失败')
    expect(error.text()).not.toContain('synthetic-secret-abc')
    expect(wrapper.find('[data-testid="chat-retry-btn"]').exists()).toBe(true)
  })
})

describe('Unified settings entry (unified-settings-chat)', () => {
  beforeEach(() => {
    vi.spyOn(http, 'get').mockImplementation(async path => {
      if (path === '/api/assistant/automation-rules') return { data: [] }
      if (path === '/api/assistant/automation-settings') return { data: { paused: false, updatedAt: '' } }
      if (path === '/api/user-settings') return { data: null }
      if (path === '/api/ai-models/providers') return { data: {
        activeProviderId: null,
        providers: [],
        effectiveSource: 'GLOBAL_DEFAULT',
        globalDefault: { configured: true, name: '系统网关', model: '默认模型' },
      } }
      throw new Error(`Unexpected GET ${path}`)
    })
  })

  it('renders learning, AI/connection and automation as tabs of one page', async () => {
    const wrapper = mount(UnifiedSettingsView, { global: { plugins: [router] } })
    expect(wrapper.find('[data-testid="settings-section-learning"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="settings-section-ai"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('进入合成演示工作台')

    const tabs = wrapper.findAll('.settings-tab')
    expect(tabs.map(t => t.text())).toEqual(['学习偏好', 'AI 与连接', '自动化'])
    await tabs[1]!.trigger('click')
    expect(wrapper.find('[data-testid="settings-section-ai"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="settings-section-learning"]').exists()).toBe(false)

    await wrapper.findAll('.settings-tab')[2]!.trigger('click')
    expect(wrapper.find('[data-testid="settings-section-automation"]').exists()).toBe(true)
    await flushPromises()
    wrapper.unmount()
  })

  it('legacy /settings/ai uses the real app router to reach the unified AI section', async () => {
    // 用真实 app router 验证兼容跳转，不在测试里自建 redirect 自证
    await actualRouter.push('/settings/ai')
    await actualRouter.isReady()
    expect(actualRouter.currentRoute.value.path).toBe('/settings')
    expect(actualRouter.currentRoute.value.query.section).toBe('ai')
  })

  it('keeps pairing credentials and chat when leaving the AI settings section', async () => {
    const store = useFloatingAgentStore()
    store.messages.push({ role: 'user', content: 'keep-existing-conversation' })
    store.sessionId = 'retained-fixture-session'
    store.runtimeMode = 'deepseek-official'
    installPairedAuthorization(defaultBaseUrl(), 'synthetic-grant-only', Date.now() + 60000)
    await actualRouter.push('/settings?section=ai')
    const wrapper = mount(UnifiedSettingsView, { global: { plugins: [actualRouter] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="settings-section-ai"]').exists()).toBe(true)
    wrapper.unmount()
    await flushPromises()
    // 离开设置不得清凭据、不得丢会话
    expect(hasTrialAuthorization(defaultBaseUrl())).toBe(true)
    expect(store.sessionId).toBe('retained-fixture-session')
    expect(store.messages[0]!.content).toBe('keep-existing-conversation')
    forgetTrialAuthorization(defaultBaseUrl())
  })

  it('renders the personal Java model settings for authenticated learners', async () => {
    await actualRouter.push('/settings?section=ai')
    const wrapper = mount(UnifiedSettingsView, { global: { plugins: [actualRouter] } })
    await vi.waitFor(() => {
      expect(wrapper.get('[data-testid="agent-connection"]').text()).toContain('系统网关 · 默认模型')
    })
    expect(http.get).toHaveBeenCalledWith('/api/ai-models/providers')
    wrapper.unmount()
  })
})
