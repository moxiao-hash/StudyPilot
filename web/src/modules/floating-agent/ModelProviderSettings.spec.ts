import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import ModelProviderSettings from './ModelProviderSettings.vue'
import {
  deleteModelProvider,
  listModelProviders,
  type ModelProviderProfile,
} from './floatingAgentClient'

vi.mock('./floatingAgentClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./floatingAgentClient')>()
  return {
    ...actual,
    listModelProviders: vi.fn(),
    deleteModelProvider: vi.fn(),
    saveModelProvider: vi.fn(),
    activateModelProvider: vi.fn(),
    fetchRemoteModelsDirect: vi.fn(),
  }
})

describe('ModelProviderSettings', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('enters creation mode without DeepSeek preset bar when provider list is empty', async () => {
    vi.mocked(listModelProviders).mockResolvedValue({
      activeProviderId: '',
      providers: [],
      accessMode: 'local-direct',
    })

    const wrapper = mount(ModelProviderSettings, {
      global: { plugins: [createPinia()] },
    })
    await flushPromises()

    expect(wrapper.text()).not.toContain('DeepSeek 官方')
    expect(wrapper.find('[data-testid="provider-presets"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="add-provider-btn"]').classes()).toContain('selected')
    expect(wrapper.find('[data-testid="delete-provider-btn"]').exists()).toBe(false)
  })

  it('allows deleting even the last custom provider from the pill delete button', async () => {
    const customProvider: ModelProviderProfile = {
      id: 'provider-magpie',
      name: 'magpie',
      baseUrl: 'https://mag.moxiao.xyz/v1',
      activeModel: 'group/mix-plus',
      models: [
        { id: 'group/mix-plus', reasoningEffort: 'low', contextWindow: 128000, maxTokens: 4096 },
      ],
      keyConfigured: false,
      keyMask: null,
    }

    vi.mocked(listModelProviders).mockResolvedValue({
      activeProviderId: customProvider.id,
      providers: [customProvider],
      accessMode: 'local-direct',
    })
    vi.mocked(deleteModelProvider).mockResolvedValue({
      activeProviderId: '',
      providers: [],
    })
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)

    const wrapper = mount(ModelProviderSettings, {
      global: { plugins: [createPinia()] },
    })
    await flushPromises()

    const pillDeleteBtn = wrapper.find(`[data-testid="delete-provider-pill-${customProvider.id}"]`)
    const formDeleteBtn = wrapper.find('[data-testid="delete-provider-btn"]')
    expect(pillDeleteBtn.exists()).toBe(true)
    expect(formDeleteBtn.exists()).toBe(true)

    await pillDeleteBtn.trigger('click')
    await flushPromises()

    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(deleteModelProvider).toHaveBeenCalledWith(expect.any(String), customProvider.id)
    expect(wrapper.find(`[data-testid="provider-pill-${customProvider.id}"]`).exists()).toBe(false)
    expect(wrapper.find('[data-testid="add-provider-btn"]').classes()).toContain('selected')
  })
})
