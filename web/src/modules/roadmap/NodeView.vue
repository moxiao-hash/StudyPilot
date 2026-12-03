<template>
  <main class="page node-page">
    <LoadingBlock v-if="loading" text="正在加载学习节点…" />
    <section v-else-if="notFound" class="card node-state">
      <h1>未找到该学习节点</h1>
      <p>它可能已经调整，或不属于当前学习路线。</p>
      <RouterLink class="btn btn-secondary" to="/roadmap">返回路线</RouterLink>
    </section>
    <section v-else-if="error" class="card node-state" role="alert">
      <h1>节点加载失败</h1>
      <p>请检查网络后重试。</p>
      <button class="btn btn-secondary" :disabled="loading" @click="loadNode">重试</button>
    </section>
    <template v-else-if="node">
      <RouterLink
        class="node-back"
        data-testid="node-back"
        :to="moduleId
          ? { name: 'roadmap-module', params: { id: moduleId } }
          : { name: 'roadmap' }"
      >{{ moduleId ? '← 返回所属模块' : '← 返回学习路线' }}</RouterLink>

      <aside v-if="isLegacyNode" class="legacy-roadmap-warning" data-testid="legacy-roadmap-warning">
        <div>
          <strong>这是 V1 历史课程</strong>
          <p>该版本保留用于查看历史记录，不再推荐零基础学习者从这里开始。</p>
        </div>
        <RouterLink class="btn btn-secondary" to="/roadmap">返回路线并升级 V2</RouterLink>
      </aside>

      <header class="node-hero">
        <div class="node-meta">
          <span class="node-meta__pill is-status">{{ statusLabel }}</span>
          <span class="node-meta__pill">{{ node.required ? '必修' : '选修' }}</span>
          <span class="node-meta__pill">{{ node.difficulty }}</span>
          <span class="node-meta__pill">约 {{ node.estimatedMinutes + node.practiceMinutes }} 分钟</span>
          <span v-if="videos.length" class="node-meta__pill is-video">
            含 {{ videos.length }} 讲视频课程
          </span>
        </div>
        <h1>{{ node.title }}</h1>
        <p v-if="node.objectives.length" class="node-hero__summary">{{ node.objectives[0] }}</p>
        <p class="node-gate">打卡、测验和必交成果全部满足后才完成节点</p>
      </header>

      <div class="node-workspace">
        <aside class="node-rail" aria-label="节点学习导航">
          <p class="node-rail__title">节点学习路径</p>
          <ol class="node-rail__steps">
            <li>
              <a href="#node-objectives">
                <span>01</span>
                <strong>学习目标</strong>
              </a>
            </li>
            <li>
              <a href="#node-self-study">
                <span>02</span>
                <strong>自主学习<template v-if="videos.length">（{{ videos.length }} 讲）</template></strong>
              </a>
            </li>
            <li>
              <a href="#node-checkin">
                <span>03</span>
                <strong>总结打卡</strong>
              </a>
            </li>
            <li>
              <a href="#node-quiz">
                <span>04</span>
                <strong>节点测验</strong>
              </a>
            </li>
            <li>
              <a href="#node-artifact">
                <span>05</span>
                <strong>实践成果</strong>
              </a>
            </li>
          </ol>
          <dl class="node-rail__status">
            <div><dt>打卡</dt><dd>{{ node.checkInStatus === 'SUBMITTED' ? '已打卡' : '待打卡' }}</dd></div>
            <div><dt>测验</dt><dd>{{ quizStatusText }}</dd></div>
            <div><dt>成果</dt><dd>{{ artifactLabel }}</dd></div>
          </dl>
        </aside>

        <div class="node-content">
          <section id="node-objectives" class="card node-card" aria-labelledby="objectives-title">
            <p class="node-section-index">01</p>
            <h2 id="objectives-title">学习目标</h2>
            <ul class="node-bullets">
              <li v-for="item in node.objectives" :key="item">{{ item }}</li>
            </ul>
            <div
              id="node-prerequisites"
              data-testid="node-prerequisites"
              class="node-prerequisites"
              aria-labelledby="prerequisites-title"
            >
              <h3 id="prerequisites-title">前置节点</h3>
              <p v-if="node.prerequisiteCodes.length === 0" class="muted">无，可直接开始。</p>
              <ul v-else class="node-bullets">
                <li v-for="code in node.prerequisiteCodes" :key="code">
                  <RouterLink
                    v-if="prerequisiteIds[code]"
                    :to="{ name: 'roadmap-node', params: { id: prerequisiteIds[code] } }"
                  >{{ code }}</RouterLink>
                  <template v-else>
                    <span>{{ code }}</span>
                    <span class="prerequisite-note">
                      — {{ prerequisiteResolution === 'unavailable' ? '前置节点链接暂时无法解析' : '当前路线中未找到该前置节点' }}
                    </span>
                  </template>
                </li>
              </ul>
            </div>
          </section>

          <section id="node-self-study" class="card node-card" aria-labelledby="self-study-title">
            <p class="node-section-index">02</p>
            <h2 id="self-study-title">自主学习</h2>

            <div v-if="activeVideo" id="node-video" class="node-video-block">
              <div class="node-video-block__head">
                <div>
                  <span class="node-video-block__kicker">课程配套视频 · {{ activeVideo.bvid }}</span>
                  <h3>当前播放：P{{ activeVideo.page }} · {{ activeVideo.title }}</h3>
                </div>
                <span class="node-video-block__summary">
                  共 {{ videos.length }} 讲<template v-if="totalVideoMinutes > 0"> · 约 {{ totalVideoMinutes }} 分钟</template>
                </span>
              </div>

              <BilibiliPlayer
                :bvid="activeVideo.bvid"
                :page="activeVideo.page"
                :title="activeVideo.title"
              />

              <div v-if="videos.length > 0" class="video-playlist" data-testid="video-playlist">
                <p class="video-playlist__title">分集选集（点击切换）</p>
                <ol class="video-playlist__list">
                  <li v-for="(ep, index) in videos" :key="`${ep.bvid}-${ep.page}`">
                    <button
                      type="button"
                      data-testid="video-episode-btn"
                      class="video-episode-btn"
                      :class="{ 'is-active': index === activeVideoIndex }"
                      :aria-pressed="index === activeVideoIndex"
                      @click="activeVideoIndex = index"
                    >
                      <span class="video-episode-btn__page">P{{ ep.page }}</span>
                      <span class="video-episode-btn__title">{{ ep.title }}</span>
                      <span v-if="ep.durationSeconds" class="video-episode-btn__duration">
                        {{ formatDuration(ep.durationSeconds) }}
                      </span>
                    </button>
                  </li>
                </ol>
              </div>
            </div>

            <div v-if="node.resources?.length" class="study-subsection">
              <h3>关联资源与文件</h3>
              <ul class="node-bullets">
                <li v-for="resource in node.resources" :key="resource.id">
                  <strong>{{ resource.title }}</strong>
                  <p v-if="resource.description">{{ resource.description }}</p>
                  <RoadmapResourceAccess :resource="resource" />
                </li>
              </ul>
            </div>

            <div class="study-subsection">
              <h3>开发高频点</h3>
              <ul class="node-bullets">
                <li v-for="item in node.highFrequency" :key="item">{{ item }}</li>
              </ul>
            </div>

            <div class="study-subsection study-subsection--warning">
              <h3>常见误区</h3>
              <ul class="node-bullets">
                <li v-for="item in node.commonMistakes" :key="item">{{ item }}</li>
              </ul>
            </div>

            <div class="study-subsection">
              <h3>资源搜索关键词</h3>
              <ul class="node-keywords">
                <li v-for="item in node.searchKeywords" :key="item">{{ item }}</li>
              </ul>
            </div>
          </section>

          <section id="node-checkin" class="card node-card" aria-labelledby="check-in-title">
            <p class="node-section-index">03</p>
            <h2 id="check-in-title">总结打卡</h2>
            <p v-if="node.checkInStatus === 'SUBMITTED'" class="status-success">已提交学习总结。</p>
            <template v-else-if="node.diagnosticMastered">
              <p class="muted">诊断已掌握，可跳过总结，但仍需完成一次快速验证。</p>
              <button
                class="btn btn-primary"
                :disabled="submittingVerification || quizBusy"
                @click="startQuickVerification"
              >
                {{ submittingVerification ? '正在创建…' : '开始快速验证' }}
              </button>
            </template>
            <form v-else class="check-in-form" @submit.prevent="submitCheckIn">
              <label for="check-in-summary">写下至少一个收获、疑问或实践结果</label>
              <textarea
                id="check-in-summary"
                v-model="summary"
                class="textarea"
                rows="4"
                maxlength="1000"
                placeholder="例如：我理解了本节核心概念与常见坑，并独立跑通了示例代码。"
              />
              <p v-if="checkInError" class="field-error" role="alert">{{ checkInError }}</p>
              <button class="btn btn-primary" type="submit" :disabled="submittingCheckIn">
                {{ submittingCheckIn ? '正在打卡…' : '提交总结并打卡' }}
              </button>
            </form>
          </section>

          <section id="node-quiz" class="card node-card" aria-labelledby="quiz-title">
            <p class="node-section-index">04</p>
            <h2 id="quiz-title">节点测验</h2>
            <p v-if="quizLoading" class="muted">正在查询测验状态…</p>
            <p v-else-if="quizBusy" role="status" aria-live="polite" class="quiz-busy">
              测验生成中，请稍候…
            </p>
            <p v-else-if="quizError" class="field-error" role="alert">{{ quizError }}</p>
            <p
              v-else-if="quiz?.generation?.status === 'FAILED'"
              class="field-error"
              role="alert"
              data-testid="quiz-generation-error"
            >
              测试生成错误，原因：{{ quiz.generation.lastError || 'AI 服务暂时不可用，请稍后重试。' }}
            </p>
            <p v-else-if="!quiz" class="muted">完成总结打卡后，将自动生成 5 道测验题。</p>
            <div v-if="quiz" class="quiz-actions">
              <RouterLink
                v-if="quiz.quizId"
                class="btn btn-primary"
                data-testid="start-quiz"
                :to="{ name: 'quiz', params: { id: quiz.quizId } }"
              >{{ quiz.status === 'FAILED' ? '再次作答' : '开始测验' }}</RouterLink>
              <RouterLink
                v-if="quiz.latestAttemptId"
                class="btn btn-secondary"
                data-testid="view-analysis"
                :to="{ name: 'attempt', params: { id: quiz.latestAttemptId } }"
              >查看解析</RouterLink>
              <button
                v-if="quiz.status === 'FAILED' || quiz.generation.status === 'FAILED'"
                class="btn btn-secondary"
                data-testid="retry-quiz"
                :disabled="retryingQuiz"
                @click="retryQuiz"
              >{{ retryingQuiz ? '正在重试…' : '重新测验' }}</button>
            </div>
          </section>

          <section id="node-artifact" class="card node-card" aria-labelledby="artifact-title">
            <p class="node-section-index">05</p>
            <h2 id="artifact-title">实践成果</h2>
            <p v-if="node.artifactStatus === 'NOT_REQUIRED'" class="muted">本节点无需单独提交实践成果。</p>
            <p v-else>当前状态：{{ artifactLabel }}</p>
            <p v-if="node.artifactStatus !== 'NOT_REQUIRED'" class="muted">
              安全 Runner 与成果验收将在下一批接入。
            </p>
          </section>
        </div>
      </div>
    </template>
  </main>
