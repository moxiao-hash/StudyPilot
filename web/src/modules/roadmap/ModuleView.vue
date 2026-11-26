<template>
  <main class="page module-page">
    <LoadingBlock v-if="loading" text="正在加载路线模块…" />
    <section v-else-if="notFound" class="card module-state">
      <h1>未找到该路线模块</h1>
      <p>它可能已经调整，或不属于当前学习路线。</p>
      <RouterLink class="btn btn-secondary" to="/roadmap">返回路线</RouterLink>
    </section>
    <section v-else-if="error" class="card module-state" role="alert">
      <h1>模块加载失败</h1>
      <p>请检查网络后重试。</p>
      <button class="btn btn-secondary" :disabled="loading" @click="loadModule">重试</button>
    </section>
    <template v-else-if="roadmapModule">
      <RouterLink class="module-back" :to="{ name: 'roadmap-stage', params: { id: roadmapModule.stageId } }">
        ← 返回所属阶段
      </RouterLink>

      <header class="module-hero">
        <div>
          <p class="module-hero__kicker">
            模块 {{ roadmapModule.order }} · 必修进度 {{ roadmapModule.completedRequiredNodes }} / {{ roadmapModule.totalRequiredNodes }}
          </p>
          <h1>{{ roadmapModule.title }}</h1>
          <p class="module-description">{{ roadmapModule.description }}</p>
        </div>
        <aside class="module-hero__aside">
          <div class="module-progress-card">
            <div class="module-progress-card__top">
              <strong>{{ moduleProgressPercent }}%</strong>
              <span>{{ orderedNodes.length }} 个知识节点<template v-if="moduleVideoCount"> · {{ moduleVideoCount }} 讲视频</template></span>
            </div>
            <div class="module-progress-track" aria-hidden="true">
              <div class="module-progress-fill" :style="{ width: `${moduleProgressPercent}%` }" />
            </div>
          </div>
          <p class="module-milestone">里程碑：<strong>{{ roadmapModule.milestoneNode.title }}</strong></p>
        </aside>
      </header>

      <aside v-if="roadmapModule.displayStatus === 'LOCKED'" class="module-lock" role="status">
        <strong>该模块尚未解锁，请先完成模块前置节点。</strong>
        <span>{{ prerequisiteLabel }}</span>
      </aside>
      <p v-else class="module-prerequisites">{{ prerequisiteLabel }}</p>

      <section aria-labelledby="module-nodes-title">
        <h2 id="module-nodes-title">模块学习章节</h2>
        <ol class="module-nodes" data-testid="module-nodes">
          <li v-for="item in orderedNodes" :key="item.id">
            <RoadmapNodeCard :node="item" :module-id="roadmapModule.id" />
          </li>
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
import type { RoadmapModule } from '@/types/roadmap'
import RoadmapNodeCard from './components/RoadmapNodeCard.vue'

const route = useRoute()
const roadmapModule = ref<RoadmapModule | null>(null)
const loading = ref(false)
const error = ref(false)
const notFound = ref(false)
let requestSequence = 0
let active = true

const orderedNodes = computed(() => [...(roadmapModule.value?.nodes ?? [])]
  .sort((left, right) => left.order - right.order))
const moduleNodeCodes = computed(() => new Set(orderedNodes.value.map((item) => item.code)))
const prerequisiteCodes = computed(() => [...new Set(orderedNodes.value
  .flatMap((item) => item.prerequisiteCodes)
  .filter((code) => !moduleNodeCodes.value.has(code)))])
const prerequisiteLabel = computed(() => prerequisiteCodes.value.length
  ? `模块前置：${prerequisiteCodes.value.join('、')}`
  : '模块前置：无，可直接开始。')
const moduleProgressPercent = computed(() => {
  if (!roadmapModule.value?.totalRequiredNodes) return 0
  return Math.min(
    100,
    Math.round((roadmapModule.value.completedRequiredNodes / roadmapModule.value.totalRequiredNodes) * 100),
  )
})
const moduleVideoCount = computed(() =>
  orderedNodes.value.reduce((sum, item) => sum + (item.videoResources?.length ?? 0), 0))

function isNotFound(value: unknown) {
  return (value as { response?: { status?: number } })?.response?.status === 404
}

async function loadModule() {
  if (!active) return
  const id = String(route.params.id ?? '')
  const sequence = ++requestSequence
  loading.value = true
  error.value = false
  notFound.value = false
  roadmapModule.value = null
  try {
    const result = await roadmapApi.getModule(id)
    if (active && sequence === requestSequence) roadmapModule.value = result
  } catch (cause) {
    if (!active || sequence !== requestSequence) return
    if (isNotFound(cause)) notFound.value = true
    else error.value = true
  } finally {
    if (active && sequence === requestSequence) loading.value = false
  }
}

watch(() => route.params.id, loadModule, { immediate: true })
useBusinessDataRefresh(() => loadModule())
onBeforeUnmount(() => {
  active = false
  requestSequence += 1
})
</script>

<style scoped>
.module-page { max-width: 980px; }
.module-back { display: inline-block; margin-bottom: 16px; font-size: 13px; }
.module-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(240px, 1fr);
  gap: 24px;
  align-items: start;
  padding: 28px;
  border-radius: 16px;
  background: radial-gradient(circle at 90% 10%, rgba(99, 102, 241, 0.28), transparent 42%), #171b29;
  color: #fff;
}
.module-hero__kicker { margin: 0 0 8px; color: #a5b4fc; font-size: 12px; font-weight: 700; }
.module-hero h1 { max-width: 760px; margin: 0; font-size: clamp(24px, 3.6vw, 34px); letter-spacing: -0.025em; }
.module-description { margin: 12px 0 0; color: #cbd5e1; font-size: 14.5px; line-height: 1.65; }
.module-hero__aside { display: grid; gap: 12px; }
.module-progress-card { padding: 14px 16px; border: 1px solid #30374d; border-radius: 12px; background: rgba(255, 255, 255, 0.05); }
.module-progress-card__top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.module-progress-card__top strong { font-size: 22px; color: #fff; }
.module-progress-card__top span { color: #cbd5e1; font-size: 12px; }
.module-progress-track { height: 7px; border-radius: 999px; background: rgba(255, 255, 255, 0.14); overflow: hidden; }
.module-progress-fill { height: 100%; border-radius: 999px; background: #818cf8; }
.module-milestone {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid rgba(165, 180, 252, 0.35);
  border-radius: 10px;
  background: rgba(99, 102, 241, 0.16);
  color: #e2e8f0;
  font-size: 13px;
}
.module-milestone strong { color: #fff; }
.module-lock,
.module-prerequisites { margin: 20px 0 24px; padding: 13px 15px; border-left: 3px solid var(--color-warning); border-radius: 8px; background: var(--color-warning-soft); color: #75510f; }
.module-lock { display: grid; gap: 5px; }
.module-page h2 { margin-bottom: 14px; font-size: 18px; }
.module-nodes { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; }
.module-state { padding: 40px; }
.module-state p { margin: 8px 0 18px; color: var(--color-text-secondary); }
@media (max-width: 760px) {
  .module-hero { grid-template-columns: 1fr; padding: 20px; }
  .module-nodes { grid-template-columns: 1fr; }
}
</style>
