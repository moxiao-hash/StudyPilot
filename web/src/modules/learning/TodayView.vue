<template>
  <div class="page">
    <div class="page-header">
      <div><h1 class="page-title">今日任务</h1><p class="page-subtitle"><input v-model="date" type="date" class="input date-input" @change="load" /><span v-if="date === today" style="margin-left: 8px">今天</span></p></div>
    </div>

    <section class="card roadmap-today" aria-labelledby="roadmap-today-title">
      <div class="roadmap-header">
        <div class="roadmap-heading">
          <h2 id="roadmap-today-title">今日路线学习</h2>
          <p class="muted">按每日容量排期，打卡后生成测验。</p>
        </div>
        <RouterLink to="/roadmap" class="btn btn-secondary btn-sm">查看完整路线</RouterLink>
      </div>
      <LoadingBlock v-if="scheduleLoading" text="正在读取路线安排…" />
      <p v-else-if="scheduleError" class="field-error" role="alert">{{ scheduleError }}</p>
      <p v-else-if="roadmapItems.length === 0" class="muted roadmap-empty">该日期没有路线学习节点。</p>
      <ol v-else class="roadmap-list">
        <li v-for="item in roadmapItems" :key="item.id" class="roadmap-item">
          <div>
            <RouterLink :to="{ name: 'roadmap-node', params: { id: item.nodeId } }"><strong>{{ item.title }}</strong></RouterLink>
            <p class="muted">{{ item.nodeCode }} · {{ item.plannedMinutes }} 分钟 · {{ scheduleStatusLabel(item.status) }}</p>
          </div>
          <div class="roadmap-actions">
            <RouterLink
              :to="{ name: 'roadmap-node', params: { id: item.nodeId } }"
              :class="['btn', 'btn-sm', item.status === 'COMPLETED' ? 'btn-secondary' : 'btn-primary']"
            >{{ scheduleStartLabels[item.status] }}</RouterLink>
            <span v-if="quizBusy(item.nodeId)" role="status" aria-live="polite">生成中…</span>
            <RouterLink v-if="roadmapQuizzes[item.nodeId]?.quizId" class="btn btn-primary btn-sm" :to="{ name: 'quiz', params: { id: roadmapQuizzes[item.nodeId]!.quizId } }">{{ roadmapQuizzes[item.nodeId]?.status === 'FAILED' ? '再次作答' : '开始测验' }}</RouterLink>
            <RouterLink v-if="roadmapQuizzes[item.nodeId]?.latestAttemptId" class="btn btn-secondary btn-sm" :to="{ name: 'attempt', params: { id: roadmapQuizzes[item.nodeId]!.latestAttemptId } }">查看解析</RouterLink>
            <button v-if="roadmapQuizzes[item.nodeId]?.status === 'FAILED' || roadmapQuizzes[item.nodeId]?.generation.status === 'FAILED'" class="btn btn-secondary btn-sm" data-testid="today-retry-quiz" :disabled="retryingNodes[item.nodeId]" @click="retryQuiz(item.nodeId)">{{ retryingNodes[item.nodeId] ? '正在重试…' : '重新测验' }}</button>
          </div>
        </li>
      </ol>
    </section>

    <div v-if="summary" class="card summary-card">
      <div class="row"><div><strong>{{ summary.done }}/{{ summary.total }}</strong><span class="muted"> 已完成 · 预估总计 {{ formatMinutes(summary.estimated) }}</span></div><span class="spacer" /><span v-if="summary.total > 0 && summary.done === summary.total" class="badge badge-success">全部完成 🎉</span></div>
      <div class="progress-track" style="margin-top: 10px"><div class="progress-fill" :style="{ width: summary.progress + '%' }" /></div>
    </div>
    <div class="card" style="margin-top: 16px">
      <LoadingBlock v-if="loading" /><ErrorState v-else-if="error" :message="error" @retry="load" />
      <EmptyState v-else-if="tasks.length === 0" icon="🌤️" :title="date === today ? '今天没有传统计划任务' : '该日期没有传统计划任务'" description="路线学习仍可在上方继续；也可以到计划详情页添加任务。"><RouterLink to="/plans" class="btn btn-primary">查看学习计划</RouterLink></EmptyState>
      <TaskList v-else :tasks="tasks" :resolve-start-link="resolveTaskStartLink" show-quiz-gen @changed="load" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { getActivePinia } from 'pinia'
import { learningApi } from '@/services/current/learning'
import { describeError } from '@/services/http'
import { roadmapApi } from '@/services/roadmap'
import { addDays, formatMinutes, todayString } from '@/utils/datetime'
import type { LearningTask } from '@/types/api'
import type { RoadmapNode, RoadmapNodeQuiz, RoadmapScheduleItem } from '@/types/roadmap'
import { useUiActionAdapterStore, type PageAdapters } from '@/stores/uiActionAdapter'
import EmptyState from '@/components/EmptyState.vue'
import ErrorState from '@/components/ErrorState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import TaskList from '@/components/TaskList.vue'

