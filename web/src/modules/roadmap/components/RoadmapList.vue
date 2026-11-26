<template>
  <section id="roadmap-list" class="roadmap-list" aria-label="学习路线列表">
    <ol>
      <li v-for="stage in stages" :key="stage.id" class="roadmap-list__stage">
        <header class="roadmap-list__stage-summary">
          <p class="roadmap-list__stage-kicker">
            阶段 {{ stage.order }} · {{ stage.completedRequiredNodes }}/{{ stage.totalRequiredNodes }} 必修完成
          </p>
          <h2>
            <RouterLink :to="{ name: 'roadmap-stage', params: { id: stage.id } }">{{ stage.title }}</RouterLink>
          </h2>
          <p class="roadmap-list__stage-desc">{{ stage.description }}</p>
          <p class="roadmap-list__stage-project">毕业项目：{{ stage.graduationProjectTitle }}</p>
          <div class="roadmap-list__stage-meta">
            <span>{{ stage.modules?.length ? `${stage.modules.length} 个模块` : `${stage.nodes.length} 个节点` }}</span>
            <span v-if="videoCount(stage) > 0">· 含 {{ videoCount(stage) }} 讲教学视频</span>
          </div>
          <RouterLink class="roadmap-list__stage-link" :to="{ name: 'roadmap-stage', params: { id: stage.id } }">
            进入阶段大纲 →
          </RouterLink>
        </header>
        <ol class="roadmap-list__nodes">
          <template v-if="stage.modules?.length">
            <li v-for="item in stage.modules" :key="item.id">
              <RoadmapModuleCard :module="item" compact />
            </li>
          </template>
          <template v-else>
            <li v-for="item in stage.nodes" :key="item.id">
              <RoadmapNodeCard :node="item" compact />
            </li>
          </template>
        </ol>
      </li>
    </ol>
  </section>
</template>

<script setup lang="ts">
import { RouterLink } from 'vue-router'
import RoadmapNodeCard from './RoadmapNodeCard.vue'
import RoadmapModuleCard from './RoadmapModuleCard.vue'
import type { RoadmapStage } from '@/types/roadmap'

defineProps<{ stages: RoadmapStage[] }>()

function videoCount(stage: RoadmapStage): number {
  return stage.nodes.reduce((sum, node) => sum + (node.videoResources?.length ?? 0), 0)
}
</script>

<style scoped>
.roadmap-list > ol,
.roadmap-list__nodes { margin: 0; padding: 0; list-style: none; }
.roadmap-list > ol { display: grid; gap: 22px; }
.roadmap-list__stage {
  display: grid;
  grid-template-columns: minmax(220px, 0.85fr) minmax(0, 2fr);
  gap: 24px;
  padding: 20px;
  border: 1px solid var(--color-border);
  border-radius: 14px;
  background: var(--color-surface);
  box-shadow: var(--shadow);
}
.roadmap-list__stage-summary { display: grid; align-content: start; gap: 8px; }
.roadmap-list__stage-kicker { margin: 0; color: var(--color-primary); font-size: 12px; font-weight: 700; }
.roadmap-list__stage h2 { margin: 0; font-size: 18px; line-height: 1.35; }
.roadmap-list__stage h2 a { color: var(--color-text); }
.roadmap-list__stage h2 a:hover { color: var(--color-primary); }
.roadmap-list__stage-desc { margin: 0; color: var(--color-text-secondary); font-size: 13px; line-height: 1.55; }
.roadmap-list__stage-project {
  margin: 2px 0 0;
  padding: 8px 10px;
  border-left: 3px solid var(--color-primary);
  border-radius: 6px;
  background: var(--color-primary-soft);
  color: #3730a3;
  font-size: 12px;
  font-weight: 600;
}
.roadmap-list__stage-meta { display: flex; flex-wrap: wrap; gap: 6px; color: var(--color-text-secondary); font-size: 12px; }
.roadmap-list__stage-link { margin-top: 4px; color: var(--color-primary); font-size: 13px; font-weight: 650; }
.roadmap-list__nodes { display: grid; gap: 10px; align-content: start; }
@media (max-width: 700px) {
  .roadmap-list__stage { grid-template-columns: 1fr; gap: 14px; padding: 16px; }
}
</style>
