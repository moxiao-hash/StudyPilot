<template>
  <div class="page unified-settings">
    <div class="page-header">
      <div>
        <h1 class="page-title">设置</h1>
        <p class="page-subtitle">学习偏好、AI 与连接、自动化集中在这里配置</p>
      </div>
    </div>

    <nav class="settings-tabs" aria-label="设置分区">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        class="settings-tab"
        :class="{ active: activeSection === tab.key }"
        @click="activeSection = tab.key"
      >
        {{ tab.label }}
      </button>
    </nav>

    <div v-if="activeSection === 'learning'" class="settings-panel" data-testid="settings-section-learning">
      <component :is="LegacySettingsView" v-if="LegacySettingsView" embedded="learning" />
    </div>

    <div v-else-if="activeSection === 'ai'" class="settings-panel" data-testid="settings-section-ai">
      <div v-if="auth.restored && auth.user && auth.accessToken" class="card" data-testid="agent-connection">
        <ModelProviderPanel />
      </div>
    </div>

    <div v-else class="settings-panel" data-testid="settings-section-automation">
      <component :is="LegacySettingsView" v-if="LegacySettingsView" embedded="automation" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { defineAsyncComponent, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const ModelProviderPanel = defineAsyncComponent(() => import('@/modules/floating-agent/ModelProviderSettings.vue'))
const LegacySettingsView = defineAsyncComponent(() => import('./SettingsView.vue'))

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

type SectionKey = 'learning' | 'ai' | 'automation'
const tabs: Array<{ key: SectionKey; label: string }> = [
  { key: 'learning', label: '学习偏好' },
  { key: 'ai', label: 'AI 与连接' },
  { key: 'automation', label: '自动化' },
]

function isSection(value: unknown): value is SectionKey {
  return value === 'learning' || value === 'ai' || value === 'automation'
}

const activeSection = ref<SectionKey>(isSection(route.query.section) ? route.query.section : 'learning')

function syncFromQuery() {
  const section = route.query.section
  activeSection.value = isSection(section) ? section : 'learning'
}

watch(() => route.query.section, syncFromQuery)

watch(activeSection, section => {
  if (route.query.section === section) return
  void router.replace({ query: { ...route.query, section } })
})
</script>

<style scoped>
.unified-settings { display: flex; flex-direction: column; gap: 12px; }

.settings-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  border-bottom: 1px solid #e2e8f0;
  padding-bottom: 8px;
}

.settings-tab {
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 6px 12px;
  font-size: 13px;
  font-weight: 600;
  color: #475569;
  cursor: pointer;
}

.settings-tab:hover { background: #f1f5f9; }

.settings-tab.active {
  background: #eef2ff;
  border-color: #c7d2fe;
  color: #3730a3;
}

.settings-panel { display: flex; flex-direction: column; gap: 12px; }

.scope-line { font-size: 13px; margin: 4px 0 10px; }
.scope-note p { font-size: 13px; margin: 0; }

/* 嵌入的后端错误态局部压缩为紧凑块，避免占满屏幕把 Agent 配置挤出视口 */
/* 仅作用于本统一设置页内部，不修改共享 ErrorState 组件本身 */
.settings-panel :deep(.error-state) {
  padding: 8px 10px;
  text-align: left;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.settings-panel :deep(.error-state .empty-icon) {
  font-size: 14px;
  margin: 0;
}

.settings-panel :deep(.error-state .error-title) {
  font-size: 12px;
  font-weight: 600;
  margin: 0;
}

.settings-panel :deep(.error-state .error-desc) {
  font-size: 12px;
  margin: 0;
}

.settings-panel :deep(.error-state .btn) {
  padding: 2px 8px;
  font-size: 11px;
}
</style>
