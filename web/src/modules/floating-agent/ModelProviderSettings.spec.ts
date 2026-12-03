import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { clearAccessToken, http } from '@/services/http'
import { useAuthStore } from '@/stores/auth'
import type { ModelProviderProfile } from '@/services/modelProviders'
import { recycleModelWorkers } from '@/services/agentModelWorkers'
import ModelProviderSettings from './ModelProviderSettings.vue'

vi.mock('@/services/agentModelWorkers', () => ({
  recycleModelWorkers: vi.fn().mockResolvedValue(undefined),
}))

const provider: ModelProviderProfile = {
  id: 'personal-provider', name: '我的网关', baseUrl: 'https://personal.example.invalid/v1',
  activeModel: 'model-a', models: [{ id: 'model-a', reasoningEffort: 'low', contextWindow: 128000, maxTokens: 4096 }],
  keyConfigured: false, maskedKey: null, active: true, updatedAt: '',
}
const personal = { activeProviderId: provider.id, providers: [provider], effectiveSource: 'USER', globalDefault: { configured: true, name: '系统网关', model: 'model-default' } }
const system = { ...personal, activeProviderId: null, providers: [], effectiveSource: 'GLOBAL_DEFAULT' }

function render(scope?: 'global') {
  const pinia = createPinia()
  useAuthStore(pinia).applySession('fixture', '', {
    id: 'learner', email: 'learner@example.invalid', displayName: '学员', createdAt: null,
  })
  return mount(ModelProviderSettings, { props: { scope }, global: { plugins: [pinia] } })
}

afterEach(() => {
  clearAccessToken()
  sessionStorage.clear()
  vi.restoreAllMocks()
  vi.clearAllMocks()
})

describe('ModelProviderSettings', () => {
  it('shows the platform model name and ID using the authenticated Java API', async () => {
    const list = vi.spyOn(http, 'get').mockResolvedValue({ data: { ...system, globalDefault: { ...system.globalDefault, baseUrl: 'https://private.example.invalid', maskedKey: 'hidden-key' } } })
    const wrapper = render()
    await flushPromises()

    expect(list).toHaveBeenCalledWith('/api/ai-models/providers')
    expect(wrapper.text()).toContain('正在使用管理端默认模型：系统网关 · model-default')
    expect(wrapper.html()).not.toContain('private.example.invalid')
    expect(wrapper.html()).not.toContain('hidden-key')
    expect(wrapper.find('[data-testid="add-provider-btn"]').classes()).toContain('selected')
    expect(wrapper.find('[data-testid="delete-provider-btn"]').exists()).toBe(false)
  })

  it('deletes the last personal provider and requests an owner-only recycle', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ data: personal })
    const remove = vi.spyOn(http, 'delete').mockResolvedValue({ data: system })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const wrapper = render()
    await flushPromises()
    await wrapper.get(`[data-testid="delete-provider-pill-${provider.id}"]`).trigger('click')
    await flushPromises()

    expect(remove).toHaveBeenCalledWith(`/api/ai-models/providers/${provider.id}`)
    expect(recycleModelWorkers).toHaveBeenCalledWith('fixture', false)
    expect(wrapper.find(`[data-testid="provider-pill-${provider.id}"]`).exists()).toBe(false)
    expect(wrapper.find('[data-testid="add-provider-btn"]').classes()).toContain('selected')
  })

  it('falls back to the system default without deleting personal configurations', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ data: personal })
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { ...system, providers: [{ ...provider, active: false }] } })
    const wrapper = render()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '切回系统默认模型')!.trigger('click')
    await flushPromises()

    expect(post).toHaveBeenCalledWith('/api/ai-models/providers/use-default')
    expect(wrapper.text()).toContain('正在使用管理端默认模型')
    expect(wrapper.find(`[data-testid="provider-pill-${provider.id}"]`).exists()).toBe(true)
  })

  it('saves global settings and recycles all workers', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ data: { activeProviderId: provider.id, providers: [provider] } })
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { provider, activeProviderId: provider.id, providers: [provider] } })
    const wrapper = render('global')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(post).toHaveBeenCalledWith('/api/admin/ai-models/providers', expect.objectContaining({ id: provider.id, activate: true }))
    expect(recycleModelWorkers).toHaveBeenCalledWith('fixture', true)
  })

  it('fills in the canonical provider URL returned by model discovery', async () => {
    const baseUrl = 'https://provider.example.invalid'
    const canonicalUrl = `${baseUrl}/v1`
    vi.spyOn(http, 'get').mockResolvedValue({ data: system })
    vi.spyOn(http, 'post').mockResolvedValue({ data: { baseUrl: canonicalUrl, models: ['model-a'], count: 1 } })
    const wrapper = render()
    await flushPromises()

    const input = wrapper.get<HTMLInputElement>('[data-testid="provider-url-input"]')
    await input.setValue(baseUrl)
    await wrapper.get('[data-testid="fetch-models-btn"]').trigger('click')
    await flushPromises()

    expect(input.element.value).toBe(canonicalUrl)
    wrapper.unmount()
  })

  it('does not ask the server to reuse a stored Key after the provider URL changes', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ data: personal })
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { models: [], count: 0 } })
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-testid="provider-url-input"]').setValue('https://new.example.invalid')
    await wrapper.get('[data-testid="fetch-models-btn"]').trigger('click')
    await flushPromises()

    expect(post).toHaveBeenCalledWith('/api/ai-models/providers/fetch-models', {
      baseUrl: 'https://new.example.invalid', apiKey: undefined, providerId: undefined,
    })
  })
})