</template>

<script setup lang="ts">
import RoadmapResourceAccess from '@/components/RoadmapResourceAccess.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import LoadingBlock from '@/components/LoadingBlock.vue'
import { useBusinessDataRefresh } from '@/composables/useBusinessDataRefresh'
import { describeError } from '@/services/http'
import { roadmapApi } from '@/services/roadmap'
import type { RoadmapMap, RoadmapNode, RoadmapNodeQuiz } from '@/types/roadmap'
import BilibiliPlayer from './components/BilibiliPlayer.vue'

const route = useRoute()
const moduleId = computed(() => typeof route.query.moduleId === 'string' ? route.query.moduleId : '')
const node = ref<RoadmapNode | null>(null)
const quiz = ref<RoadmapNodeQuiz | null>(null)
const loading = ref(false)
const quizLoading = ref(false)
const error = ref(false)
const notFound = ref(false)
const summary = ref('')
const checkInError = ref('')
const quizError = ref('')
const submittingCheckIn = ref(false)
const submittingVerification = ref(false)
const retryingQuiz = ref(false)
const prerequisiteIds = ref<Record<string, string>>({})
const prerequisiteResolution = ref<'resolved' | 'unavailable'>('unavailable')
const activeVideoIndex = ref(0)
let requestSequence = 0
let quizRequestSequence = 0
let pollTimer: ReturnType<typeof setTimeout> | null = null
let active = true

