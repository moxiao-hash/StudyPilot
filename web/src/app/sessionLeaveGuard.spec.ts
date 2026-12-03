import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearAccessToken, getAccessToken, http, TOKEN_EXPIRES_KEY, TOKEN_STORAGE_KEY } from '@/services/http'
import { authApi } from '@/services/current/auth'
import { useAuthStore } from '@/stores/auth'
import { installSessionLeaveGuard } from './sessionLeaveGuard'

const user = { id: 'u1', email: 'admin@example.invalid', displayName: '管理员', createdAt: null }
const originalBaseUrl = http.defaults.baseURL
let cleanup: (() => void) | undefined

async function setup(path: string) {
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  const component = { render: () => null }
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/login', name: 'login', component, meta: { public: true } },
      { path: '/', component },
      { path: '/admin/ai-models', component },
      { path: '/dashboard', component },
    ],
  })
  await router.push(path)
  cleanup = installSessionLeaveGuard(pinia, router)
  return { auth, router }
}

beforeEach(() => {
  sessionStorage.clear()
  clearAccessToken()
})

afterEach(() => {
  cleanup?.()
  cleanup = undefined
  http.defaults.baseURL = originalBaseUrl
  clearAccessToken()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('session leave guard', () => {
  it.each([
    ['', '/api/auth/logout'],
    ['http://127.0.0.1:18081/', 'http://127.0.0.1:18081/api/auth/logout'],
  ])('revokes the session on pagehide with API base %s', async (baseUrl, expectedUrl) => {
    http.defaults.baseURL = baseUrl
    const logout = vi.fn().mockRejectedValue(new Error('offline'))
    vi.stubGlobal('fetch', logout)
    const { auth } = await setup('/dashboard')
    auth.applySession('page-token', '', user)
    sessionStorage.setItem('studypilot.m1.floatingSessionId', 'previous-session')

    window.dispatchEvent(new PageTransitionEvent('pagehide'))
    window.dispatchEvent(new PageTransitionEvent('pagehide'))

    expect(logout).toHaveBeenCalledExactlyOnceWith(expectedUrl, {
      method: 'POST', headers: { Authorization: 'Bearer page-token' }, keepalive: true,
    })
    expect(auth.accessToken).toBeNull()
    expect(auth.user).toBeNull()
    expect(getAccessToken()).toBeNull()
    expect(sessionStorage.getItem('studypilot.m1.floatingSessionId')).toBeNull()
  })

  it.each(['/admin/ai-models', '/dashboard?tab=learning#today', '/'])('replaces a cached protected page %s with login', async path => {
    const { auth, router } = await setup(path)
    auth.applySession('cached-token', '', user)
    const replace = vi.spyOn(router, 'replace')

    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))

    expect(auth.isAuthenticated).toBe(false)
    expect(getAccessToken()).toBeNull()
    const query = path === '/' ? {} : { redirect: path }
    expect(replace).toHaveBeenCalledExactlyOnceWith({ name: 'login', query })
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'))
    expect(router.currentRoute.value.query).toEqual(query)
  })

  it('keeps a cached login page in place without restoring its session', async () => {
    const { auth, router } = await setup('/login')
    auth.applySession('cached-token', '', user)
    const replace = vi.spyOn(router, 'replace')

    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))

    expect(auth.isAuthenticated).toBe(false)
    expect(replace).not.toHaveBeenCalled()
  })

  it('purges the old token and expiry from both storage areas during installation', async () => {
    const local = new Map([[TOKEN_STORAGE_KEY, 'old-local-token'], [TOKEN_EXPIRES_KEY, 'old-expiry'], ['theme', 'dark']])
    vi.stubGlobal('localStorage', { removeItem: (key: string) => local.delete(key) })
    sessionStorage.setItem(TOKEN_STORAGE_KEY, 'old-session-token')
    sessionStorage.setItem(TOKEN_EXPIRES_KEY, 'old-expiry')
    const { auth } = await setup('/login')

    expect(auth.isAuthenticated).toBe(false)
    expect(sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
    expect(sessionStorage.getItem(TOKEN_EXPIRES_KEY)).toBeNull()
    expect([...local]).toEqual([['theme', 'dark']])
  })

  it('discards a login response that completes after leaving the page', async () => {
    const { auth } = await setup('/login')
    let resolveLogin!: (value: Awaited<ReturnType<typeof authApi.login>>) => void
    const response = new Promise<Awaited<ReturnType<typeof authApi.login>>>(resolve => { resolveLogin = resolve })
    vi.spyOn(authApi, 'login').mockReturnValue(response)
    const pending = auth.login(user.email, 'test-password')

    window.dispatchEvent(new PageTransitionEvent('pagehide'))
    resolveLogin({ user, accessToken: 'late-token', tokenType: 'Bearer', expiresAt: '' })
    await pending

    expect(auth.isAuthenticated).toBe(false)
    expect(getAccessToken()).toBeNull()
  })
})
