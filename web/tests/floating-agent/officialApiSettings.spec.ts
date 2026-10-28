import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

describe('OfficialApiSettings Component', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    client.forgetTrialAuthorization(client.defaultBaseUrl())
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash' })
  })

  it('renders mode switch options and switches mode in store', async () => {
    const store = useFloatingAgentStore()
    expect(store.runtimeMode).toBe('offline-mock')

    const wrapper = mount(OfficialApiSettings)
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ configured: false, owner: 'test-owner', provider: 'deepseek-official', model: 'deepseek-flash' })))
    expect(wrapper.text()).toContain('离线 Mock 演示')
    expect(wrapper.text()).toContain('DeepSeek 官方 API')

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

    const wrapper = mount(OfficialApiSettings)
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

    const wrapper = mount(OfficialApiSettings)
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
