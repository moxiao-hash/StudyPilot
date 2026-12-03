import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { clearAccessToken, getAccessToken, TOKEN_EXPIRES_KEY, TOKEN_STORAGE_KEY } from '@/services/http'
import { authApi } from '@/services/current/auth'
import type { AuthResponse, User } from '@/types/api'

vi.mock('@/services/current/auth', () => ({
  authApi: {
    login: vi.fn(),
    register: vi.fn(),
    me: vi.fn(),
    logout: vi.fn(),
  },
}))

const mockUser: User = {
  id: 'u1',
  email: 'learner@example.com',
  displayName: '学习者',
  createdAt: null,
}

const mockAuthResponse: AuthResponse = {
  accessToken: 'token-abc',
  tokenType: 'Bearer',
  expiresAt: '2026-07-29T00:00:00Z',
  user: mockUser,
}

describe('auth store', () => {
  beforeEach(() => {
    clearAccessToken()
    sessionStorage.clear()
    const local = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => local.get(key) ?? null,
      setItem: (key: string, value: string) => local.set(key, value),
      removeItem: (key: string) => local.delete(key),
    })
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  afterEach(() => {
    clearAccessToken()
    vi.unstubAllGlobals()
  })

  it('登录成功后在内存中保存 token 并更新用户', async () => {
    vi.mocked(authApi.login).mockResolvedValue(mockAuthResponse)
    const auth = useAuthStore()

    await auth.login('learner@example.com', 'StudyPilot123!')

    expect(auth.isAuthenticated).toBe(true)
    expect(auth.user?.email).toBe('learner@example.com')
    expect(getAccessToken()).toBe('token-abc')
    for (const storage of [sessionStorage, localStorage]) {
      expect(storage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
      expect(storage.getItem(TOKEN_EXPIRES_KEY)).toBeNull()
    }
  })

  it('restore 通过 /api/auth/me 验证 token，不信任本地缓存', async () => {
    vi.mocked(authApi.me).mockResolvedValue(mockUser)
    const auth = useAuthStore()
    auth.applySession(mockAuthResponse.accessToken, mockAuthResponse.expiresAt, mockUser)

    const ok = await auth.restore()

    expect(ok).toBe(true)
    expect(authApi.me).toHaveBeenCalledOnce()
    expect(auth.user?.id).toBe('u1')
  })

  it('restore 失败（如 401）时清理会话', async () => {
    vi.mocked(authApi.me).mockRejectedValue(new Error('401'))
    const auth = useAuthStore()
    auth.applySession('expired-token', mockAuthResponse.expiresAt, mockUser)

    const ok = await auth.restore()

    expect(ok).toBe(false)
    expect(auth.isAuthenticated).toBe(false)
    expect(getAccessToken()).toBeNull()
  })

  it('清理遗留 token，且不通过浏览器存储恢复会话', async () => {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, 'legacy-token')
    vi.mocked(authApi.me).mockResolvedValue(mockUser)
    const auth = useAuthStore()

    expect(await auth.restore()).toBe(false)
    expect(auth.restored).toBe(true)
    expect(auth.isAuthenticated).toBe(false)
    expect(authApi.me).not.toHaveBeenCalled()
    expect(sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
  })

  it('退出时即使接口失败也清理本地会话', async () => {
    vi.mocked(authApi.login).mockResolvedValue(mockAuthResponse)
    vi.mocked(authApi.logout).mockRejectedValue(new Error('network'))
    const auth = useAuthStore()
    await auth.login('learner@example.com', 'StudyPilot123!')

    await auth.logout()

    expect(auth.isAuthenticated).toBe(false)
    expect(getAccessToken()).toBeNull()
  })
})
