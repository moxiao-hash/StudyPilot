import type { Pinia } from 'pinia'
import type { Router } from 'vue-router'
import { getAccessToken, http, purgeLegacyTokenStorage } from '@/services/http'
import { useAuthStore } from '@/stores/auth'

export function installSessionLeaveGuard(pinia: Pinia, router: Router): () => void {
  const auth = useAuthStore(pinia)
  purgeLegacyTokenStorage()

  function onPageHide() {
    const token = auth.accessToken ?? getAccessToken()
    if (token) {
      const baseUrl = (http.defaults.baseURL ?? '').replace(/\/+$/, '')
      void fetch(`${baseUrl}/api/auth/logout`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        keepalive: true,
      }).catch(() => {})
    }
    auth.clearSession()
  }

  function onPageShow(event: PageTransitionEvent) {
    if (!event.persisted) return
    auth.clearSession()
    const { fullPath, meta } = router.currentRoute.value
    if (!meta.public) {
      void router.replace({ name: 'login', query: fullPath !== '/' ? { redirect: fullPath } : {} })
    }
  }

  window.addEventListener('pagehide', onPageHide)
  window.addEventListener('pageshow', onPageShow)
  return () => {
    window.removeEventListener('pagehide', onPageHide)
    window.removeEventListener('pageshow', onPageShow)
  }
}
