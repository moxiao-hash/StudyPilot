<template>
  <div class="page">
    <LoadingBlock v-if="loading" />
    <ErrorState v-else-if="error" :message="error" @retry="load" />

    <template v-else-if="attempt">
      <div class="page-header">
        <div>
          <h1 class="page-title">测验结果</h1>
          <p class="page-subtitle">
            <StatusBadge
              :label="attemptStatusLabels[attempt.status]"
              :badge-class="attempt.status === 'EVALUATING' ? 'badge-info' : 'badge-success'"
            />
          </p>
        </div>
        <div class="row">
          <RouterLink to="/roadmap" class="btn btn-secondary">返回学习路线</RouterLink>
          <RouterLink to="/mastery" class="btn btn-secondary">查看掌握度</RouterLink>
        </div>
      </div>

      <!-- 异步评分中 -->
      <div v-if="attempt.status === 'EVALUATING'" class="card processing-card">
        <div class="row">
          <span class="spinner" />
          <div>
            <strong>编程题正在由 AI 评分…</strong>
            <div class="muted" style="font-size: 13px">每 2 秒自动刷新，评分完成后自动停止。</div>
          </div>
        </div>
      </div>

      <div v-if="pollingFailed" class="alert alert-warning">
        状态刷新多次失败，已停止自动轮询。
        <button class="btn btn-secondary btn-sm" style="margin-left: 8px" @click="resumePolling">
          恢复轮询
        </button>
      </div>

      <!-- 服务端警告（如部分编程题未评分）必须展示 -->
      <div v-if="attempt.warning" class="alert alert-warning">⚠️ {{ attempt.warning }}</div>

      <div v-if="attempt.status !== 'EVALUATING'" class="card score-card">
        <div class="score-value">{{ attempt.score }}</div>
        <div class="muted">总分</div>
      </div>

      <div v-if="attempt.reviewProgress" class="card review-progress">
        <div>
          <strong>本次掌握 {{ attempt.reviewProgress.clearedCount }} 题</strong>
          <p class="muted">仍有 {{ attempt.reviewProgress.remainingCount }} 题待重做</p>
        </div>
        <div class="row">
          <RouterLink to="/wrong-questions" class="btn btn-secondary">返回错题集</RouterLink>
          <RouterLink v-if="attempt.reviewProgress.remainingCount > 0"
                      to="/wrong-questions?mode=redo" class="btn btn-primary">继续重做</RouterLink>
        </div>
      </div>

      <div v-for="(result, index) in attempt.results" :key="result.questionId" class="card result-card">
        <div class="row" style="margin-bottom: 8px">
          <span style="font-weight: 700">第 {{ index + 1 }} 题</span>
          <span class="badge" :class="result.correct ? 'badge-success' : 'badge-danger'">
            {{ result.correct ? '正确' : '错误' }}
          </span>
          <span class="tag">{{ result.knowledgePoint }}</span>
          <span class="muted" style="font-size: 12px">评分方式：{{ evaluationMethodLabel(result.evaluationMethod) }}</span>
          <span v-if="result.score !== null" class="spacer" />
          <span v-if="result.score !== null" class="mono">{{ result.score }} 分</span>
        </div>
        <div
          v-if="result.questionText"
          class="result-question markdown-body"
          data-testid="result-question"
          v-html="renderQuestionMarkdown(result.questionText)"
        />
        <div v-if="result.type !== 'CODING'" class="answer-comparison">
          <div class="answer-box submitted">
            <span>你的答案</span>
            <strong>{{ formatAnswers(result.selectedAnswers) }}</strong>
          </div>
          <div class="answer-box expected">
            <span>正确答案</span>
            <strong>{{ formatAnswers(result.correctAnswers) }}</strong>
          </div>
        </div>
        <div v-else class="answer-comparison">
          <div class="answer-box submitted"><span>你的代码</span><pre class="mono">{{ result.codeAnswer }}</pre></div>
          <div class="answer-box expected"><span>参考实现</span><pre class="mono">{{ result.referenceAnswer }}</pre></div>
        </div>
        <div v-if="result.explanation" class="explanation-box">
          <div class="explanation-title">答案解析</div>
          <div class="explanation-content markdown-body" v-html="renderQuestionMarkdown(result.explanation)" />
        </div>
        <details v-if="result.evaluation" class="evaluation-detail">
          <summary class="evaluation-summary">查看 AI 评价详情</summary>
          <div
            v-if="parseEvaluation(result.evaluation)"
            class="ai-evaluation-card"
            data-testid="ai-evaluation-card"
          >
            <div v-if="parseEvaluation(result.evaluation)!.dimensions.length" class="eval-dimensions">
              <div
                v-for="dim in parseEvaluation(result.evaluation)!.dimensions"
                :key="dim.label"
                class="eval-dim"
              >
                <div class="eval-dim__top">
                  <span>{{ dim.label }}</span>
                  <strong>{{ dim.score }} / {{ dim.max }}</strong>
                </div>
                <div class="eval-dim__track">
                  <div
                    class="eval-dim__fill"
                    :style="{ width: `${Math.min(100, Math.round((dim.score / dim.max) * 100))}%` }"
                  />
                </div>
              </div>
            </div>

            <div v-if="parseEvaluation(result.evaluation)!.feedback" class="eval-block">
              <div class="eval-block__title">总体评价</div>
              <div
                class="eval-feedback markdown-body"
                v-html="renderQuestionMarkdown(parseEvaluation(result.evaluation)!.feedback)"
              />
            </div>

            <div v-if="parseEvaluation(result.evaluation)!.issues.length" class="eval-block">
              <div class="eval-block__title">改进建议</div>
              <ul class="eval-issues">
                <li
                  v-for="(issue, ii) in parseEvaluation(result.evaluation)!.issues"
                  :key="ii"
                  class="markdown-body"
                  v-html="renderQuestionMarkdown(issue)"
                />
              </ul>
            </div>

            <div v-if="parseEvaluation(result.evaluation)!.suggestedCode" class="eval-block">
              <div class="eval-block__title">参考优化代码</div>
              <pre class="mono suggested-code">{{ parseEvaluation(result.evaluation)!.suggestedCode }}</pre>
            </div>
          </div>
          <pre v-else class="mono evaluation-json">{{ prettyJson(result.evaluation) }}</pre>
        </details>
      </div>

      <!-- 自评 -->
      <div v-if="attempt.status !== 'EVALUATING' && attempt.results.length > 0" class="card">
        <h2 class="section-title">知识点自评</h2>
        <p class="muted" style="font-size: 13px; margin: 6px 0 14px">
          根据本次作答感受，为每个知识点打分（0～100），会纳入掌握度计算。
        </p>
        <div v-for="kp in knowledgePoints" :key="kp" class="self-assess-row">
          <span class="kp-name">{{ kp }}</span>
          <input
            v-model.number="selfAssessScores[kp]"
            class="input score-input"
            type="number"
            min="0"
            max="100"
            placeholder="0-100"
          />
        </div>
        <div class="row" style="margin-top: 14px; justify-content: flex-end">
          <button class="btn btn-primary" :disabled="selfAssessing" @click="onSelfAssess">
            {{ selfAssessing ? '提交中…' : '提交自评' }}
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { assessmentApi } from '@/services/current/assessment'
import { describeError } from '@/services/http'
import { usePolling } from '@/composables/usePolling'
import { useToastStore } from '@/stores/toast'
import { attemptStatusLabels } from '@/utils/labels'
import { renderQuestionMarkdown } from '@/utils/questionMarkdown'
import type { QuizAttempt } from '@/types/api'
import ErrorState from '@/components/ErrorState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const toast = useToastStore()
const attemptId = route.params.id as string