const uiActionAdapterStore = getActivePinia() ? useUiActionAdapterStore() : null
const today = todayString()
const date = ref(today)
const tasks = ref<LearningTask[]>([])
const roadmapNodes = ref<Pick<RoadmapNode, 'id' | 'title' | 'code'>[] | null>(null)
const roadmapItems = ref<RoadmapScheduleItem[]>([])
const roadmapQuizzes = ref<Record<string, RoadmapNodeQuiz>>({})
const retryingNodes = ref<Record<string, boolean>>({})
const loading = ref(true)
const scheduleLoading = ref(true)
const error = ref('')
const scheduleError = ref('')
let requestSequence = 0
let active = true
let pollTimer: ReturnType<typeof setTimeout> | null = null

const pageAdapters: PageAdapters = {
  routeKey: 'TODAY',
  resourceManager: {
    refresh: async (resourceKey: string) => {
      if (!active) {
        throw new Error('组件已卸载，无法刷新资源 (inactive)')
      }
      if (resourceKey !== 'TODAY_TASKS') {
        throw new Error(`不支持刷新的资源: ${resourceKey}`)
      }
      return await reloadCurrentDate()
    },
  },
}

const summary = computed(() => {
  if (tasks.value.length === 0) return null
  const total = tasks.value.length
  const done = tasks.value.filter((task) => task.status === 'COMPLETED').length
  const estimated = tasks.value.reduce((sum, task) => sum + task.estimatedMinutes, 0)
  return { total, done, estimated, progress: Math.round((done / total) * 100) }
})

const scheduleStartLabels: Record<RoadmapScheduleItem['status'], string> = {
  PLANNED: '开始学习',
  STARTED: '继续学习',
  COMPLETED: '查看节点',
}

function normalizeMatchText(value: string) {
  return value.trim().toLowerCase()
}

function resolveTaskStartLink(task: LearningTask) {
  const nodes = roadmapNodes.value ?? []
  const title = normalizeMatchText(task.title)
  const knowledgePoint = normalizeMatchText(task.knowledgePoint ?? '')
  let node = nodes.find((candidate) => candidate.title === title)

  if (!node && knowledgePoint) {
    node = nodes.find((candidate) => candidate.title === knowledgePoint || candidate.code === knowledgePoint)
    if (!node) {
      let closestTitleDistance = Infinity
      for (const candidate of nodes) {
        const matches = [candidate.title, candidate.code].some((text) =>
          text && (text.includes(knowledgePoint) || knowledgePoint.includes(text)),
        )
        const titleDistance = Math.abs(candidate.title.length - knowledgePoint.length)
        if (matches && titleDistance < closestTitleDistance) {
          closestTitleDistance = titleDistance
          node = candidate
        }
      }
    }
  }

  if (node) {
    return {
      to: { name: 'roadmap-node', params: { id: node.id } },
      label: task.status === 'TODO' ? '开始学习' : '查看节点',
    }
  }
  if (task.sourceAttemptId) {
    return { to: { name: 'attempt', params: { id: task.sourceAttemptId } }, label: '开始复习' }
  }
  return { to: { name: 'roadmap' }, label: '开始学习' }
}

function scheduleStatusLabel(status: RoadmapScheduleItem['status']) {
  return { PLANNED: '待学习', STARTED: '学习中', COMPLETED: '已完成' }[status]
}
function quizBusy(nodeId: string) {
  const state = roadmapQuizzes.value[nodeId]
  return state?.status === 'GENERATING' || state?.status === 'EVALUATING' || state?.generation.status === 'PENDING' || state?.generation.status === 'LEASED'
}
function isNotFound(value: unknown) {
  return (value as { response?: { status?: number } })?.response?.status === 404
}
function stopPolling() {
  if (pollTimer !== null) clearTimeout(pollTimer)
  pollTimer = null
}
function scheduleQuizPoll(sequence: number) {
  stopPolling()
  if (roadmapItems.value.some((item) => quizBusy(item.nodeId))) pollTimer = setTimeout(() => void loadRoadmapQuizzes(sequence), 2500)
}
async function loadRoadmapQuizzes(sequence: number) {
  const entries = await Promise.all(roadmapItems.value.map(async (item) => {
    try { return [item.nodeId, await roadmapApi.getNodeQuiz(item.nodeId)] as const }
    catch (cause) { if (isNotFound(cause)) return null; throw cause }
  }))
  if (!active || sequence !== requestSequence) return
  roadmapQuizzes.value = Object.fromEntries(entries.filter((entry): entry is NonNullable<typeof entry> => entry !== null))
  scheduleQuizPoll(sequence)
}
async function loadSchedule(sequence: number, selectedDate: string): Promise<void> {
  try {
    const schedule = await roadmapApi.getSchedule(selectedDate, addDays(selectedDate, 6))
    if (!active || sequence !== requestSequence) return
    roadmapItems.value = schedule.days.find((day) => day.date === selectedDate)?.items ?? []
    await loadRoadmapQuizzes(sequence)
  } catch (cause) {
    if (!active || sequence !== requestSequence) throw cause
    if (isNotFound(cause)) {
      roadmapItems.value = []
    } else {
      scheduleError.value = describeError(cause)
      throw cause
    }
  } finally {
    if (active && sequence === requestSequence) scheduleLoading.value = false
  }
}
async function loadRoadmapNodes(sequence: number) {
  let nodes = null
  try {
    const map = await roadmapApi.getCurrentMap?.()
    nodes = map?.stages.flatMap((stage) => stage.nodes.map((node) => ({
      id: node.id,
      title: normalizeMatchText(node.title),
      code: normalizeMatchText(node.code),
    }))) ?? null
  } catch {
    // Task links can still use a review attempt or the roadmap overview.
  }
  if (active && sequence === requestSequence) roadmapNodes.value = nodes
}

