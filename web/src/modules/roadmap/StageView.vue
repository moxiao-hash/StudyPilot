<template>
  <main class="page stage-page">
    <LoadingBlock v-if="loading" text="正在加载路线阶段…" />
    <section v-else-if="notFound" class="card stage-state">
      <h1>未找到该路线阶段</h1>
      <p>它可能已经调整，或不属于当前学习路线。</p>
      <RouterLink class="btn btn-secondary" to="/roadmap">返回路线</RouterLink>
    </section>
    <section v-else-if="error" class="card stage-state" role="alert">
      <h1>阶段加载失败</h1>
      <p>请检查网络后重试。</p>
      <button class="btn btn-secondary" :disabled="loading" @click="loadStage">重试</button>
    </section>
    <template v-else-if="stage">
      <RouterLink class="stage-back" to="/roadmap">← 返回学习路线</RouterLink>

      <header class="stage-hero">
        <div class="stage-hero__head">
          <p class="stage-hero__kicker">
            阶段 {{ stage.order }} · 必修进度 {{ stage.completedRequiredNodes }} / {{ stage.totalRequiredNodes }}
          </p>
          <h1>{{ stage.title }}</h1>
          <p class="stage-hero__desc">{{ stage.description }}</p>
        </div>
        <div class="stage-hero__aside">
          <div class="stage-progress-card">
            <div class="stage-progress-card__top">
              <strong>{{ stageProgressPercent }}%</strong>
              <span>{{ stage.nodes.length }} 个节点<template v-if="stageVideoCount"> · {{ stageVideoCount }} 讲视频</template></span>
            </div>
            <div class="stage-progress-track" aria-hidden="true">
              <div class="stage-progress-fill" :style="{ width: `${stageProgressPercent}%` }" />
            </div>
          </div>
          <p class="stage-project">毕业项目：<strong>{{ stage.graduationProjectTitle }}</strong></p>
        </div>
      </header>

      <section v-if="orderedModules.length" aria-labelledby="stage-modules-title">
        <h2 id="stage-modules-title">学习模块大纲</h2>
        <ol class="stage-modules" data-testid="stage-modules">
          <li v-for="item in orderedModules" :key="item.id" class="stage-module-card">
            <RouterLink :to="{ name: 'roadmap-module', params: { id: item.id } }">
              <div class="stage-module-card__top">
                <span>模块 {{ item.order }} · {{ statusLabel(item.displayStatus) }}</span>
                <span v-if="moduleVideoCount(item.id)">含 {{ moduleVideoCount(item.id) }} 讲视频</span>
              </div>
              <h3>{{ item.title }}</h3>
              <p>{{ item.description }}</p>
              <div class="stage-module-card__progress">
                <span>{{ item.completedRequiredNodes }} / {{ item.totalRequiredNodes }} 个必修节点</span>
                <span>里程碑：{{ item.milestoneNodeCode }}</span>
              </div>
            </RouterLink>
          </li>
        </ol>
      </section>

      <section v-else aria-labelledby="stage-nodes-title" data-testid="stage-nodes">
        <h2 id="stage-nodes-title">学习节点</h2>
        <ol class="stage-nodes">
          <li v-for="item in stage.nodes" :key="item.id"><RoadmapNodeCard :node="item" /></li>
        </ol>
      </section>
    </template>
  </main>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import LoadingBlock from '@/components/LoadingBlock.vue'
import { useBusinessDataRefresh } from '@/composables/useBusinessDataRefresh'
import { roadmapApi } from '@/services/roadmap'
import type { RoadmapDisplayStatus, RoadmapStage } from '@/types/roadmap'
import RoadmapNodeCard from './components/RoadmapNodeCard.vue'

const route = useRoute()
const stage = ref<RoadmapStage | null>(null)
const loading = ref(false)
const error = ref(false)
const notFound = ref(false)
let requestSequence = 0
let active = true

const orderedModules = computed(() => [...(stage.value?.modules ?? [])]
  .sort((left, right) => left.order - right.order))

const stageProgressPercent = computed(() => {
  if (!stage.value?.totalRequiredNodes) return 0
  return Math.min(
    100,
    Math.round((stage.value.completedRequiredNodes / stage.value.totalRequiredNodes) * 100),
  )
})

const stageVideoCount = computed(() =>
  (stage.value?.nodes ?? []).reduce((sum, item) => sum + (item.videoResources?.length ?? 0), 0))