const attempt = ref<QuizAttempt | null>(null)
const loading = ref(true)
const error = ref('')
const pollingFailed = ref(false)
const selfAssessing = ref(false)
const selfAssessScores = reactive<Record<string, number | null>>({})

const knowledgePoints = computed(() => {
  const set = new Set<string>()
  for (const r of attempt.value?.results ?? []) set.add(r.knowledgePoint)
  return [...set]
})

const polling = usePolling<QuizAttempt>({
  fetcher: () => assessmentApi.getAttempt(attemptId),
  shouldContinue: (a) => a.status === 'EVALUATING',
  interval: 2000,
  maxConsecutiveErrors: 5,
  onData: (a) => {
    attempt.value = a
    if (a.status !== 'EVALUATING') initSelfAssess()
  },
  onFailed: () => {
    pollingFailed.value = true
  },
})

function resumePolling() {
  pollingFailed.value = false
  polling.start()
}

function initSelfAssess() {
  for (const kp of knowledgePoints.value) {
    if (!(kp in selfAssessScores)) selfAssessScores[kp] = null
  }
}

interface ParsedEvaluation {
  dimensions: Array<{ label: string; score: number; max: number }>
  feedback: string
  issues: string[]
  suggestedCode: string
}

function parseEvaluation(value: unknown): ParsedEvaluation | null {
  let obj: Record<string, unknown> | null = null
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        obj = parsed as Record<string, unknown>
      }
    } catch {
      return null
    }
  } else if (value && typeof value === 'object' && !Array.isArray(value)) {
    obj = value as Record<string, unknown>
  }
  if (!obj) return null

  const specs: Array<[string, string, number]> = [
    ['correctness', '正确性', 40],
    ['completeness', '完整性', 25],
    ['edgeCases', '边界处理', 20],
    ['clarityEfficiency', '代码规范与清晰度', 15],
  ]
  const dimensions = specs
    .filter(([key]) => typeof obj![key] === 'number')
    .map(([key, label, max]) => ({ label, score: obj![key] as number, max }))

  const feedback = typeof obj.feedback === 'string' ? obj.feedback.trim() : ''
  const issues = Array.isArray(obj.issues)
    ? obj.issues.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
    : []
  const suggestedCode = typeof obj.suggestedCode === 'string' ? obj.suggestedCode.trim() : ''

  if (!dimensions.length && !feedback && !issues.length && !suggestedCode) return null
  return { dimensions, feedback, issues, suggestedCode }
}

