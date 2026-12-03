import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from './auth'
import { useUiActionAdapterStore } from './uiActionAdapter'
import { clearAccessToken, getAccessToken, TOKEN_EXPIRES_KEY, TOKEN_STORAGE_KEY } from '@/services/http'
import { authApi } from '@/services/current/auth'
import type { User } from '@/types/api'

vi.mock('@/services/current/auth', () => ({
  authApi: {
    login: vi.fn(),
    register: vi.fn(),
    me: vi.fn(),
    logout: vi.fn(),
  },
}))

describe('useAuthStore owner isolation and cleanup', () => {
  const userA: User = {
    id: 'user-a',
    email: 'usera@example.com',
    displayName: 'User A',
    createdAt: '2026-01-01',
  }

  const userB: User = {
    id: 'user-b',
    email: 'userb@example.com',
    displayName: 'User B',
    createdAt: '2026-01-01',
  }

  afterEach(clearAccessToken)

  beforeEach(() => {
    setActivePinia(createPinia())
    sessionStorage.clear()
    vi.clearAllMocks()
  })

  it('logout clears token/expiry, conversation id, lastSeq, and live adapters while preserving unrelated storage', async () => {
    const auth = useAuthStore()
    const adapterStore = useUiActionAdapterStore()

    // Setup active session for user A
    auth.applySession('token-a', '2026-09-17T00:00:00Z', userA)

    // Setup cursors, unrelated storage, and live adapters
    sessionStorage.setItem('studypilot.assistantConversationId', 'conv-1')
    sessionStorage.setItem('studypilot.lastSeq.conv-1', '42')
    sessionStorage.setItem('studypilot.lastSeq.conv-other', '100')
    sessionStorage.setItem('unrelated_app_setting', 'preserve-me')

    adapterStore.register({
      routeKey: 'LEARNING_GOALS',
      modalManager: { open: vi.fn() },
    })
    expect(adapterStore.getAdaptersForRouteKey('LEARNING_GOALS').modalManager).toBeDefined()

    vi.mocked(authApi.logout).mockResolvedValueOnce(undefined as never)

    await auth.logout()

    // Token and user cleared
    expect(auth.accessToken).toBeNull()
    expect(getAccessToken()).toBeNull()
    expect(auth.user).toBeNull()
    expect(sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
    expect(sessionStorage.getItem(TOKEN_EXPIRES_KEY)).toBeNull()

    // Assistant conversation id and sequence cursors removed
    expect(sessionStorage.getItem('studypilot.assistantConversationId')).toBeNull()
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-1')).toBeNull()
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-other')).toBeNull()

    // Unrelated storage preserved
    expect(sessionStorage.getItem('unrelated_app_setting')).toBe('preserve-me')

    // Live adapter registrations cleared
    expect(adapterStore.getAdaptersForRouteKey('LEARNING_GOALS').modalManager).toBeUndefined()
  })

  it('switching owner A -> B clears cursors and adapters before applying B', () => {
    const auth = useAuthStore()
    const adapterStore = useUiActionAdapterStore()

    auth.applySession('token-a', '2026-09-17T00:00:00Z', userA)

    sessionStorage.setItem('studypilot.assistantConversationId', 'conv-1')
    sessionStorage.setItem('studypilot.lastSeq.conv-1', '5')
    sessionStorage.setItem('unrelated_theme', 'dark')

    adapterStore.register({
      routeKey: 'LEARNING_PLANS',
      formDraftStore: { setDraft: vi.fn() },
    })

    // Switch to user B
    auth.applySession('token-b', '2026-09-17T01:00:00Z', userB)

    // Cursors wiped
    expect(sessionStorage.getItem('studypilot.assistantConversationId')).toBeNull()
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-1')).toBeNull()

    // Unrelated storage kept
    expect(sessionStorage.getItem('unrelated_theme')).toBe('dark')

    // Adapter store reset
    expect(adapterStore.getAdaptersForRouteKey('LEARNING_PLANS').formDraftStore).toBeUndefined()

    // Auth reflects user B
    expect(auth.accessToken).toBe('token-b')
    expect(getAccessToken()).toBe('token-b')
    expect(auth.user?.id).toBe('user-b')
  })

  it('restore failure / clearSession gets the same isolation cleanup', async () => {
    const auth = useAuthStore()
    const adapterStore = useUiActionAdapterStore()

    auth.applySession('invalid-token', '2026-09-17T00:00:00Z', userA)

    sessionStorage.setItem('studypilot.assistantConversationId', 'conv-1')
    sessionStorage.setItem('studypilot.lastSeq.conv-1', '10')

    adapterStore.register({
      routeKey: 'MATERIALS',
      resourceManager: { refresh: vi.fn() },
    })

    vi.mocked(authApi.me).mockRejectedValueOnce(new Error('Unauthorized'))

    const restored = await auth.restore()
    expect(restored).toBe(false)
    expect(auth.accessToken).toBeNull()
    expect(getAccessToken()).toBeNull()
    expect(auth.user).toBeNull()

    expect(sessionStorage.getItem('studypilot.assistantConversationId')).toBeNull()
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-1')).toBeNull()
    expect(adapterStore.getAdaptersForRouteKey('MATERIALS').resourceManager).toBeUndefined()
  })

  it('storage exceptions still result in user/token cleared', () => {
    const auth = useAuthStore()

    auth.applySession('token-a', '2026-09-17T00:00:00Z', userA)

    // Simulate sessionStorage failure on inspection/removal
    const originalRemoveItem = sessionStorage.removeItem.bind(sessionStorage)
    const spy = vi.spyOn(sessionStorage, 'removeItem').mockImplementation((key: string) => {
      if (key.includes('studypilot.')) {
        throw new Error('QuotaExceeded or SecurityError')
      }
      return originalRemoveItem(key)
    })

    expect(() => auth.clearSession()).not.toThrow()

    expect(auth.accessToken).toBeNull()
    expect(getAccessToken()).toBeNull()
    expect(auth.user).toBeNull()

    spy.mockRestore()
  })

  it('normal same-owner session refresh does not clear cursors or adapters', () => {
    const auth = useAuthStore()
    const adapterStore = useUiActionAdapterStore()

    auth.applySession('token-a1', '2026-09-17T00:00:00Z', userA)

    sessionStorage.setItem('studypilot.assistantConversationId', 'conv-1')
    sessionStorage.setItem('studypilot.lastSeq.conv-1', '12')

    adapterStore.register({
      routeKey: 'LEARNING_GOALS',
      focusManager: { focus: vi.fn() },
    })

    // Refresh token / session for same owner
    const updatedUserA: User = { ...userA, displayName: 'User A Updated' }
    auth.applySession('token-a2', '2026-09-17T02:00:00Z', updatedUserA)

    // Cursors and adapters must NOT be cleared on same-owner refresh
    expect(sessionStorage.getItem('studypilot.assistantConversationId')).toBe('conv-1')
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-1')).toBe('12')
    expect(adapterStore.getAdaptersForRouteKey('LEARNING_GOALS').focusManager).toBeDefined()
    expect(auth.user?.displayName).toBe('User A Updated')
  })

  it('clearSession with no current user clears conversation, lastSeq, and tokens while preserving unrelated storage', () => {
    const auth = useAuthStore()

    expect(auth.user).toBeNull()

    sessionStorage.setItem('studypilot.assistantConversationId', 'conv-orphan')
    sessionStorage.setItem('studypilot.lastSeq.conv-orphan', '99')
    sessionStorage.setItem(TOKEN_STORAGE_KEY, 'stale-token')
    sessionStorage.setItem(TOKEN_EXPIRES_KEY, '2026-09-17T00:00:00Z')
    sessionStorage.setItem('unrelated_app_setting', 'keep-this-value')

    auth.clearSession()

    // Conversation key, sequence cursor, and auth tokens removed
    expect(sessionStorage.getItem('studypilot.assistantConversationId')).toBeNull()
    expect(sessionStorage.getItem('studypilot.lastSeq.conv-orphan')).toBeNull()
    expect(sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull()
    expect(sessionStorage.getItem(TOKEN_EXPIRES_KEY)).toBeNull()

    // Unrelated sessionStorage preserved
    expect(sessionStorage.getItem('unrelated_app_setting')).toBe('keep-this-value')
  })
})
