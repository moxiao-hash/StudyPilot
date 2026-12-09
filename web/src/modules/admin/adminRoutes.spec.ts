import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import router from '@/app/router'
import LoginView from '@/modules/auth/LoginView.vue'
import { clearAccessToken } from '@/services/http'
import { authApi } from '@/services/current/auth'
import { useAuthStore } from '@/stores/auth'
import type { User } from '@/types/api'

const account: User = { id: 'test-user', email: 'admin', displayName: '测试账号', createdAt: null }

beforeEach(() => {
  sessionStorage.clear()
  setActivePinia(createPinia())
  useAuthStore().restored = true
})

afterEach(() => {
  clearAccessToken()
  vi.restoreAllMocks()
  sessionStorage.clear()
})

describe('管理后台路由与登录', () => {
  it.each(['USER', undefined] as const)('将角色 %s 的会话重定向到学习工作台', async role => {
    const auth = useAuthStore()
    auth.user = { ...account, role }
    auth.accessToken = 'test-session'
    await router.push('/admin/users')
    expect(router.currentRoute.value.path).toBe('/dashboard')
  })

  it('保存未登录用户访问的管理地址', async () => {
    await router.push('/admin/roadmaps')
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/admin/roadmaps')
  })

  it('将公开注册地址重定向到登录页', async () => {
    await router.push('/register')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.redirectedFrom?.path).toBe('/register')
  })

  it('在登录页提示联系管理员创建账号', async () => {
    await router.push('/login')
    const wrapper = mount(LoginView, { global: { plugins: [router] } })
    try {
      expect(wrapper.find('a[href="/register"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('当前已关闭公开注册，如需账号请联系管理员创建。')
    } finally {
      wrapper.unmount()
    }
  })

  it('切换密码可见性时保留密码且不提交表单', async () => {
    await router.push('/login')
    const wrapper = mount(LoginView, { attachTo: document.body, global: { plugins: [router] } })
    try {
      const form = wrapper.get('form')
      const submit = vi.fn()
      form.element.addEventListener('submit', submit)
      const password = wrapper.get<HTMLInputElement>('#password')
      const toggle = wrapper.get('[data-testid="toggle-password"]')
      await wrapper.get('#email').setValue('admin')
      await password.setValue('example-password')
      expect(password.attributes('type')).toBe('password')
      expect(toggle.attributes('aria-label')).toBe('显示密码')
      expect(toggle.attributes('aria-pressed')).toBe('false')
      expect(toggle.attributes('type')).toBe('button')

      await toggle.trigger('click')
      expect(password.attributes('type')).toBe('text')
      expect(toggle.attributes('aria-label')).toBe('隐藏密码')
      expect(toggle.attributes('aria-pressed')).toBe('true')

      await toggle.trigger('click')
      expect(password.attributes('type')).toBe('password')
      expect(toggle.attributes('aria-pressed')).toBe('false')
      expect(password.element.value).toBe('example-password')
      expect(submit).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    [undefined, 'ADMIN', '/admin/ai-models'],
    ['/admin/users', 'ADMIN', '/admin/users'],
    ['https://outside.example.invalid', 'ADMIN', '/admin/ai-models'],
    ['//outside.example.invalid', 'ADMIN', '/admin/ai-models'],
    ['/\\outside.example.invalid', 'ADMIN', '/admin/ai-models'],
    ['/login?expired=1', 'ADMIN', '/admin/ai-models'],
    ['/register/', 'ADMIN', '/admin/ai-models'],
    ['/dash/../login', 'ADMIN', '/admin/ai-models'],
    ['//outside.example.invalid', 'USER', '/dashboard'],
  ] as const)('登录回跳 %s（%s）进入 %s', async (redirect, role, destination) => {
    const login = vi.spyOn(authApi, 'login').mockResolvedValue({
      user: { ...account, role }, accessToken: 'fixture-auth', tokenType: 'Bearer', expiresAt: '',
    })
    await router.push({ name: 'login', query: { redirect } })
    const wrapper = mount(LoginView, { global: { plugins: [router] } })
    await wrapper.get('input[type="text"]').setValue('admin')
    await wrapper.get('input[type="password"]').setValue('example-password')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe(destination))
    expect(login).toHaveBeenCalledWith({ email: 'admin', password: 'example-password' })
    wrapper.unmount()
  })
})