function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function evaluationMethodLabel(method?: string): string {
  if (method === 'AI_EVALUATED' || method === 'AI_RUBRIC') return 'AI 评分'
  if (method === 'DETERMINISTIC') return '客观判分'
  return method || '自动评分'
}

function formatAnswers(answers: string[] | undefined): string {
  return answers?.length ? answers.join('、') : '未作答'
}

async function onSelfAssess() {
  const ratings = knowledgePoints.value
    .map((kp) => ({ knowledgePoint: kp, score: selfAssessScores[kp] }))
    .filter((r): r is { knowledgePoint: string; score: number } => r.score !== null)
  if (ratings.length === 0) {
    toast.warning('请至少为一个知识点打分')
    return
  }
  for (const r of ratings) {
    if (r.score < 0 || r.score > 100 || !Number.isFinite(r.score)) {
      toast.warning(`「${r.knowledgePoint}」的分数需在 0～100 之间`)
      return
    }
  }
  if (selfAssessing.value) return
  selfAssessing.value = true
  try {
    await assessmentApi.selfAssess(attemptId, { ratings })
    toast.success('自评已提交，掌握度已更新，正在返回学习路线…')
    await router.push('/roadmap')
  } catch (e) {
    toast.error(describeError(e))
  } finally {
    selfAssessing.value = false
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    attempt.value = await assessmentApi.getAttempt(attemptId)
    if (attempt.value.status === 'EVALUATING') polling.start()
    else initSelfAssess()
  } catch (e) {
    error.value = describeError(e)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.processing-card {
  background: var(--color-info-soft);
  border-color: #b6ddef;
}

.score-card {
  text-align: center;
  padding: 28px;
}

.score-value {
  font-size: 44px;
  font-weight: 800;
  color: var(--color-primary);
}

.result-card {
  margin-top: 14px;
}

.review-progress { display: flex; align-items: center; justify-content: space-between; }
.review-progress p { margin: 5px 0 0; }
.result-question {
  font-size: 15px;
  font-weight: 450;
  line-height: 1.75;
  color: var(--color-text);
  margin: 12px 0 14px;
}

.markdown-body :deep(p) {
  margin: 0.45em 0;
}

.markdown-body :deep(p:first-child) {
  margin-top: 0;
}

.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown-body :deep(code) {
  padding: 0.14em 0.4em;
  border-radius: 5px;
  background: rgba(79, 70, 229, 0.08);
  color: #312e81;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.9em;
}

.markdown-body :deep(pre) {
  margin: 10px 0;
  padding: 12px 14px;
  border: 1px solid #2b3245;
  border-radius: 10px;
  background: #151925;
  overflow-x: auto;
  line-height: 1.6;
}

.markdown-body :deep(pre code) {
  padding: 0;
  background: transparent;
  color: #e8ecf5;
  font-size: 13px;
  white-space: pre;
}

.answer-comparison { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
.answer-box { border-radius: 8px; padding: 12px; }
.answer-box span { display: block; font-size: 12px; font-weight: 700; margin-bottom: 6px; }
.answer-box pre { margin: 0; white-space: pre-wrap; }
.answer-box.submitted { background: var(--color-danger-soft, #fff1f2); }
.answer-box.expected { background: var(--color-success-soft, #ecfdf5); }
@media (max-width: 720px) {
  .review-progress { align-items: stretch; flex-direction: column; gap: 12px; }
  .answer-comparison { grid-template-columns: 1fr; }
}

.explanation-box {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid var(--color-border);
}

.explanation-title {
  font-size: 12px;
  font-weight: 700;
  color: var(--color-text-secondary);
  margin-bottom: 6px;
}

.explanation-content {
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--color-text-secondary);
}

.evaluation-detail {
  margin-top: 10px;
}

.evaluation-summary {
  cursor: pointer;
  color: var(--color-primary);
  font-size: 13px;
  font-weight: 600;
}

.ai-evaluation-card {
  display: grid;
  gap: 14px;
  margin-top: 10px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: 10px;
  background: #f8faff;
}

.eval-dimensions {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 10px;
}

.eval-dim {
  display: grid;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: #fff;
}

.eval-dim__top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
}

.eval-dim__top span {
  color: var(--color-text-secondary);
}

.eval-dim__track {
  height: 6px;
  border-radius: 999px;
  background: #eceef4;
  overflow: hidden;
}

.eval-dim__fill {
  height: 100%;
  border-radius: 999px;
  background: var(--color-primary);
}

.eval-block {
  display: grid;
  gap: 6px;
}

.eval-block__title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--color-text-secondary);
}

.eval-feedback {
  margin: 0;
  font-size: 14px;
  line-height: 1.65;
}

.eval-issues {
  margin: 0;
  padding-left: 18px;
  font-size: 13.5px;
  line-height: 1.6;
}

.eval-issues li + li {
  margin-top: 4px;
}

.suggested-code {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  background: #171b29;
  color: #e2e8f0;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.55;
}

.evaluation-json {
  background: var(--color-bg);
  border-radius: 8px;
  padding: 10px;
  overflow-x: auto;
  font-size: 12px;
}

.section-title {
  font-size: 16px;
}

.self-assess-row {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 10px;
}

.kp-name {
  flex: 1;
  font-size: 14px;
}

.score-input {
  width: 110px;
}
</style>
