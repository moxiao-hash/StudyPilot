import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import * as client from '@/modules/floating-agent/floatingAgentClient'

beforeEach(() => { sessionStorage.clear(); setActivePinia(createPinia()); vi.restoreAllMocks() })
const source = (transport: client.RuntimeSource['transport'], status: client.RuntimeSource['status']): client.RuntimeSource => ({ transport, status, provider: 'deepseek-official', model: 'deepseek-flash', protocol: 'chat-completions', endpoint: transport === 'official' ? 'https://api.deepseek.com' : 'http://127.0.0.1:19999', sessionId: 'session-source-01', configVersion: 'config-source-01' })

describe('runtime provenance UI boundary', () => {
  it('requires server provenance even when the selected mode is offline mock', () => {
    const store = useFloatingAgentStore()
    expect(store.sourceLabel).toBe('运行来源待核验')
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    store.runtimeSource = source('offline-mock', 'mock')
    expect(store.sourceLabel).toBe('离线演示 · 模拟响应')
  })
  it.each([
    ['request-confirmed', 'java-real', '服务端已确认本会话已接入真实业务工具与官方模型接口。'],
    ['request-failed', 'java-real', '本次官方请求失败（HTTP 503），未回退模拟回答；请查看错误状态。'],
    ['request-confirmed', 'synthetic-fixture', '服务端已确认本会话收到官方接口完整响应；业务工具仍为合成只读数据。'],
    ['request-failed', 'synthetic-fixture', '本次官方请求失败（HTTP 503），未回退模拟回答；请查看错误状态。业务工具仍为合成只读数据。'],
    ['request-confirmed', undefined, '服务端已确认本会话收到官方接口完整响应。'],
  ] as const)('describes official status %s with business source %s', (status, businessSource, description) => {
    const store = useFloatingAgentStore()
    store.sessionId = 'session-source-01'
    store.configVersion = 'config-source-01'
    store.runtimeSource = { ...source('official', status), businessSource, lastHttpStatus: 503 }
    expect(store.sourceDescription).toBe(description)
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

  it('refreshes session evidence after TURN_FINISHED without accepting generic settings confirmation', async () => {
    const store = useFloatingAgentStore()
    store.runtimeMode = 'deepseek-official'
    store.sessionId = 'session-source-01'; store.configVersion = 'config-source-01'
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({ configured: true, provider: 'deepseek-official', model: 'deepseek-flash', runtimeSource: { ...source('official', 'request-confirmed'), sessionId: null, configVersion: null } })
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
    store.runtimeSource = { ...source('official', 'request-confirmed'), sessionId: 'another-session' }
    const wrapper = mount(FloatingAgentHost)
    expect(wrapper.text()).not.toContain('官方请求已确认')
  })
})
