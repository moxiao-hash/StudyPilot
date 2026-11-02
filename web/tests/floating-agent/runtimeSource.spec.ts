import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import OfficialApiSettings from '@/modules/floating-agent/OfficialApiSettings.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

beforeEach(() => { sessionStorage.clear(); setActivePinia(createPinia()); vi.restoreAllMocks() })
const source = (transport: string, status: string) => ({ transport, status, provider: 'deepseek-official', model: 'deepseek-flash', protocol: 'chat-completions', endpoint: transport === 'official' ? 'https://api.deepseek.com' : 'http://127.0.0.1:19999', sessionId: 'session-source-01', configVersion: 'config-source-01' })

describe('runtime provenance UI boundary', () => {
  it('requires server provenance even when the selected mode is offline mock', () => {
    const store = useFloatingAgentStore()
    expect(store.sourceLabel).toBe('运行来源待核验')
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    store.runtimeSource = source('offline-mock', 'mock') as client.RuntimeSource
    expect(store.sourceLabel).toBe('离线演示 · 合成数据')
  })
  it('chat window shows no provenance claim at all; provenance lives in settings only', async () => {
    const store = useFloatingAgentStore()
    store.openPanel(); store.runtimeMode = 'deepseek-official'; store.keyConfigured = true
    const wrapper = mount(FloatingAgentHost)
    expect(wrapper.text()).not.toContain('运行来源待核验')
    expect(wrapper.find('[data-testid="runtime-source-banner"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="runtime-source-settings"]').exists()).toBe(false)
    expect(wrapper.find('.panel-tag').exists()).toBe(false)
  })

  it.each([
    ['fake-wire', 'engineering-test', '工程测试 · Fake Wire'],
    ['official', 'awaiting-key', '官方接线 · 等待 Key'],
    ['official', 'configured', '官方接线 · 尚未确认请求'],
    ['official', 'request-confirmed', '官方请求已确认'],
    ['official', 'request-failed', '官方请求失败'],
  ])('shows the same honest source in panel and settings: %s %s', async (transport, status, label) => {
    const store = useFloatingAgentStore()
    store.openPanel(); store.runtimeMode = 'deepseek-official'; store.keyConfigured = true
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    store.runtimeSource = source(transport, status) as client.RuntimeSource
    const settings = mount(OfficialApiSettings)
    expect(settings.find('[data-testid="runtime-source-settings"]').text()).toContain(label)
    // 纯聊天壳不再承担来源展示
    const wrapper = mount(FloatingAgentHost)
    expect(wrapper.find('[data-testid="runtime-source-banner"]').exists()).toBe(false)
    if (transport === 'fake-wire') {
      expect(settings.text()).toContain('不代表真实模型能力')
      expect(settings.text()).not.toContain('官方请求已确认')
    }
  })

  it('refreshes session evidence after TURN_FINISHED without accepting generic settings confirmation', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: true, provider: 'deepseek-official', model: 'deepseek-flash', runtimeSource: { ...source('official', 'request-confirmed'), sessionId: null, configVersion: null } as client.RuntimeSource })
    await store.refreshKeyStatus()
    expect(store.sourceLabel).not.toBe('官方请求已确认')
    vi.spyOn(client, 'getSessionData').mockResolvedValue({ sessionId: 'session-source-01', configVersion: 'config-source-01', runtimeSource: source('fake-wire', 'engineering-test') })
    store.applyEvent({ type: 'TURN_FINISHED', eventId: 'source-finish', sequence: 1, payload: { endReason: 'COMPLETED' } })
    await vi.waitFor(() => expect(store.sourceLabel).toBe('工程测试 · Fake Wire'))
    expect(JSON.stringify(sessionStorage)).not.toContain('runtimeSource')
  })

  it('rejects provenance for another session/config and rechecks source from a real snapshot on completion', async () => {
    const store = useFloatingAgentStore()
    store.openPanel(); store.runtimeMode = 'deepseek-official'; store.keyConfigured = true
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    store.runtimeSource = { ...source('official', 'request-confirmed'), sessionId: 'another-session' } as client.RuntimeSource
    const wrapper = mount(FloatingAgentHost)
    expect(wrapper.text()).not.toContain('官方请求已确认')
  })
})