const statusLabels: Record<RoadmapDisplayStatus, string> = {
  LOCKED: '已锁定', AVAILABLE: '可开始', SCHEDULED: '已排期', IN_PROGRESS: '学习中',
  QUIZ_PENDING: '待测验', REVIEW_REQUIRED: '待复习', COMPLETED: '已完成',
}

function statusLabel(status: RoadmapDisplayStatus) {
  return statusLabels[status]
}

function moduleVideoCount(moduleId: string): number {
  const nodes = stage.value?.nodes ?? []
  return nodes
    .filter((item) => item.id.includes(moduleId))
    .reduce((sum, item) => sum + (item.videoResources?.length ?? 0), 0)
}

function isNotFound(value: unknown) {
  return (value as { response?: { status?: number } })?.response?.status === 404
}

async function loadStage() {
  if (!active) return
  const id = String(route.params.id ?? '')
  const sequence = ++requestSequence
  loading.value = true
  error.value = false
  notFound.value = false
  stage.value = null
  try {
    const result = await roadmapApi.getStage(id)
    if (active && sequence === requestSequence) stage.value = result
  } catch (cause) {
    if (!active || sequence !== requestSequence) return
    if (isNotFound(cause)) notFound.value = true
    else error.value = true
  } finally {
    if (active && sequence === requestSequence) loading.value = false
  }
}

watch(() => route.params.id, loadStage, { immediate: true })
useBusinessDataRefresh(() => loadStage())
onBeforeUnmount(() => {
  active = false
  requestSequence += 1
})
</script>

<style scoped>
.stage-page { max-width: 980px; }
.stage-back { display: inline-block; margin-bottom: 16px; font-size: 13px; }
.stage-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(240px, 1fr);
  gap: 24px;
  align-items: start;
  padding: 28px;
  margin-bottom: 28px;
  border-radius: 16px;
  background: radial-gradient(circle at 90% 10%, rgba(99, 102, 241, 0.28), transparent 42%), #171b29;
  color: #fff;
}
.stage-hero__kicker { margin: 0 0 8px; color: #a5b4fc; font-size: 12px; font-weight: 700; }
.stage-hero h1 { max-width: 760px; margin: 0; font-size: clamp(24px, 3.6vw, 34px); letter-spacing: -0.025em; }
.stage-hero__desc { margin: 12px 0 0; color: #cbd5e1; font-size: 14.5px; line-height: 1.65; }
.stage-hero__aside { display: grid; gap: 12px; }
.stage-progress-card { padding: 14px 16px; border: 1px solid #30374d; border-radius: 12px; background: rgba(255, 255, 255, 0.05); }
.stage-progress-card__top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.stage-progress-card__top strong { font-size: 22px; color: #fff; }
.stage-progress-card__top span { color: #cbd5e1; font-size: 12px; }
.stage-progress-track { height: 7px; border-radius: 999px; background: rgba(255, 255, 255, 0.14); overflow: hidden; }
.stage-progress-fill { height: 100%; border-radius: 999px; background: #818cf8; }
.stage-project {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid rgba(165, 180, 252, 0.35);
  border-radius: 10px;
  background: rgba(99, 102, 241, 0.16);
  color: #e2e8f0;
  font-size: 13px;
  line-height: 1.5;
}
.stage-project strong { color: #fff; }
.stage-page h2 { margin-bottom: 14px; font-size: 18px; }
.stage-nodes,
.stage-modules { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; }
.stage-modules a {
  display: grid;
  gap: 8px;
  height: 100%;
  padding: 18px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  background: var(--color-surface);
  color: var(--color-text);
  box-shadow: var(--shadow);
  transition: border-color 0.15s, transform 0.15s;
}
.stage-modules a:hover { border-color: var(--color-primary); transform: translateY(-1px); }
.stage-modules a:focus-visible { outline: 3px solid rgba(79, 70, 229, 0.28); outline-offset: 2px; }
.stage-module-card__top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.stage-module-card__top span { color: var(--color-primary); font-size: 12px; font-weight: 700; }
.stage-modules h3 { margin: 0; font-size: 17px; }
.stage-modules p { margin: 0; color: var(--color-text-secondary); font-size: 13px; line-height: 1.55; }
.stage-module-card__progress { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding-top: 6px; border-top: 1px solid var(--color-border); color: #5b6275; font-size: 12px; }
.stage-state { padding: 40px; }
.stage-state p { color: var(--color-text-secondary); margin: 8px 0 18px; }
@media (max-width: 760px) {
  .stage-hero { grid-template-columns: 1fr; padding: 20px; }
  .stage-nodes, .stage-modules { grid-template-columns: 1fr; }
}
</style>
