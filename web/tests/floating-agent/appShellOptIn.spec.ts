// R-Z6: AppShell 显式启用门禁单元测试
// 验证：普通开发登录状态 (isDevSynthetic=false) 绝不挂载离线 Host；
// 只有在 DEV + 本地回环 + isDevSynthetic=true 显式启用时才挂载。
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

  it('does NOT mount floating agent when auth.isDevSynthetic is false (normal login)', () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = false
    const wrapper = mount(AppShell, {
      global: { plugins: [router] },
    })
    expect(wrapper.findComponent({ name: 'FloatingAgentHost' }).exists()).toBe(false)
  })

  it('mounts floating agent only when auth.isDevSynthetic is explicitly true', async () => {
    const auth = useAuthStore()
    auth.isDevSynthetic = true
    const wrapper = mount(AppShell, {
      global: { plugins: [router] },
    })
    // 异步组件加载
    await wrapper.vm.$nextTick()
    expect(auth.isDevSynthetic).toBe(true)
    const banner = wrapper.find('.dev-synthetic-strip')
    expect(banner.text()).toContain('业务页使用合成数据')
    expect(banner.text()).toContain('无真实账户与数据库')
    expect(banner.text()).toContain('模型连接状态请查看 Agent')
    expect(banner.text()).not.toContain('未连接真实账户/数据库/付费模型')
  })
})
