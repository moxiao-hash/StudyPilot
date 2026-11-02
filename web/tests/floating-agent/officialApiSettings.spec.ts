import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

describe('OfficialApiSettings Component', () => {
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
  async function retainToken() {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ configured: false, provider: 'deepseek-official', model: 'deepseek-flash' })))
    await client.authorizeLocalTrial(client.defaultBaseUrl(), 'fake-retained-control-token')
  }

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    client.forgetTrialAuthorization(client.defaultBaseUrl())
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash' })
  })

  it('does not trust a retained token while offline and rechecks without copying it or creating a session', async () => {
    await retainToken()
    vi.mocked(client.getKeyStatus).mockRejectedValueOnce(Error('服务不可达'))
    const create = vi.spyOn(client, 'createSession')
    const resume = vi.spyOn(client, 'resumeSession')
    const prompt = vi.spyOn(client, 'sendPrompt')
    const wrapper = mountSettings()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('尚未核验')
    expect(client.hasTrialAuthorization(client.defaultBaseUrl())).toBe(true)
    expect(wrapper.find('[data-testid="trial-recheck-btn"]').exists()).toBe(true)
    await wrapper.find('[data-testid="trial-recheck-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').text()).toContain('本次连接已核验')
    expect(wrapper.find('time').attributes('datetime')).toBeTruthy()
    expect((wrapper.find('[data-testid="trial-token-input"]').element as HTMLInputElement).value).toBe('')
    expect(create).not.toHaveBeenCalled()
    expect(resume).not.toHaveBeenCalled()
    expect(prompt).not.toHaveBeenCalled()
  })

  it('invalidates on blur/offline, rechecks on focus and expires a successful check', async () => {
    await retainToken()
    vi.useFakeTimers()
    const wrapper = mountSettings()
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    window.dispatchEvent(new Event('blur'))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    vi.mocked(client.getKeyStatus).mockRejectedValueOnce(Error('服务已退出'))
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    window.dispatchEvent(new Event('offline'))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    await wrapper.find('[data-testid="trial-recheck-btn"]').trigger('click')
    await flushPromises()
    const calls = vi.mocked(client.getKeyStatus).mock.calls.length
    await vi.advanceTimersByTimeAsync(60_001)
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    expect(client.getKeyStatus).toHaveBeenCalledTimes(calls)
  })

  it('restores a saved official session only on explicit token authorization', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.restorePending = true
    const restore = vi.spyOn(store, 'initSession').mockResolvedValue()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ configured: true })))
    const wrapper = mountSettings()
    await wrapper.find('[data-testid="trial-token-input"]').setValue('fake-restore-control-token')
    await wrapper.find('[data-testid="trial-authorize-btn"]').trigger('click')
    await flushPromises()
    expect(restore).toHaveBeenCalledTimes(1)
    restore.mockClear()
    await wrapper.find('[data-testid="trial-recheck-btn"]').trigger('click')
    await flushPromises()
    expect(restore).not.toHaveBeenCalled()
  })

  it('rechecks on tab resume and removes lifecycle listeners when closed', async () => {
    await retainToken()
    let visibility: DocumentVisibilityState = 'visible'
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
    const wrapper = mountSettings()
    await flushPromises()
    visibility = 'hidden'
    document.dispatchEvent(new Event('visibilitychange'))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    visibility = 'visible'
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    wrapper.unmount()
    const calls = vi.mocked(client.getKeyStatus).mock.calls.length
    window.dispatchEvent(new Event('focus'))
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    // 离开设置仅移除监听，不强行清空既有核验与凭据（保持聊天与设置状态一致）
    expect(client.getKeyStatus).toHaveBeenCalledTimes(calls)
    expect(useFloatingAgentStore().trialConnectionVerifiedAt).not.toBeNull()
  })

  it('invalidates successful verification on settings operation errors', async () => {
    await retainToken()
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = true
    vi.mocked(client.getKeyStatus).mockResolvedValue({ configured: true, provider: 'deepseek-official', model: 'deepseek-flash' })
    vi.spyOn(client, 'clearKey').mockRejectedValue(Error('连接失败'))
    const wrapper = mountSettings()
    await flushPromises()
    await wrapper.find('[data-testid="api-key-clear-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    expect(client.hasTrialAuthorization(client.defaultBaseUrl())).toBe(true)
  })

  it('renders mode switch options and switches mode in store', async () => {
    const store = useFloatingAgentStore()
    expect(store.runtimeMode).toBe('offline-mock')

    const wrapper = mountSettings()
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash' })))
    expect(wrapper.text()).toContain('离线 Mock 演示')
    expect(wrapper.text()).toContain('官方接口试用配置')

    const officialRadio = wrapper.find('input[value="deepseek-official"]')
    expect(officialRadio.attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="trial-token-input"]').setValue('fake-local-control-token-for-unit-test')
    await wrapper.find('[data-testid="trial-authorize-btn"]').trigger('click')
    await flushPromises()
    expect((wrapper.find('[data-testid="trial-token-input"]').element as HTMLInputElement).value).toBe('')
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining('/settings/key'), expect.objectContaining({ headers: { Authorization: 'Bearer fake-local-control-token-for-unit-test' } }))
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
      configured: true,
      provider: 'deepseek-official',
      model: 'deepseek-flash',
      budget: {
        totalBudgetCny: 5.0,
        spentCny: 0.05,
        remainingCny: 4.95,
        dispatches: 1,
      },
    })

    const wrapper = mountSettings()
    const input = wrapper.find<HTMLInputElement>('input[data-testid="api-key-input"]')
    expect(input.exists()).toBe(true)

    // Type a key
    await input.setValue('sk-test-ephemeral-12345678901234')
    expect((input.element as HTMLInputElement).value).toBe('sk-test-ephemeral-12345678901234')

    // Submit key
    const submitBtn = wrapper.find('button[data-testid="api-key-submit-btn"]')
    await submitBtn.trigger('click')

    expect(submitSpy).toHaveBeenCalledWith(expect.any(String), 'sk-test-ephemeral-12345678901234')
    expect(getStatusSpy).toHaveBeenCalled()
    // Input must be wiped immediately
    expect((input.element as HTMLInputElement).value).toBe('')
    // Store must not have any key field
    expect((store as any).apiKey).toBeUndefined()
  })

  it('displays configured badge and supports revoking key', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.keyConfigured = true
    store.budgetInfo = {
      totalBudgetCny: 5.0,
      spentCny: 0.12,
      remainingCny: 4.88,
      dispatches: 2,
    }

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
