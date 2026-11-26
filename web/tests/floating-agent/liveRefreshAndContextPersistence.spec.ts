import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as client from '@/modules/floating-agent/floatingAgentClient'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'
import FloatingAgentHost from '@/modules/floating-agent/FloatingAgentHost.vue'
import SettingsView from '@/modules/settings/SettingsView.vue'
import { settingsApi } from '@/services/current/dashboard'
import { assistantApi } from '@/services/current/assistant'

describe('live refresh & agent context persistence across reloads', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    sessionStorage.clear()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    sessionStorage.clear()
    vi.restoreAllMocks()
  })

  it('SettingsView silently refreshes learning settings and automation rules on studypilot:business-data-changed and ignores navigation.resolve', async () => {
    let limit = 120
    let paused = false
    const getSpy = vi.spyOn(settingsApi, 'get').mockImplementation(async () => ({
      timeZone: 'Asia/Shanghai',
      dailyStudyLimitMinutes: limit,
      weekendPreference: 'MORE',
      defaultPrivacyLevel: 'NORMAL',
      weeklyAvailability: [],
    }))
    const rulesSpy = vi.spyOn(assistantApi, 'listAutomationRules').mockResolvedValue([])
    const autoSettingsSpy = vi.spyOn(assistantApi, 'getAutomationSettings').mockImplementation(async () => ({
      paused,
      rulesCount: 0,
      updatedAt: '2026-11-25T00:00:00Z',
    }))

    const wrapper = mount(SettingsView, {
      global: {
        stubs: {
          RouterLink: defineComponent({ template: '<a><slot /></a>' }),
          ErrorState: defineComponent({ template: '<div />' }),
          LoadingBlock: defineComponent({ template: '<div />' }),
        },
      },
    })

    await vi.waitFor(() => {
      expect(getSpy).toHaveBeenCalledTimes(1)
      expect(wrapper.find('input[type="number"]').exists()).toBe(true)
    })

    const limitInput = wrapper.find('input[type="number"]').element as HTMLInputElement
    expect(limitInput.value).toBe('120')

    // navigation.resolve must NOT trigger redundant reload
    window.dispatchEvent(new CustomEvent('studypilot:business-data-changed', {
      detail: { toolName: 'navigation.resolve', data: { routeKey: 'TODAY' } },
    }))
    await Promise.resolve()
    expect(getSpy).toHaveBeenCalledTimes(1)

    // business mutation triggers silent in-place refresh without hiding the form
    limit = 90
    paused = true
    window.dispatchEvent(new CustomEvent('studypilot:business-data-changed', {
      detail: { toolName: 'settings.learning.update' },
    }))

    await vi.waitFor(() => {
      expect(getSpy).toHaveBeenCalledTimes(2)
      expect((wrapper.find('input[type="number"]').element as HTMLInputElement).value).toBe('90')
    })
    expect(rulesSpy).toHaveBeenCalledTimes(2)
    expect(autoSettingsSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="automation-master-toggle"]').text()).toContain('恢复全部自动化')
    wrapper.unmount()
  })

  it('does not re-dispatch historical business-mutation/navigation events during replayHistoryWithUserMessages', async () => {
    const base = 'http://localhost:8100/agent/v1'
    vi.spyOn(client, 'hasTrialAuthorization').mockReturnValue(true)
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({
      configured: true,
      owner: 'owner-a',
      provider: 'deepseek-official',
      model: 'deepseek-flash',
      accessMode: 'local-direct',
    })
    vi.spyOn(client, 'openEventStream').mockReturnValue({ close: vi.fn() })
    vi.spyOn(client, 'getSessionData').mockImplementation(async (_base, sid, resource) => {
      if (resource === 'snapshot') {
        return {
          sessionId: sid,
          configVersion: 'cfg-m1-official-01',
          mode: 'deepseek-official',
          owner: 'owner-a',
          status: 'READY',
          userMessages: [{ messageId: 'm1', content: '打开今日任务页', afterSequence: 0 }],
        }
      }
      return {
        events: [
          {
            eventId: 'evt-nav-replay',
            sequence: 2,
            type: 'PROGRESS',
            payload: {
              stage: 'business-mutation',
              toolName: 'navigation.resolve',
              data: { routeKey: 'TODAY', params: {} },
            },
          },
          {
            eventId: 'evt-msg-1',
            sequence: 3,
            type: 'ASSISTANT_MESSAGE',
            payload: { content: '已为你打开今日任务页。' },
          },
          {
            eventId: 'evt-end-1',
            sequence: 4,
            type: 'TURN_FINISHED',
            payload: { endReason: 'COMPLETED' },
          },
        ],
      }
    })

    sessionStorage.setItem(
      `studypilot.m1.floatingSession.v2:${encodeURIComponent(base)}`,
      JSON.stringify({
        mode: 'deepseek-official',
        baseUrl: base,
        owner: 'owner-a',
        sessionId: 'sess-prev-1',
        configVersion: 'cfg-m1-official-01',
      }),
    )

    const dispatched: Array<{ toolName?: string }> = []
    const listener = (ev: Event) => {
      dispatched.push((ev as CustomEvent<{ toolName?: string }>).detail ?? {})
    }
    window.addEventListener('studypilot:business-data-changed', listener)

    try {
      const store = useFloatingAgentStore()
      await store.initSession(base)
      expect(store.sessionId).toBe('sess-prev-1')
      expect(store.messages.map((m) => m.content)).toEqual([
        '打开今日任务页',
        '已为你打开今日任务页。',
      ])
      expect(dispatched).toHaveLength(0)

      // Live event after replay DOES dispatch
      store.applyEvent({
        eventId: 'evt-live-mut',
        sequence: 5,
        type: 'PROGRESS',
        payload: {
          stage: 'business-mutation',
          toolName: 'settings.learning.update',
          data: { dailyStudyLimitMinutes: 90 },
        },
      })
      expect(dispatched).toEqual([{
        toolName: 'settings.learning.update',
        data: { dailyStudyLimitMinutes: 90 },
      }])
    } finally {
      window.removeEventListener('studypilot:business-data-changed', listener)
    }
  })

  it('auto-restores open panel and retained session on mount after page refresh, and clears open flag on close', async () => {
    const base = client.defaultBaseUrl()
    vi.spyOn(client, 'hasTrialAuthorization').mockReturnValue(true)
    vi.spyOn(client, 'getKeyStatus').mockResolvedValue({
      configured: true,
      owner: 'owner-a',
      provider: 'deepseek-official',
      model: 'deepseek-flash',
      accessMode: 'local-direct',
    })
    const streamSpy = vi.spyOn(client, 'openEventStream').mockReturnValue({ close: vi.fn() })
    vi.spyOn(client, 'getSessionData').mockImplementation(async (_base, sid, resource) => {
      if (resource === 'snapshot') {
        return {
          sessionId: sid,
          configVersion: 'cfg-m1-official-01',
          mode: 'deepseek-official',
          owner: 'owner-a',
          status: 'READY',
          userMessages: [{ messageId: 'm1', content: '上一句上下文', afterSequence: 0 }],
        }
      }
      return {
        events: [
          { eventId: 'e1', sequence: 2, type: 'ASSISTANT_MESSAGE', payload: { content: '恢复后的上下文' } },
          { eventId: 'e2', sequence: 3, type: 'TURN_FINISHED', payload: { endReason: 'COMPLETED' } },
        ],
      }
    })

    sessionStorage.setItem('studypilot.m1.floatingPanelOpen', '1')
    sessionStorage.setItem(
      `studypilot.m1.floatingSession.v2:${encodeURIComponent(base)}`,
      JSON.stringify({
        mode: 'deepseek-official',
        baseUrl: base,
        owner: 'owner-a',
        sessionId: 'sess-retained-1',
        configVersion: 'cfg-m1-official-01',
      }),
    )

    const wrapper = mount(FloatingAgentHost, {
      global: {
        stubs: {
          RouterLink: defineComponent({ template: '<a><slot /></a>' }),
          AiMarkdownMessage: defineComponent({ props: ['content'], template: '<div>{{ content }}</div>' }),
        },
      },
    })

    const store = useFloatingAgentStore()
    await vi.waitFor(() => {
      expect(store.open).toBe(true)
      expect(store.sessionId).toBe('sess-retained-1')
      expect(store.messages.map((m) => m.content)).toEqual(['上一句上下文', '恢复后的上下文'])
    })
    expect(streamSpy).toHaveBeenCalledWith(expect.objectContaining({ initialFrom: 3 }))

    store.closePanel()
    expect(sessionStorage.getItem('studypilot.m1.floatingPanelOpen')).toBeNull()
    wrapper.unmount()
  })
})