const labels: Record<RoadmapNode['displayStatus'], string> = {
  LOCKED: '已锁定', AVAILABLE: '可开始', SCHEDULED: '已排期', IN_PROGRESS: '学习中',
  QUIZ_PENDING: '待测验', REVIEW_REQUIRED: '待复习', COMPLETED: '已完成',
}
const artifactLabels: Record<RoadmapNode['artifactStatus'], string> = {
  NOT_REQUIRED: '无需提交', MISSING: '待提交', SUBMITTED: '待验收', ACCEPTED: '已通过', REJECTED: '需修改',
}
const quizLabels: Record<RoadmapNode['quizStatus'], string> = {
  NOT_GENERATED: '未生成',
  GENERATING: '生成中',
  READY: '待作答',
  EVALUATING: '判分中',
  PASSED: '已通过',
  FAILED: '未通过',
  PARTIALLY_GRADED: '部分判分',
}

const statusLabel = computed(() => node.value ? labels[node.value.displayStatus] : '')
const artifactLabel = computed(() => node.value ? artifactLabels[node.value.artifactStatus] : '')
const quizStatusText = computed(() => node.value ? quizLabels[node.value.quizStatus] : '')
const isLegacyNode = computed(() => node.value?.id.includes('studypilot-java-ai-v1-') ?? false)
const videos = computed(() => node.value?.videoResources ?? [])
const activeVideo = computed(() => videos.value[activeVideoIndex.value] ?? videos.value[0] ?? null)
const totalVideoMinutes = computed(() => {
  const seconds = videos.value.reduce((sum, item) => sum + (item.durationSeconds ?? 0), 0)
  return seconds > 0 ? Math.round(seconds / 60) : 0
})
const quizBusy = computed(() => quiz.value?.status === 'GENERATING' || quiz.value?.status === 'EVALUATING'
  || quiz.value?.generation.status === 'PENDING' || quiz.value?.generation.status === 'LEASED')

