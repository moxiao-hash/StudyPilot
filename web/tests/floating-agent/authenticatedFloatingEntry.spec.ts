// M2-K3 TDD：正常 Java 登录（本地 DEV + 回环 + 已恢复认证）也应挂载本机开发悬浮窗。
// 仅验证 AppShell 挂载门禁；用异步 FloatingAgentHost 的显式 stub 落盘“是否挂载”的可观察证据，
// 不重复覆盖浮窗内部交互（见 FloatingAgentHost.spec.ts）。
// 约束：保留 DEV + loopback 动态导入；可用身份从仅 isDevSynthetic 扩到“已恢复且存在 user 的有效登录”；
// 不新增凭据通道/虚构账号，不改 supplier 真实 token 快照。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import AppShell from '@/components/AppShell.vue'
import { useAuthStore } from '@/stores/auth'
import type { User } from '@/types/api'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: { template: '<div>home</div>' } },
    { path: '/settings', name: 'settings', component: { template: '<div>settings</div>' } },
  ],
})

// 异步组件在 jsdom 中不解析 import()：以具名 stub 承载“已挂载”标记，
// 避免把动态加载失败误判成门禁失败。name 与真实组件一致，供 findComponent 命中。
const FloatingAgentHostStub = defineComponent({
  name: 'FloatingAgentHost',
  template: '<button data-testid="floating-agent-trigger" aria-label="Stub floating agent" />',
})

function setLoopback(hostname: string) {
  Object.defineProperty(window, 'location', {
    writable: true,
    value: { ...window.location, hostname },
  })
}

const REAL_USER: User = {
  id: 'user-real-0001',
  email: 'real@example.com',
  displayName: '真实学员',
  createdAt: '2026-11-11T00:00:00Z',
}

async function mountShell() {
  const wrapper = mount(AppShell, {
    global: {
      plugins: [router],
      stubs: { FloatingAgentHost: FloatingAgentHostStub },
    },
  })
  await flushPromises()
  await wrapper.vm.$nextTick()
  return wrapper
}

function hasFloating(wrapper: Awaited<ReturnType<typeof mountShell>>): boolean {
  return wrapper.find('[data-testid="floating-agent-trigger"]').exists()
}

describe('AppShell authenticated floating entry (M2-K3)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    setLoopback('localhost')
    vi.unstubAllEnvs()
  })

  it('mounts floating agent for a normal restored Java login (DEV + loopback + authenticated)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = REAL_USER
    auth.accessToken = 'real-jwt-token'
    expect(hasFloating(await mountShell())).toBe(true)
  })

  it('still mounts for the existing devSynthetic trial path', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = true
    auth.restored = true
    auth.user = REAL_USER
    const wrapper = await mountShell()
    expect(hasFloating(wrapper)).toBe(true)
    expect(wrapper.find('.dev-synthetic-strip').exists()).toBe(true)
  })

  it('does NOT mount when restored with a user but accessToken is null (R2, Codex inflight review)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = REAL_USER
    auth.accessToken = null
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount when restored with a user but accessToken is empty string (R2)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = REAL_USER
    auth.accessToken = ''
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount when user and token exist but restore is not complete (R2)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = false
    auth.user = REAL_USER
    auth.accessToken = 'real-jwt-token'
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('unmounts dynamically after the authenticated identity is cleared (logout)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = REAL_USER
    auth.accessToken = 'real-jwt-token'
    const wrapper = await mountShell()
    expect(hasFloating(wrapper)).toBe(true)
    // 退出：auth store 清空身份（与 clearSession/退出同效），门禁须响应式卸载浮窗
    auth.user = null
    auth.accessToken = null
    await flushPromises()
    await wrapper.vm.$nextTick()
    expect(hasFloating(wrapper)).toBe(false)
  })

  it('does NOT mount when not authenticated (no user, restore pending)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = false
    auth.user = null
    auth.accessToken = null
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount when a token exists but restore is not complete (no verified user)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = false
    auth.user = null
    auth.accessToken = 'stale-token'
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount after logout (user cleared)', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = null
    auth.accessToken = null
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount on a non-loopback host', async () => {
    setLoopback('example.com')
    const auth = useAuthStore()
    auth.isDevSynthetic = true
    auth.restored = true
    auth.user = REAL_USER
    expect(hasFloating(await mountShell())).toBe(false)
  })

  it('does NOT mount when not in DEV build', async () => {
    vi.stubEnv('DEV', false)
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    auth.restored = true
    auth.user = REAL_USER
    auth.accessToken = 'real-jwt-token'
    expect(hasFloating(await mountShell())).toBe(false)
  })
})
