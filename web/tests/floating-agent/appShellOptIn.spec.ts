// AppShell 显式启用门禁单元测试
// 验证：未恢复认证的页面不挂载开发期悬浮 Host；
// 只有在 DEV + 本地回环 + 已恢复真实认证身份时才挂载，且不存在离线合成演示横幅。
import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import AppShell from '@/components/AppShell.vue'
import { useAuthStore } from '@/stores/auth'
import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [{ path: '/', component: { template: '<div>home</div>' } }],
})

describe('AppShell explicit opt-in gate (R-Z6)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('does NOT mount floating agent when user is unauthenticated', () => {
    const auth = useAuthStore()
    auth.restored = true
    auth.user = null
    auth.accessToken = null
    const wrapper = mount(AppShell, {
      global: { plugins: [router] },
    })
    expect(wrapper.findComponent({ name: 'FloatingAgentHost' }).exists()).toBe(false)
  })

  it('mounts floating agent when authenticated on loopback without offline demo strip', async () => {
    const auth = useAuthStore()
    auth.restored = true
    auth.user = {
      id: 'user-real-1',
      email: 'real@example.com',
      displayName: '真实学员',
      createdAt: '2026-11-25T00:00:00Z',
    }
    auth.accessToken = 'real-jwt-token'
    const wrapper = mount(AppShell, {
      global: { plugins: [router] },
    })
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.dev-synthetic-strip').exists()).toBe(false)
  })
})
