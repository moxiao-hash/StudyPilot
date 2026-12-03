import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { authApi } from '@/services/current/auth'
import { clearAccessToken, purgeLegacyTokenStorage, setAccessToken } from '@/services/http'
import type { User } from '@/types/api'
import { useUiActionAdapterStore } from './uiActionAdapter'

const ASSISTANT_CONVERSATION_KEY = 'studypilot.assistantConversationId'
const LAST_SEQ_PREFIX = 'studypilot.lastSeq.'

function clearOwnerIsolationState(): void {
  // 1. Reset live adapter store registrations so no page executor/draft adapter survives
  try {
    const adapterStore = useUiActionAdapterStore()
    adapterStore.clearAll()
  } catch {
    // Suppress store resolution or reset errors
  }

  try {
    const storage = window.sessionStorage
    storage.removeItem(ASSISTANT_CONVERSATION_KEY)
    for (const key of Object.keys(storage)) {
      if (key.startsWith(LAST_SEQ_PREFIX)) storage.removeItem(key)
    }
  } catch {
    // Ignore storage access errors.
  }
}

export const useAuthStore = defineStore('auth', () => {
  const accessToken = ref<string | null>(null)
  const user = ref<User | null>(null)
  /** 是否已完成初次会话检查 */
  const restored = ref(false)
  let sessionVersion = 0

  const isAuthenticated = computed(() => accessToken.value !== null)

  async function clearFloatingSession() {
    if (!import.meta.env.DEV) return
    try {
      const { useFloatingAgentStore } = await import('@/modules/floating-agent/floatingAgentStore')
      const floatingStore = useFloatingAgentStore()
      await floatingStore.closeAndReset(undefined, { preserveProviderKey: true })
    } catch {
      // ignore
    }
  }

  watch(
    () => user.value?.id,
    (newId, oldId) => {
      if (oldId && newId !== oldId) {
        void clearFloatingSession()
      }
    }
  )

  function applySession(token: string, _expiresAt: string, u: User) {
    const previousOwnerId = user.value?.id
    if (previousOwnerId && previousOwnerId !== u.id) {
      clearOwnerIsolationState()
      void clearFloatingSession()
    }

    accessToken.value = token
    user.value = u
    setAccessToken(token)
  }

  async function login(email: string, password: string) {
    const version = sessionVersion
    const res = await authApi.login({ email, password })
    if (version === sessionVersion) applySession(res.accessToken, res.expiresAt, res.user)
  }

  async function register(email: string, password: string, displayName: string) {
    const version = sessionVersion
    const res = await authApi.register({ email, password, displayName })
    if (version === sessionVersion) applySession(res.accessToken, res.expiresAt, res.user)
  }

  async function restore(): Promise<boolean> {
    const token = accessToken.value
    if (!token) {
      purgeLegacyTokenStorage()
      restored.value = true
      return false
    }
    try {
      const currentUser = await authApi.me()
      if (accessToken.value !== token) return false
      user.value = currentUser
      return true
    } catch {
      if (accessToken.value === token) clearSession()
      return false
    } finally {
      restored.value = true
    }
  }

  function clearSession() {
    sessionVersion++
    accessToken.value = null
    user.value = null
    clearAccessToken()
    purgeLegacyTokenStorage()
    clearOwnerIsolationState()
    void clearFloatingSession()
    try {
      sessionStorage.removeItem('studypilot.m1.floatingSessionId')
    } catch {
      // Storage removal failure must not prevent session cleanup.
    }
  }

  async function logout() {
    try {
      await authApi.logout()
    } catch {
      // 退出请求失败也强制清理本地会话
    }
    clearSession()
  }

  return {
    accessToken,
    user,
    restored,
    isAuthenticated,
    applySession,
    login,
    register,
    restore,
    logout,
    clearSession,
  }
})
