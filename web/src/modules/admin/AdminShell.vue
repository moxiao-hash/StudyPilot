<template>
  <div class="admin-shell">
    <aside>
      <strong class="admin-brand">StudyPilot 管理后台</strong>
      <nav aria-label="管理后台">
        <RouterLink to="/admin/ai-models">默认 AI 模型</RouterLink>
        <RouterLink to="/admin/users">用户管理</RouterLink>
        <RouterLink to="/admin/roadmaps">学习路线与资源</RouterLink>
      </nav>
      <div class="admin-footer">
        <RouterLink to="/dashboard">返回学习端</RouterLink>
        <button class="btn btn-ghost" type="button" @click="logout">退出</button>
      </div>
    </aside>
    <main><RouterView /></main>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()

async function logout() {
  await auth.logout()
  await router.replace({ name: 'login' })
}
</script>

<style scoped>
.admin-shell { display: grid; grid-template-columns: 220px minmax(0, 1fr); min-height: 100vh; }
aside { display: flex; flex-direction: column; gap: 24px; padding: 24px 16px; background: var(--color-sidebar); color: var(--color-sidebar-text); }
.admin-brand { padding: 0 10px; }
nav { display: grid; gap: 6px; }
aside a { color: inherit; padding: 8px 10px; border-radius: 8px; }
aside a:hover, aside a.router-link-active { background: rgba(255, 255, 255, .13); }
.admin-footer { margin-top: auto; display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.admin-footer button { color: inherit; }
main { min-width: 0; padding: clamp(16px, 3vw, 36px); }
@media (max-width: 760px) {
  .admin-shell { grid-template-columns: minmax(0, 1fr); }
  aside { gap: 10px; padding: 14px; }
  nav { display: flex; flex-wrap: wrap; }
}
</style>
