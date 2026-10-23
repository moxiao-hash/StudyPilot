// M1 开发环境合成账号与业务页试用适配器测试（TDD RED 阶段）
// 覆盖：DEV+回环+显式开关三重安全防护、只读端点白名单拦截、未知端点与写请求严格失败关闭、退出清理。
import { beforeEach, describe, expect, it } from 'vitest'
import {
  isDevSyntheticTrialAllowed,
  isDevSyntheticTrialActive,
  enableDevSyntheticTrial,
  disableDevSyntheticTrial,
  handleSyntheticRequest,
  SYNTHETIC_USER,
  SYNTHETIC_DASHBOARD,
  SYNTHETIC_CONTINUE_LESSON,
} from '@/services/devSyntheticAdapter'

describe('devSyntheticAdapter (M1-Z1 Trial)', () => {
  beforeEach(() => {
    disableDevSyntheticTrial()
  })

  it('checks loopback and dev environment guards', () => {
    // In vitest with jsdom (localhost), dev is true
    expect(isDevSyntheticTrialAllowed()).toBe(true)
  })

  it('is inactive by default; active only after explicit enable', () => {
    expect(isDevSyntheticTrialActive()).toBe(false)
    enableDevSyntheticTrial()
    expect(isDevSyntheticTrialActive()).toBe(true)
    disableDevSyntheticTrial()
    expect(isDevSyntheticTrialActive()).toBe(false)
  })

  it('answers /api/auth/me with synthetic student user', async () => {
    enableDevSyntheticTrial()
    const res = await handleSyntheticRequest('/api/auth/me', 'GET')
    expect(res).not.toBeNull()
    expect(res?.status).toBe(200)
    expect(res?.data).toEqual(SYNTHETIC_USER)
    expect(res?.data.displayName).toBe('离线试用学员')
  })

  it('answers /api/dashboard with fixed synthetic metrics', async () => {
    enableDevSyntheticTrial()
    const res = await handleSyntheticRequest('/api/dashboard', 'GET')
    expect(res).not.toBeNull()
    expect(res?.status).toBe(200)
    expect(res?.data).toEqual(SYNTHETIC_DASHBOARD)
    expect(res?.data.todayTaskCount).toBe(2)
  })

  it('answers /api/courses/continue-lesson with synthetic lesson', async () => {
    enableDevSyntheticTrial()
    const res = await handleSyntheticRequest('/api/courses/continue-lesson', 'GET')
    expect(res).not.toBeNull()
    expect(res?.status).toBe(200)
    expect(res?.data).toEqual(SYNTHETIC_CONTINUE_LESSON)
    expect(res?.data.title).toContain('Spring Boot')
  })

  it('fails closed (returns 403 error) on unknown endpoints', async () => {
    enableDevSyntheticTrial()
    await expect(handleSyntheticRequest('/api/roadmaps/secret', 'GET'))
      .rejects.toThrow(/disabled|unknown endpoint|fail-closed/i)
  })

  it('fails closed (returns 403 error) on any write requests (POST/PUT/DELETE)', async () => {
    enableDevSyntheticTrial()
    await expect(handleSyntheticRequest('/api/dashboard', 'POST', { any: 'data' }))
      .rejects.toThrow(/write requests are disabled/i)
    await expect(handleSyntheticRequest('/api/user-settings', 'PUT', { any: 'data' }))
      .rejects.toThrow(/write requests are disabled/i)
  })

  it('returns null when trial is inactive so normal http behavior is untouched', async () => {
    expect(isDevSyntheticTrialActive()).toBe(false)
    const res = await handleSyntheticRequest('/api/dashboard', 'GET')
    expect(res).toBeNull()
  })
})
