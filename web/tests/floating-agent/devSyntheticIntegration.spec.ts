// M1 开发环境合成试用全链路前端单测（TDD RED）
// 覆盖：auth store 合成身份进入与退出、http.ts 拦截器拦截业务请求、
// 未登录访问 /dashboard 重定向拦截、合成试用激活后顺利访问 /dashboard。
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import {
  enableDevSyntheticTrial,
  disableDevSyntheticTrial,
  SYNTHETIC_USER,
} from '@/services/devSyntheticAdapter'
import { http } from '@/services/http'
import { dashboardApi } from '@/services/current/dashboard'
import { courseApi } from '@/services/course'

describe('Dev Synthetic Trial Frontend Integration', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    disableDevSyntheticTrial()
    sessionStorage.clear()
  })

  afterEach(() => {
    disableDevSyntheticTrial()
    sessionStorage.clear()
  })

  it('auth store enters and exits dev synthetic trial cleanly without fake tokens', () => {
    const auth = useAuthStore()
    expect(auth.isAuthenticated).toBe(false)
    expect(auth.isDevSynthetic).toBe(false)

    enableDevSyntheticTrial()
    auth.enterDevSyntheticTrial(SYNTHETIC_USER)
    expect(auth.isAuthenticated).toBe(true)
    expect(auth.isDevSynthetic).toBe(true)
    expect(auth.user?.displayName).toBe('离线试用学员')
    // 关键约束：不能向 sessionStorage 写入假 Bearer token
    expect(sessionStorage.getItem('studypilot.accessToken')).toBeNull()

    // 退出测试
    auth.exitDevSyntheticTrial()
    expect(auth.isAuthenticated).toBe(false)
    expect(auth.isDevSynthetic).toBe(false)
    expect(auth.user).toBeNull()
  })

  it('dashboardApi and courseApi receive synthetic responses when trial active', async () => {
    enableDevSyntheticTrial()
    const auth = useAuthStore()
    auth.enterDevSyntheticTrial(SYNTHETIC_USER)

    const dash = await dashboardApi.get()
    expect(dash).not.toBeNull()
    expect(dash.todayTaskCount).toBe(2)
    expect(dash.completedTodayTaskCount).toBe(1)

    const lesson = await courseApi.getContinueLesson()
    expect(lesson).not.toBeNull()
    expect(lesson?.title).toContain('Spring Boot')
  })

  it('rejects writing API calls under synthetic trial (fail-closed)', async () => {
    enableDevSyntheticTrial()
    const auth = useAuthStore()
    auth.enterDevSyntheticTrial(SYNTHETIC_USER)

    await expect(http.post('/api/plans', { title: 'bad' }))
      .rejects.toThrow(/write requests are disabled/i)
  })
})
