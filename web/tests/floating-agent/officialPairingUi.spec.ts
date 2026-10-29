import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import * as client from '@/modules/floating-agent/floatingAgentClient'
import { LocalPairingServerFixture } from './fixtures/localPairingServerFixture'

describe('OfficialApiSettings Pairing UI Flow', () => {
  let server: LocalPairingServerFixture
  const wrappers: ReturnType<typeof mount>[] = []

  const mountSettings = () => {
    const wrapper = mount(OfficialApiSettings)
    wrappers.push(wrapper)
    return wrapper
  }

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    client.forgetTrialAuthorization(client.defaultBaseUrl())
    server = new LocalPairingServerFixture({
      owner: 'dev-bob',
      instanceId: 'inst-ui-01',
      origin: 'http://localhost:5173',
      host: 'localhost:8100',
    })

    if (typeof window !== 'undefined') {
      Object.defineProperty(window, 'location', {
        value: { origin: 'http://localhost:5173' },
        writable: true,
        configurable: true,
      })
      if (!window.crypto?.subtle && globalThis.crypto?.subtle) {
        Object.defineProperty(window, 'crypto', {
          value: globalThis.crypto,
          configurable: true,
        })
      }
    }

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const res = await server.handleFetch(url, init)
      if (res) return res
      if (url.includes('/settings/key')) {
        return new Response(JSON.stringify({
          configured: false,
          owner: 'dev-bob',
          provider: 'deepseek-official',
          model: 'deepseek-flash',
        }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      if (url.includes('/settings/logout')) {
        return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      return new Response(JSON.stringify({ error: { message: `Unhandled test route: ${url}` } }), { status: 404 })
    })
  })

  afterEach(() => {
    wrappers.splice(0).forEach(wrapper => wrapper.unmount())
    client.forgetTrialAuthorization(client.defaultBaseUrl())
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('renders primary pair button by default without showing manual token input in foreground', () => {
    const wrapper = mountSettings()
    expect(wrapper.find('[data-testid="local-pair-start-btn"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="local-pair-start-btn"]').text()).toContain('连接本机 Agent')
    expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)

    // Manual input is contained inside details
    const details = wrapper.find('[data-testid="advanced-compat-details"]')
    expect(details.exists()).toBe(true)
  })

  it('progresses from start button to pending card with compare code, then auto-approves into verified state', async () => {
    const wrapper = mountSettings()

    // Click start pair
    await wrapper.find('[data-testid="local-pair-start-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(true)
    })

    // Pending card should appear with compare code, origin and owner
    expect(wrapper.find('[data-testid="pairing-compare-code"]').text()).toMatch(/^\d{4}-\d{4}$/)
    expect(wrapper.find('[data-testid="pairing-origin"]').text()).toBe('http://localhost:5173')
    expect(wrapper.find('[data-testid="pairing-owner"]').text()).toBe('dev-bob')
    expect(wrapper.find('[data-testid="pairing-status-pending"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="pairing-cancel-btn"]').exists()).toBe(true)

    // Find the pair session created on server
    const pairId = Array.from(server.sessions.keys())[0]!
    expect(pairId).toBeTruthy()

    // Simulate CLI operator approving the request
    await server.approve(pairId)

    // Trigger or wait for next poll
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    }, { timeout: 3000 })

    expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="trial-authorized"]').text()).toContain('本次连接已核验')
    expect(client.hasTrialAuthorization(client.defaultBaseUrl())).toBe(true)
  })

  it('handles user cancellation and allows retrying', async () => {
    const wrapper = mountSettings()

    await wrapper.find('[data-testid="local-pair-start-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(true)
    })

    // Cancel pairing
    await wrapper.find('[data-testid="pairing-cancel-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-status-cancelled"]').exists()).toBe(true)
    })

    expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="local-pair-start-btn"]').text()).toContain('重新连接')
  })

  it('displays denied status when operator denies in CLI', async () => {
    const wrapper = mountSettings()

    await wrapper.find('[data-testid="local-pair-start-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(true)
    })

    const pairId = Array.from(server.sessions.keys())[0]!
    server.deny(pairId)

    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-status-denied"]').exists()).toBe(true)
    }, { timeout: 3000 })
    expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(false)
  })

  it('displays expired status when pairing expires', async () => {
    const wrapper = mountSettings()

    await wrapper.find('[data-testid="local-pair-start-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(true)
    })

    const pairId = Array.from(server.sessions.keys())[0]!
    server.expire(pairId)

    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-status-expired"]').exists()).toBe(true)
    }, { timeout: 3000 })
    expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(false)
  })

  it('supports explicit disconnect to revoke credential and return to waiting pair', async () => {
    const wrapper = mountSettings()

    await wrapper.find('[data-testid="local-pair-start-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="pairing-pending-box"]').exists()).toBe(true)
    })
    const pairId = Array.from(server.sessions.keys())[0]!
    await server.approve(pairId)

    await vi.waitFor(() => {
      expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(true)
    }, { timeout: 3000 })

    // Click disconnect button
    const disconnectBtn = wrapper.find('[data-testid="trial-disconnect-btn"]')
    expect(disconnectBtn.exists()).toBe(true)
    await disconnectBtn.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="trial-authorized"]').exists()).toBe(false)
    expect(client.hasTrialAuthorization(client.defaultBaseUrl())).toBe(false)
    expect(wrapper.find('[data-testid="local-pair-start-btn"]').exists()).toBe(true)
  })
})
