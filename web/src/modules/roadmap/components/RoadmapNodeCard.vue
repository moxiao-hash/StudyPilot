<template>
  <article
    class="roadmap-node-card"
    :class="{
      'roadmap-node-card--locked': locked,
      'roadmap-node-card--optional': !node.required,
      'roadmap-node-card--compact': compact,
    }"
  >
    <component
      :is="locked ? 'div' : RouterLink"
      v-bind="locked ? {} : { to: nodeRoute }"
      class="roadmap-node-card__body"
    >
      <div class="roadmap-node-card__topline">
        <span class="roadmap-node-card__order">第 {{ String(node.order).padStart(2, '0') }} 节</span>
        <div class="roadmap-node-card__badges">
          <span v-if="node.videoResources?.length" class="roadmap-node-card__video">
            含 {{ node.videoResources.length }} 讲视频
          </span>
          <span class="roadmap-node-card__status" :class="`is-${node.displayStatus.toLowerCase()}`">
            {{ statusLabel }}
          </span>
        </div>
      </div>
      <h3>{{ node.title }}</h3>
      <p v-if="!compact && node.objectives?.length" class="roadmap-node-card__objective">
        {{ node.objectives[0] }}
      </p>
      <p v-if="!compact" class="roadmap-node-card__meta">
        {{ node.estimatedMinutes }} 分钟学习 · {{ node.practiceMinutes }} 分钟实践
        <span aria-hidden="true"> · </span>{{ node.required ? '必修' : '选修' }}
        <span aria-hidden="true"> · </span>{{ node.difficulty }}
      </p>
      <p v-if="lockedReason" class="roadmap-node-card__locked-reason">{{ lockedReason }}</p>
    </component>
  </article>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { RoadmapNode } from '@/types/roadmap'

const props = withDefaults(defineProps<{
  node: RoadmapNode
  compact?: boolean
  moduleId?: string
}>(), { compact: false })

const statusLabels: Record<RoadmapNode['displayStatus'], string> = {
  LOCKED: '已锁定',
  AVAILABLE: '可开始',
  SCHEDULED: '已排期',
  IN_PROGRESS: '学习中',
  QUIZ_PENDING: '待测验',
  REVIEW_REQUIRED: '待复习',
  COMPLETED: '已完成',
}

const locked = computed(() => props.node.displayStatus === 'LOCKED')
const nodeRoute = computed(() => ({
  name: 'roadmap-node',
  params: { id: props.node.id },
  query: props.moduleId ? { moduleId: props.moduleId } : {},
}))
const statusLabel = computed(() => statusLabels[props.node.displayStatus])
const lockedReason = computed(() => locked.value
  ? `完成前置节点后解锁：${props.node.prerequisiteCodes.join('、')}`
  : '')
</script>

<style scoped>
.roadmap-node-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  background: var(--color-surface);
  box-shadow: var(--shadow);
  overflow: hidden;
  transition: border-color 0.15s, transform 0.15s;
}

.roadmap-node-card:not(.roadmap-node-card--locked):hover {
  border-color: var(--color-primary);
  transform: translateY(-1px);
}
.roadmap-node-card--optional { border-style: dashed; }
.roadmap-node-card--locked { background: #f8f9fc; box-shadow: none; }

.roadmap-node-card__body {
  display: grid;
  gap: 7px;
  min-height: 100%;
  padding: 16px 18px;
  color: var(--color-text);
}

a.roadmap-node-card__body { transition: border-color 0.15s, background 0.15s; }
a.roadmap-node-card__body:hover { background: #fafbff; }
a.roadmap-node-card__body:focus-visible {
  outline: 3px solid rgba(79, 70, 229, 0.28);
  outline-offset: -3px;
}

.roadmap-node-card__topline {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  color: var(--color-text-secondary);
  font-size: 12px;
  font-weight: 650;
  letter-spacing: 0.03em;
}

.roadmap-node-card__badges { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.roadmap-node-card__order { font-variant-numeric: tabular-nums; color: #5b6275; }
.roadmap-node-card__video {
  padding: 2px 7px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4338ca;
  font-size: 11px;
  font-weight: 650;
}
.roadmap-node-card__status {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-size: 11px;
}
.roadmap-node-card__status.is-locked { background: #eef1f6; color: var(--color-text-secondary); }
.roadmap-node-card__status.is-completed { background: #ecfdf5; color: #047857; }

h3 { margin: 0; font-size: 15.5px; font-weight: 680; line-height: 1.4; }
.roadmap-node-card__objective {
  margin: 0;
  color: #4b5563;
  font-size: 12.5px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.roadmap-node-card__meta,
.roadmap-node-card__locked-reason {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: 12px;
  line-height: 1.55;
}
.roadmap-node-card__locked-reason { color: #7a5312; }
.roadmap-node-card--compact .roadmap-node-card__body { padding: 12px 14px; gap: 5px; }

@media (prefers-reduced-motion: reduce) {
  a.roadmap-node-card__body,
  .roadmap-node-card { transition: none; transform: none; }
}
</style>
