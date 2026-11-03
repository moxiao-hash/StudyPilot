import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

describe('OfficialApiSettings Component (local-direct)', () => {
  const wrappers: ReturnType<typeof mount>[] = []
  const mountSettings = () => {
    const wrapper = mount(OfficialApiSettings)
    wrappers.push(wrapper)
    return wrapper
  }
  afterEach(() => {
    wrappers.splice(0).forEach(wrapper => wrapper.unmount())
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    client.forgetTrialAuthorization(client.defaultBaseUrl())
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash', accessMode: 'local-direct' })
  })

  it('shows direct connection badge without pairing or manual token inputs', async () => {
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.find('[data-testid="direct-mode-badge"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="local-pair-start-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="trial-token-input"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="trial-recheck-btn"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('比较码')
  })

  it('still shows the manual recheck button in legacy (non-direct) mode', async () => {
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: false, owner: 'legacy-owner', provider: 'deepseek-official', model: 'deepseek-flash' })
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.find('[data-testid="direct-mode-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="trial-recheck-btn"]').exists()).toBe(true)
  })

  it('opens real model key configuration without a control token or Bearer header', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash', accessMode: 'local-direct' }), { headers: { 'Content-Type': 'application/json' } }),
    )
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.find('[data-testid="api-key-input"]').exists()).toBe(true)
    expect(fetchSpy.mock.calls.every(([url]) => String(url).endsWith('/settings/key'))).toBe(true)
    expect(fetchSpy.mock.calls.every(([, init]) => !new Headers((init as RequestInit | undefined)?.headers).has('Authorization'))).toBe(true)
  })

  it('keeps key entry accessible across blur and return to the page', async () => {
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.find('[data-testid="api-key-input"]').exists()).toBe(true)
    window.dispatchEvent(new Event('blur'))
    await flushPromises()
    expect(wrapper.find('[data-testid="api-key-input"]').exists()).toBe(true)
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(wrapper.find('[data-testid="api-key-input"]').exists()).toBe(true)
  })

  it('rechecks on tab resume and removes lifecycle listeners when closed (keeps connection)', async () => {
    const wrapper = mountSettings()
    await flushPromises()
    let visibility: DocumentVisibilityState = 'visible'
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
    visibility = 'hidden'
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    visibility = 'visible'
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(wrapper.find('[data-testid="api-key-input"]').exists()).toBe(true)
    wrapper.unmount()
    const calls = vi.mocked(client.getKeyStatus).mock.calls.length
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    // 离开设置仅移除监听，不强行清空连接与核验
    expect(client.getKeyStatus).toHaveBeenCalledTimes(calls)
  })

  it('renders mode switch options and switches mode in store without token gating', async () => {
    const store = useFloatingAgentStore()
    expect(store.runtimeMode).toBe('offline-mock')
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.text()).toContain('离线 Mock 演示')
    expect(wrapper.text()).toContain('官方接口试用配置')
    const officialRadio = wrapper.find('input[value="deepseek-official"]')
    expect(officialRadio.attributes('disabled')).toBeUndefined()
    await officialRadio.setValue()
    await flushPromises()
    expect(store.runtimeMode).toBe('deepseek-official')
  })

  it('displays API key input when not configured and clears input upon submission without leaking', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = false
    const submitSpy = vi.spyOn(client, 'submitKey').mockResolvedValue(undefined)
    const getStatusSpy = vi.spyOn(client, 'getKeyStatus').mockResolvedValue({
      configured: false,
      provider: 'deepseek-official',
      model: 'deepseek-flash',
      budget: { totalBudgetCny: 5.0, spentCny: 0.05, remainingCny: 4.95, dispatches: 1 },
    })
    const wrapper = mountSettings()
    await flushPromises()
    const input = wrapper.find<HTMLInputElement>('input[data-testid="api-key-input"]')
    expect(input.exists()).toBe(true)
    await input.setValue('sk-test-ephemeral-12345678901234')
    const submitBtn = wrapper.find('button[data-testid="api-key-submit-btn"]')
    await submitBtn.trigger('click')
    expect(submitSpy).toHaveBeenCalledWith(expect.any(String), 'sk-test-ephemeral-12345678901234')
    expect(getStatusSpy).toHaveBeenCalled()
    expect((input.element as HTMLInputElement).value).toBe('')
    expect((store as any).apiKey).toBeUndefined()
  })

  it('displays configured badge and supports revoking key', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = true
    store.budgetInfo = { totalBudgetCny: 5.0, spentCny: 0.12, remainingCny: 4.88, dispatches: 2 }
    const clearSpy = vi.spyOn(client, 'clearKey').mockResolvedValue(undefined)
    const wrapper = mountSettings()
    expect(wrapper.find('[data-testid="api-key-configured-badge"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('5.00')
    expect(wrapper.text()).toContain('0.12')
    expect(wrapper.text()).toContain('4.88')
    expect(wrapper.text()).toContain('2')
    const clearBtn = wrapper.find('button[data-testid="api-key-clear-btn"]')
    expect(clearBtn.exists()).toBe(true)
    await clearBtn.trigger('click')
    expect(clearSpy).toHaveBeenCalledWith(expect.any(String))
  })
})
