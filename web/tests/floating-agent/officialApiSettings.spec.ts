import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

describe('OfficialApiSettings Component', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('renders mode switch options and switches mode in store', async () => {
    const store = useFloatingAgentStore()
    expect(store.runtimeMode).toBe('offline-mock')

    const wrapper = mount(OfficialApiSettings)
    expect(wrapper.text()).toContain('离线 Mock 演示')
    expect(wrapper.text()).toContain('DeepSeek 官方 API')

    // Switch to official mode
    const officialRadio = wrapper.find('input[value="deepseek-official"]')
    await officialRadio.setValue()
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

    expect(submitSpy).toHaveBeenCalledWith(expect.any(String), 'offline-demo', 'sk-test-ephemeral-12345678901234')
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

    expect(clearSpy).toHaveBeenCalledWith(expect.any(String), 'offline-demo')
  })
})