async function loadTasks(sequence: number, selectedDate: string): Promise<void> {
  try {
    const result = await learningApi.listTasks(selectedDate)
    if (active && sequence === requestSequence) tasks.value = result
  } catch (cause) {
    if (active && sequence === requestSequence) {
      error.value = describeError(cause)
    }
    throw cause
  } finally {
    if (active && sequence === requestSequence) loading.value = false
  }
}
async function retryQuiz(nodeId: string) {
  if (retryingNodes.value[nodeId]) return
  const sequence = requestSequence
  retryingNodes.value[nodeId] = true
  try {
    await roadmapApi.retryNodeQuiz(nodeId, `roadmap-quiz-retry:${nodeId}:${crypto.randomUUID()}`)
    if (active && sequence === requestSequence) await loadRoadmapQuizzes(sequence)
  } catch (cause) {
    if (active && sequence === requestSequence) scheduleError.value = describeError(cause)
  } finally {
    if (active && sequence === requestSequence) retryingNodes.value[nodeId] = false
  }
}
async function reloadCurrentDate(): Promise<boolean> {
  if (!active) {
    throw new Error('组件已卸载，无法刷新资源 (inactive)')
  }
  const sequence = ++requestSequence
  const selectedDate = date.value
  stopPolling()
  loading.value = true
  scheduleLoading.value = true
  error.value = ''
  scheduleError.value = ''
  tasks.value = []
  roadmapItems.value = []
  roadmapQuizzes.value = {}
  retryingNodes.value = {}

  void loadRoadmapNodes(sequence)
  let invocationError: unknown = null
  await Promise.all([
    loadTasks(sequence, selectedDate).catch((err) => {
      invocationError = invocationError ?? err
    }),
    loadSchedule(sequence, selectedDate).catch((err) => {
      invocationError = invocationError ?? err
    }),
  ])

  if (!active || sequence !== requestSequence) {
    throw new Error('Load was canceled or superseded by a newer request')
  }

  if (invocationError) {
    throw invocationError
  }

  return true
}

function load() {
  void reloadCurrentDate().catch(() => {
    // Non-adapter trigger (e.g. initial mount or date input change) sets error ref internally
  })
}

onMounted(() => {
  uiActionAdapterStore?.register(pageAdapters)
  load()
})
onBeforeUnmount(() => {
  active = false
  requestSequence += 1
  stopPolling()
  uiActionAdapterStore?.unregister('TODAY', pageAdapters)
})
</script>

<style scoped>
.summary-card { margin-top: 16px; background: linear-gradient(135deg, #eef0fe, #f8f7ff); }
.date-input { width: auto; display: inline-block; padding: 4px 8px; }
.roadmap-today { padding: 12px 16px; margin-bottom: 12px; }
.roadmap-header,
.roadmap-heading { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; }
.roadmap-header { justify-content: space-between; }
.roadmap-heading h2 { margin: 0; font-size: 15px; }
.roadmap-heading p { margin: 0; font-size: 13px; }
.roadmap-empty { margin: 8px 0 0; font-size: 13px; }
.roadmap-list { margin: 8px 0 0; padding: 0; list-style: none; }
.roadmap-item { display: flex; align-items: center; gap: 8px 12px; justify-content: space-between; padding: 8px 0; border-top: 1px solid var(--color-border); }
.roadmap-item p { margin: 5px 0 0; font-size: 12px; }
.roadmap-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
@media (max-width: 680px) { .roadmap-item { align-items: flex-start; flex-direction: column; } }
</style>
