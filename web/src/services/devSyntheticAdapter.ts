/**
 * M1-Z1 开发环境合成账号与业务页试用适配器。
 *
 * 依据补充任务卡 `docs/dispatch/m1-z1-dev-synthetic-trial.md` 实施：
 * 1. 严格安全三防线：必须同时满足 import.meta.env.DEV、显式开关、本机回环地址。
 *    正式构建 (import.meta.env.DEV === false) 会被 tree-shaking 彻底剔除。
 * 2. 身份隔离：专属合成账号，不调用 auth.applySession 写入假 token，不触碰 MySQL。
 * 3. 业务页白名单拦截：仅拦截现有 DashboardView 所需的只读端点 (/api/auth/me,
 *    /api/dashboard, /api/courses/continue-lesson)；任何未知端点或业务写请求严格失败关闭，
 *    绝不退回用户当前配置的 Java 服务或真实数据库。
 */
import type { Dashboard, User } from '@/types/api'
import type { Lesson } from '@/types/course'

export const DEV_TRIAL_SESSION_KEY = 'studypilot.devSyntheticTrial'

export const SYNTHETIC_USER: User = import.meta.env.DEV
  ? {
      id: 'user-syn-m1-demo',
      email: 'synthetic-demo@studypilot.local',
      displayName: '离线试用学员',
      createdAt: '2026-10-23T00:00:00Z',
    }
  : {
      id: '',
      email: '',
      displayName: '',
      createdAt: null,
    }

export const SYNTHETIC_DASHBOARD: Dashboard = import.meta.env.DEV
  ? {
      activeGoalCount: 1,
      todayTaskCount: 2,
      completedTodayTaskCount: 1,
      pendingMaterialCount: 0,
      lowMasteryCount: 1,
      unreadNotificationCount: 0,
    }
  : {
      activeGoalCount: 0,
      todayTaskCount: 0,
      completedTodayTaskCount: 0,
      pendingMaterialCount: 0,
      lowMasteryCount: 0,
      unreadNotificationCount: 0,
    }

export const SYNTHETIC_CONTINUE_LESSON: Lesson = import.meta.env.DEV
  ? {
      id: 'lesson-syn-01',
      moduleId: 'module-syn-01',
      slug: 'spring-boot-basics',
      order: 1,
      title: 'Spring Boot 基础与自动配置',
      summary: '掌握 Spring Boot 自动配置原理、依赖注入与 REST 接口分层规范。',
      estimatedMinutes: 30,
      content: {
        blocks: [
          {
            key: 'blk-01',
            type: 'OBJECTIVES',
            title: '课时目标',
            markdown: '这是 M1 离线合成演示课时。',
          },
        ],
      },
      published: true,
      sources: [],
      progress: {
        status: 'IN_PROGRESS',
        videoCompleted: false,
        readingCompleted: true,
        practiceCompleted: false,
        checkpointPassed: false,
        quizPassed: false,
        lastSectionKey: null,
        startedAt: '2026-10-23T08:00:00Z',
        completedAt: null,
      },
    }
  : {
      id: '',
      moduleId: '',
      slug: '',
      order: 0,
      title: '',
      summary: '',
      estimatedMinutes: 0,
      content: { blocks: [] },
      published: false,
      sources: [],
      progress: {
        status: 'NOT_STARTED',
        videoCompleted: false,
        readingCompleted: false,
        practiceCompleted: false,
        checkpointPassed: false,
        quizPassed: false,
        lastSectionKey: null,
        startedAt: null,
        completedAt: null,
      },
    }

export function isDevEnvironment(): boolean {
  return import.meta.env.DEV === true
}

export function isLoopbackHost(): boolean {
  if (typeof window === 'undefined') return true
  const h = window.location.hostname
  return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === ''
}

export function isDevSyntheticTrialAllowed(): boolean {
  return isDevEnvironment() && isLoopbackHost()
}

export function isDevSyntheticTrialActive(): boolean {
  if (!isDevSyntheticTrialAllowed()) return false
  try {
    return sessionStorage.getItem(DEV_TRIAL_SESSION_KEY) === '1'
  } catch {
    return false
  }
}

export function enableDevSyntheticTrial(): void {
  if (!isDevSyntheticTrialAllowed()) {
    throw new Error('Dev synthetic trial is only allowed in local dev environment on loopback addresses')
  }
  try {
    sessionStorage.setItem(DEV_TRIAL_SESSION_KEY, '1')
  } catch {
    // ignore
  }
}

export function disableDevSyntheticTrial(): void {
  try {
    sessionStorage.removeItem(DEV_TRIAL_SESSION_KEY)
    sessionStorage.removeItem('studypilot.m1.floatingSessionId')
  } catch {
    // ignore
  }
}

export interface SyntheticResponse<T = any> {
  status: number
  data: T
}

/**
 * 只读端点白名单拦截器。
 * 仅允许 GET 请求访问白名单端点；任何写操作或未知端点直接失败关闭抛出 Error。
 */
export async function handleSyntheticRequest<T = any>(
  rawUrl: string,
  method = 'GET',
  _data?: unknown,
): Promise<SyntheticResponse<T> | null> {
  if (!isDevSyntheticTrialActive()) return null

  const m = method.toUpperCase()
  // 任何写操作（POST / PUT / DELETE / PATCH）一律失败关闭
  if (m !== 'GET') {
    throw new Error(
      `Dev synthetic trial: write requests are disabled (fail-closed for ${m} ${rawUrl})`,
    )
  }

  // 规范化 URL 路径，去掉 query 参数和可能包含的前缀
  const pathname = rawUrl.split('?')[0].replace(/^https?:\/\/[^/]+/, '')

  switch (pathname) {
    case '/api/auth/me':
      return { status: 200, data: { ...SYNTHETIC_USER } as unknown as T }
    case '/api/dashboard':
      return { status: 200, data: { ...SYNTHETIC_DASHBOARD } as unknown as T }
    case '/api/courses/continue':
    case '/api/courses/continue-lesson':
      return { status: 200, data: { ...SYNTHETIC_CONTINUE_LESSON } as unknown as T }
    default:
      // 未知端点严格失败关闭：不向 Java 请求真实业务数据，防止产生意外依赖
      throw new Error(
        `Dev synthetic trial: unknown endpoint ${pathname} is disabled (fail-closed, only Dashboard fixtures are registered)`,
      )
  }
}
