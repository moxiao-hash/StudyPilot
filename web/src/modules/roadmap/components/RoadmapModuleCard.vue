<template>
  <article class="roadmap-module-card" :class="{ 'roadmap-module-card--compact': compact }">
    <RouterLink :to="{ name: 'roadmap-module', params: { id: module.id } }">
      <div class="roadmap-module-card__topline">
        <span class="roadmap-module-card__index">模块 {{ String(module.order).padStart(2, '0') }}</span>
        <span class="roadmap-module-card__status" :class="`is-${module.displayStatus.toLowerCase()}`">
          {{ statusLabel }}
        </span>
      </div>
      <h3>{{ module.title }}</h3>
      <p v-if="!compact" class="roadmap-module-card__desc">{{ module.description }}</p>
      <div class="roadmap-module-card__meter">
        <div class="roadmap-module-card__track" aria-hidden="true">
          <div class="roadmap-module-card__fill" :style="{ width: `${progressPercent}%` }" />
        </div>
        <span>{{ module.completedRequiredNodes }} / {{ module.totalRequiredNodes }} 个必修节点</span>
      </div>
      <p class="roadmap-module-card__milestone">里程碑 {{ module.milestoneNodeCode }}</p>
    </RouterLink>
  </article>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { RoadmapDisplayStatus, RoadmapModuleSummary } from '@/types/roadmap'

const props = withDefaults(defineProps<{
  module: RoadmapModuleSummary
  compact?: boolean
}>(), { compact: false })

const labels: Record<RoadmapDisplayStatus, string> = {
  LOCKED: '已锁定', AVAILABLE: '可开始', SCHEDULED: '已排期', IN_PROGRESS: '学习中',
  QUIZ_PENDING: '待测验', REVIEW_REQUIRED: '待复习', COMPLETED: '已完成',
}
const statusLabel = computed(() => labels[props.module.displayStatus])
const progressPercent = computed(() => {
  if (!props.module.totalRequiredNodes) return 0
  return Math.min(
    100,
    Math.round((props.module.completedRequiredNodes / props.module.totalRequiredNodes) * 100),
  )
})
</script>

<style scoped>
.roadmap-module-card {
  height: 100%;
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  background: var(--color-surface);
  box-shadow: var(--shadow);
  overflow: hidden;
  transition: border-color 0.16s, transform 0.16s;
}
.roadmap-module-card:hover { border-color: var(--color-primary); transform: translateY(-1px); }
.roadmap-module-card a { display: grid; gap: 8px; min-height: 100%; padding: 16px 18px; color: var(--color-text); }
.roadmap-module-card a:hover { background: #fafbff; }
.roadmap-module-card a:focus-visible { outline: 3px solid rgba(79, 70, 229, 0.28); outline-offset: -3px; }
.roadmap-module-card__topline { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 12px; font-weight: 700; }
.roadmap-module-card__index { color: var(--color-primary); letter-spacing: 0.03em; }
.roadmap-module-card__status { padding: 2px 8px; border-radius: 999px; background: var(--color-primary-soft); color: var(--color-primary); font-size: 11px; }
.roadmap-module-card__status.is-locked { background: #eef1f6; color: var(--color-text-secondary); }
.roadmap-module-card__status.is-completed { background: #ecfdf5; color: #047857; }
.roadmap-module-card h3 { margin: 0; font-size: 16px; line-height: 1.4; }
.roadmap-module-card__desc { margin: 0; color: var(--color-text-secondary); font-size: 12.5px; line-height: 1.55; }
.roadmap-module-card__meter { display: grid; gap: 5px; font-size: 12px; color: var(--color-text-secondary); }
.roadmap-module-card__track { height: 5px; border-radius: 999px; background: #eceef4; overflow: hidden; }
.roadmap-module-card__fill { height: 100%; border-radius: 999px; background: var(--color-primary); }
.roadmap-module-card__milestone { margin: 0; color: #5b6275; font-size: 12px; }
.roadmap-module-card--compact a { padding: 13px 15px; gap: 6px; }
</style>
