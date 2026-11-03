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
      <div class="card scope-note">
        <p class="muted">
          本分区同时管理两类服务配置，<strong>作用域各自独立</strong>：传统 Java 业务 AI 服务、Agent 运行连接。
          保存其中一项不会把 Key 复制给另一个服务。
        </p>
      </div>

      <div class="card" data-testid="java-ai-config">
        <h2 class="section-title">传统业务 AI（Java 服务）</h2>
        <p class="muted scope-line">作用域：Java 业务后端；用于知识问答、路线/资料等既有业务接口的模型与搜索 Key。</p>
        <component :is="LegacyAiSettingsView" v-if="LegacyAiSettingsView" embedded />
      </div>

      <div v-if="isDevOfflineAgentAllowed" class="card" data-testid="agent-connection">
        <h2 class="section-title">Agent 运行连接</h2>
        <p class="muted scope-line">作用域：本地 Agent 服务（仅开发环境可达、已校验本机来源）；用于悬浮助手的连接与官方接口配置。</p>
        <AgentConnectionPanel v-if="AgentConnectionPanel" embedded />
      </div>
    </div>

    <div v-else class="settings-panel" data-testid="settings-section-automation">
      <component :is="LegacySettingsView" v-if="LegacySettingsView" embedded="automation" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

// Agent 开发试用面板仅在 DEV 下按需加载；生产构建不得静态引入合成身份/localhost 配置。
const AgentConnectionPanel = import.meta.env.DEV
  ? defineAsyncComponent(() => import('@/modules/floating-agent/OfficialApiSettings.vue'))
  : null

const LegacySettingsView = defineAsyncComponent(() => import('./SettingsView.vue'))
const LegacyAiSettingsView = defineAsyncComponent(() => import('./AiSettingsView.vue'))

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

// 严格遵循 AppShell 原三条件门禁：DEV + 回环 + isDevSynthetic；普通登录账号绝不挂载 Agent 试用
const isDevOfflineAgentAllowed = computed(() =>
  Boolean(
    import.meta.env.DEV &&
    typeof window !== 'undefined' &&
    /^(localhost|127\.0\.0\.1|::1)$/.test(window.location.hostname) &&
    auth.isDevSynthetic,
  ),
)

type SectionKey = 'learning' | 'ai' | 'automation'
const tabs: Array<{ key: SectionKey; label: string }> = [
  { key: 'learning', label: '学习偏好' },
  { key: 'ai', label: 'AI 与连接' },
  { key: 'automation', label: '自动化' },
]

function isSection(value: unknown): value is SectionKey {
  return value === 'learning' || value === 'ai' || value === 'automation'
}

const activeSection = ref<SectionKey>('learning')

function syncFromQuery() {
  const section = route.query.section
  activeSection.value = isSection(section) ? section : 'learning'
}

onMounted(syncFromQuery)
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