function formatDuration(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = seconds % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

function isNotFound(value: unknown) {
  return (value as { response?: { status?: number } })?.response?.status === 404
}

function operationKey(prefix: string, nodeId: string) {
  return `${prefix}:${nodeId}:${crypto.randomUUID()}`
}

function stopPolling() {
  if (pollTimer !== null) clearTimeout(pollTimer)
  pollTimer = null
}

async function loadNode() {
  if (!active) return
  const id = String(route.params.id ?? '')
  const sequence = ++requestSequence
  stopPolling()
  loading.value = true
  error.value = false
  notFound.value = false
  node.value = null
  quiz.value = null
  summary.value = ''
  checkInError.value = ''
  quizError.value = ''
  prerequisiteIds.value = {}
  prerequisiteResolution.value = 'unavailable'
  activeVideoIndex.value = 0
  try {
    const result = await roadmapApi.getNode(id)
    if (!active || sequence !== requestSequence) return
    node.value = result
    activeVideoIndex.value = 0
    loading.value = false
    void loadQuiz(id, sequence, true)
    if (result.prerequisiteCodes.length > 0) void resolvePrerequisites(sequence)
  } catch (cause) {
    if (!active || sequence !== requestSequence) return
    if (isNotFound(cause)) notFound.value = true
    else error.value = true
    loading.value = false
  }
}

async function loadQuiz(nodeId: string, nodeSequence: number, initial = false, fromPoll = false) {
  if (!active || nodeSequence !== requestSequence) return
  const quizSequence = ++quizRequestSequence
  if (initial) quizLoading.value = true
  try {
    const result = await roadmapApi.getNodeQuiz(nodeId)
    if (!active || nodeSequence !== requestSequence || quizSequence !== quizRequestSequence) return
    quiz.value = result
    quizError.value = ''
    if (quizBusy.value) schedulePoll(nodeId, nodeSequence)
    else if (fromPoll && node.value) void refreshNodeSnapshot(nodeId, nodeSequence)
  } catch (cause) {
    if (!active || nodeSequence !== requestSequence || quizSequence !== quizRequestSequence) return
    if (isNotFound(cause)) quiz.value = null
    else quizError.value = describeError(cause)
  } finally {
    if (active && nodeSequence === requestSequence && quizSequence === quizRequestSequence) quizLoading.value = false
  }
}

function schedulePoll(nodeId: string, sequence: number) {
  stopPolling()
  pollTimer = setTimeout(() => void loadQuiz(nodeId, sequence, false, true), 2000)
}

async function refreshNodeSnapshot(nodeId: string, sequence: number) {
  try {
    const result = await roadmapApi.getNode(nodeId)
    if (active && sequence === requestSequence) node.value = result
  } catch {
    // Quiz actions remain usable if this optional progress refresh fails.
  }
}

async function submitCheckIn() {
  if (!node.value || submittingCheckIn.value) return
  const trimmed = summary.value.trim()
  if (trimmed.length < 10) {
    checkInError.value = '请至少写 10 个字，记录一个收获、疑问或实践结果。'
    return
  }
  const nodeId = node.value.id
  const sequence = requestSequence
  submittingCheckIn.value = true
  checkInError.value = ''
  try {
    await roadmapApi.checkIn(nodeId, trimmed, operationKey('roadmap-check-in', nodeId))
    if (!active || sequence !== requestSequence) return
    await Promise.all([refreshNodeSnapshot(nodeId, sequence), loadQuiz(nodeId, sequence)])
  } catch (cause) {
    if (active && sequence === requestSequence) checkInError.value = describeError(cause)
  } finally {
    if (active && sequence === requestSequence) submittingCheckIn.value = false
  }
}

async function retryQuiz() {
  if (!node.value || retryingQuiz.value) return
  const nodeId = node.value.id
  const sequence = requestSequence
  retryingQuiz.value = true
  quizError.value = ''
  try {
    await roadmapApi.retryNodeQuiz(nodeId, operationKey('roadmap-quiz-retry', nodeId))
    if (active && sequence === requestSequence) await loadQuiz(nodeId, sequence)
  } catch (cause) {
    if (active && sequence === requestSequence) quizError.value = describeError(cause)
  } finally {
    if (active && sequence === requestSequence) retryingQuiz.value = false
  }
}

async function startQuickVerification() {
  if (!node.value || submittingVerification.value) return
  const nodeId = node.value.id
  const sequence = requestSequence
  submittingVerification.value = true
  quizError.value = ''
  try {
    await roadmapApi.quickVerification(nodeId, operationKey('roadmap-quick-verify', nodeId))
    if (active && sequence === requestSequence) await loadQuiz(nodeId, sequence)
  } catch (cause) {
    if (active && sequence === requestSequence) quizError.value = describeError(cause)
  } finally {
    if (active && sequence === requestSequence) submittingVerification.value = false
  }
}

async function resolvePrerequisites(sequence: number) {
  try {
    const map = await roadmapApi.getCurrentMap()
    if (!active || sequence !== requestSequence || !isRoadmapMap(map)) return
    prerequisiteIds.value = Object.fromEntries(map.stages.flatMap((stage) => stage.nodes.map((item) => [item.code, item.id])))
    prerequisiteResolution.value = 'resolved'
  } catch {
    // Prerequisite links are optional; the primary node remains readable.
  }
}

function isRoadmapMap(value: unknown): value is RoadmapMap {
  return typeof value === 'object' && value !== null && Array.isArray((value as RoadmapMap).stages)
}

watch(() => route.params.id, loadNode, { immediate: true })
useBusinessDataRefresh(() => loadNode())
onBeforeUnmount(() => {
  active = false
  requestSequence += 1
  quizRequestSequence += 1
  stopPolling()
})
</script>

<style scoped>
.node-page { max-width: 1120px; }
.node-back { display: inline-block; margin-bottom: 16px; font-size: 13px; }
.legacy-roadmap-warning {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 22px;
  margin-bottom: 20px;
  padding: 17px 19px;
  border: 1px solid #e8c781;
  border-left: 4px solid var(--color-warning);
  border-radius: var(--radius-sm);
  background: var(--color-warning-soft);
}
.legacy-roadmap-warning strong { color: #6d4909; }
.legacy-roadmap-warning p { margin: 4px 0 0; color: #75510f; font-size: 13px; line-height: 1.55; }
.legacy-roadmap-warning .btn { flex: 0 0 auto; }

.node-hero {
  padding: 26px 28px;
  margin-bottom: 22px;
  border-radius: 16px;
  background: radial-gradient(circle at 90% 10%, rgba(99, 102, 241, 0.28), transparent 42%), #171b29;
  color: #fff;
}
.node-meta { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.node-meta__pill {
  padding: 3px 10px;
  border: 1px solid #30374d;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  color: #cbd5e1;
  font-size: 11.5px;
  font-weight: 650;
}
.node-meta__pill.is-status { border-color: rgba(165, 180, 252, 0.45); color: #a5b4fc; }
.node-meta__pill.is-video { border-color: rgba(99, 102, 241, 0.5); background: rgba(99, 102, 241, 0.2); color: #e0e7ff; }
.node-hero h1 { max-width: 820px; margin: 0; font-size: clamp(24px, 3.6vw, 34px); letter-spacing: -0.025em; }
.node-hero__summary { max-width: 780px; margin: 10px 0 0; color: #cbd5e1; font-size: 14.5px; line-height: 1.65; }
.node-gate {
  margin: 16px 0 0;
  padding: 10px 14px;
  border-left: 3px solid #f59e0b;
  border-radius: 8px;
  background: rgba(245, 158, 11, 0.14);
  color: #fde68a;
  font-size: 13px;
}

.node-workspace {
  display: grid;
  grid-template-columns: 232px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
.node-rail {
  position: sticky;
  top: 20px;
  display: grid;
  gap: 14px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  background: var(--color-surface);
  box-shadow: var(--shadow);
}
.node-rail__title { margin: 0; color: var(--color-text-secondary); font-size: 11.5px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; }
.node-rail__steps { display: grid; gap: 6px; margin: 0; padding: 0; list-style: none; }
.node-rail__steps a {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  color: var(--color-text);
  font-size: 13px;
  transition: background 0.15s;
}
.node-rail__steps a:hover { background: var(--color-primary-soft); color: var(--color-primary); }
.node-rail__steps span {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #eef0f6;
  color: var(--color-primary);
  font-size: 11px;
  font-weight: 700;
  flex-shrink: 0;
}
.node-rail__steps strong { font-weight: 600; line-height: 1.35; }
.node-rail__status {
  display: grid;
  gap: 6px;
  margin: 0;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
  font-size: 12px;
}
.node-rail__status > div { display: flex; justify-content: space-between; gap: 8px; }
.node-rail__status dt { color: var(--color-text-secondary); }
.node-rail__status dd { margin: 0; font-weight: 650; }

.node-content { display: grid; gap: 18px; }
.node-card { padding: 22px 24px; }
.node-section-index { margin: 0 0 4px; color: var(--color-primary); font-size: 11px; font-weight: 750; }
.node-card h2 { margin: 0 0 12px; font-size: 18px; }
.node-card h3 { margin: 0 0 8px; font-size: 14.5px; }
.node-bullets { margin: 8px 0 0; padding-left: 20px; line-height: 1.65; }
.node-bullets li + li { margin-top: 6px; }
.node-prerequisites { margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--color-border); }
.prerequisite-note { margin-left: 5px; color: var(--color-text-secondary); font-size: 12px; }

.node-video-block {
  display: grid;
  gap: 14px;
  margin-bottom: 20px;
  padding: 18px;
  border: 1px solid #d9def0;
  border-radius: 12px;
  background: #f8faff;
}
.node-video-block__head { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
.node-video-block__kicker { display: block; margin-bottom: 4px; color: var(--color-primary); font-size: 11.5px; font-weight: 700; }
.node-video-block__head h3 { margin: 0; font-size: 15.5px; }
.node-video-block__summary { color: var(--color-text-secondary); font-size: 12.5px; font-weight: 600; }

.video-playlist { display: grid; gap: 8px; }
.video-playlist__title { margin: 0; color: var(--color-text-secondary); font-size: 12.5px; font-weight: 650; }
.video-playlist__list {
  display: grid;
  gap: 6px;
  max-height: 280px;
  overflow-y: auto;
  margin: 0;
  padding: 0;
  list-style: none;
}
.video-episode-btn {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 12px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: #fff;
  color: var(--color-text);
  font: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.video-episode-btn:hover { border-color: var(--color-primary); background: var(--color-primary-soft); }
.video-episode-btn.is-active {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 650;
}
.video-episode-btn__page {
  padding: 2px 7px;
  border-radius: 6px;
  background: #eef0f6;
  color: #4338ca;
  font-size: 11.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.video-episode-btn.is-active .video-episode-btn__page { background: var(--color-primary); color: #fff; }
.video-episode-btn__title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.video-episode-btn__duration { color: var(--color-text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; }

.study-subsection { margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--color-border); }
.study-subsection--warning {
  padding: 14px 16px;
  border: 1px solid #f2d49b;
  border-left: 4px solid var(--color-warning);
  border-radius: 10px;
  background: #fffaf0;
}
.node-keywords { display: flex; flex-wrap: wrap; gap: 7px; margin: 8px 0 0; padding: 0; list-style: none; }
.node-keywords li { padding: 4px 10px; border-radius: 6px; background: #eef0f4; color: #4b5563; font-size: 12px; }
.check-in-form { display: grid; gap: 10px; margin-top: 12px; }
.check-in-form label { font-size: 13px; font-weight: 650; }
.check-in-form .btn { justify-self: start; }
.quiz-busy { color: var(--color-primary); font-weight: 600; }
.quiz-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.status-success { color: var(--color-success); font-weight: 600; }
.node-state { padding: 40px; }
.node-state p { margin: 8px 0 18px; color: var(--color-text-secondary); }

@media (max-width: 820px) {
  .node-workspace { grid-template-columns: 1fr; }
  .node-rail { position: static; }
}
@media (max-width: 680px) {
  .node-hero { padding: 20px; }
  .node-card { padding: 18px; }
  .legacy-roadmap-warning { align-items: stretch; flex-direction: column; }
  .legacy-roadmap-warning .btn { width: 100%; }
}
</style>
