import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import actualRouter from '@/app/router'
import AppShell from '@/components/AppShell.vue'

const login = vi.hoisted(() => ({ login: vi.fn(), restore: vi.fn(), register: vi.fn() }))

vi.mock('@/stores/auth', async () => {
  const actual = await vi.importActual<any>('@/stores/auth')
  return {
    ...actual,
    useAuthStore: () => ({
      ...actual.useAuthStore(),
      login: login.login,
      restore: login.restore,
      register: login.register,
      isAuthenticated: true,
      restored: true,
      user: { id: 'fixture', email: 'fixture@example.invalid', displayName: '夹具', createdAt: null },
      isDevSynthetic: false,
    }),
  }
})

beforeEach(async () => {
  setActivePinia(createPinia())
  login.restore.mockResolvedValue(undefined)
  await actualRouter.replace('/dashboard')
})

describe('Remove legacy AI assistant entries and rename category to 系统监测', () => {
  it('sidebar renames AI 助手 to 系统监测 and removes legacy AI assistant entries', () => {
    const wrapper = mount(AppShell, {
      global: {
        plugins: [actualRouter],
        stubs: { RouterView: true },
      },
    })

    const groupTitles = wrapper.findAll('.nav-group-title').map((g) => g.text())
    expect(groupTitles).toEqual(['总览', '学习', '系统监测'])
    expect(groupTitles).not.toContain('AI 助手')

    const labels = wrapper.findAll('.sidebar a.nav-item').map((l) => l.text())
    expect(labels).not.toContain('知识问答')
    expect(labels).not.toContain('对话生成计划')
    expect(labels).not.toContain('任务 Agent')
    expect(labels.some((label) => label.includes('执行与审计'))).toBe(true)
    expect(labels.some((label) => label.includes('运行健康'))).toBe(true)

    expect(wrapper.find('a[href="/knowledge"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/agent/plan"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/agent/tasks"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/activity"]').exists()).toBe(true)
    expect(wrapper.find('a[href="/assistant/health"]').exists()).toBe(true)
  })

  it('redirects legacy paths to dashboard while keeping named routes for compatibility', async () => {
    const legacyPaths = ['/knowledge', '/agent/plan', '/agent/tasks']
    for (const path of legacyPaths) {
      await actualRouter.push(path)
      await actualRouter.isReady()
      expect(actualRouter.currentRoute.value.path).toBe('/dashboard')
      expect(actualRouter.currentRoute.value.name).toBe('dashboard')
    }

    const namedRoutes = actualRouter.getRoutes().filter((r) => typeof r.name === 'string')
    for (const routeName of ['knowledge', 'agent-plan', 'agent-tasks']) {
      const legacy = namedRoutes.find((r) => r.name === routeName)
      expect(legacy).toBeDefined()
      expect(legacy?.redirect).toBeDefined()
      expect(legacy?.components).toBeUndefined()
    }
  })

  it('aligns assistant-health route meta title to 运行健康', () => {
    const healthRoute = actualRouter.getRoutes().find((r) => r.name === 'assistant-health')
    expect(healthRoute?.meta?.title).toBe('运行健康')
  })
})
