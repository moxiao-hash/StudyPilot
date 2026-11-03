import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import actualRouter from '@/app/router'
import AppShell from '@/components/AppShell.vue'
import LoginView from '@/modules/auth/LoginView.vue'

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
  login.login.mockResolvedValue(undefined)
  login.restore.mockResolvedValue(undefined)
  await actualRouter.replace('/dashboard')
})

describe('Remove Agent home entry and default to dashboard', () => {
  it('root path redirects to the dashboard workbench instead of the Agent home', async () => {
    await actualRouter.push('/')
    await actualRouter.isReady()
    expect(actualRouter.currentRoute.value.path).toBe('/dashboard')
    expect(actualRouter.currentRoute.value.name).toBe('dashboard')
  })

  it('keeps a legacy named assistant route as a compatibility redirect to workbench', async () => {
    const namedRoutes = actualRouter.getRoutes().filter((r) => typeof r.name === 'string')
    expect(namedRoutes.map((r) => r.name)).toContain('assistant')

    const legacy = namedRoutes.find((r) => r.name === 'assistant')
    // 旧引用仍可用，但不再渲染 Agent 首页
    expect(legacy?.redirect).toBeDefined()
    expect(legacy?.components).toBeUndefined()
  })

  it('sidebar has no Agent home link and dashboard is reachable as default entry', () => {
    const wrapper = mount(AppShell, {
      global: { plugins: [actualRouter] },
    })
    const labels = wrapper.findAll('.sidebar a.nav-item').map((l) => l.text())
    expect(labels).not.toContain('Agent 首页')
    expect(wrapper.find('a[href="/"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/dashboard"]').exists()).toBe(true)
    expect(wrapper.find('a[href="/settings"]').exists()).toBe(true)
  })

  it('login without explicit redirect goes to the dashboard workbench', async () => {
    const testRouter = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
        { path: '/dashboard', name: 'dashboard', component: { template: '<div>dashboard</div>' } },
        { path: '/', redirect: { name: 'dashboard' } },
        { path: '/:pathMatch(.*)*', name: 'not-found', component: { template: '<div>404</div>' }, meta: { public: true } },
      ],
    })
    await testRouter.push('/login')
    await testRouter.isReady()
    const wrapper = mount(LoginView, { global: { plugins: [testRouter] } })
    await wrapper.get('input#email').setValue('fixture@example.invalid')
    await wrapper.get('input#password').setValue('secret123')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(testRouter.currentRoute.value.path).toBe('/dashboard'))
    expect(login.login).toHaveBeenCalled()
  })

  it('login still honors an explicit redirect query', async () => {
    const testRouter = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
        { path: '/roadmap', name: 'roadmap', component: { template: '<div>roadmap</div>' } },
        { path: '/:pathMatch(.*)*', name: 'not-found', component: { template: '<div>404</div>' }, meta: { public: true } },
      ],
    })
    await testRouter.push('/login?redirect=/roadmap')
    await testRouter.isReady()
    const wrapper = mount(LoginView, { global: { plugins: [testRouter] } })
    await wrapper.get('input#email').setValue('fixture@example.invalid')
    await wrapper.get('input#password').setValue('secret123')
    await wrapper.get('form').trigger('submit')
    await vi.waitFor(() => expect(testRouter.currentRoute.value.path).toBe('/roadmap'))
  })
})
