<template>
  <div class="task-action-card" data-testid="agent-task-action-card" role="group"
    :aria-label="`任务操作：${action.summary}`">
    <div class="task-action-head">
      <p class="task-action-title" data-testid="task-action-summary">{{ action.summary }}</p>
      <span class="task-action-status" :class="`is-${statusTone}`" data-testid="task-action-status">
        {{ statusLabel }}
      </span>
    </div>

    <dl v-if="argumentRows.length" class="task-action-args">
      <div v-for="row in argumentRows" :key="row.key" class="arg-row">
        <dt>{{ row.label }}</dt>
        <dd>{{ row.value }}</dd>
      </div>
    </dl>

    <p v-if="isExpired" class="task-action-note" data-testid="task-action-expired-note">
      该操作已过期，请重新生成预览后再确认。
    </p>
    <p v-else-if="isWaitingAuthorization" class="task-action-note" data-testid="task-action-authorization-note">
      该操作需要先完成授权，暂不能确认。
    </p>
    <p v-else-if="isFailed" class="task-action-note is-error" data-testid="task-action-error-note">
      {{ failureNotice }}
    </p>
    <p v-else-if="committedResultSummary" class="task-action-note is-success" data-testid="task-action-result-note">
      {{ committedResultSummary }}
    </p>
    <p v-if="action.expiresAt && !isExpired && !isTerminal" class="task-action-note" data-testid="task-action-expiry">
      有效期至 {{ formatExpiry(action.expiresAt) }}
    </p>

    <div class="task-action-actions">
      <button v-if="canConfirm" type="button" class="task-action-btn is-primary"
        data-testid="task-action-confirm" :disabled="busy" @click="confirm">
        确认执行
      </button>
      <button v-if="canConfirm" type="button" class="task-action-btn is-danger"
        data-testid="task-action-reject" :disabled="busy" @click="reject">
        拒绝
      </button>
      <button v-if="isExpired" type="button" class="task-action-btn is-primary"
        data-testid="task-action-refresh" :disabled="busy" @click="refresh">
        查询最新状态
      </button>
      <button v-if="canQuery" type="button" class="task-action-btn"
        data-testid="task-action-refresh" :disabled="busy" @click="refresh">
        查询最新状态
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export type TaskActionStatus =
  | 'WAITING_CONFIRMATION'
  | 'WAITING_AUTHORIZATION'
  | 'READY'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'REJECTED'
  | 'EXPIRED'
  | 'UNKNOWN'

export interface TaskActionArguments {
  taskId?: string
  expectedVersion?: number
  status?: string
  scheduledDate?: string
  reason?: string
  actualMinutes?: number
}

export interface TaskActionResult {
  id?: string
  title?: string
  status?: string
  version?: number
  scheduledDate?: string
  completedAt?: string | null
  actualMinutes?: number | null
}

export interface TaskActionView {
  actionId: string
  summary: string
  status: TaskActionStatus
  arguments?: TaskActionArguments
  result?: TaskActionResult | null
  error?: string | null
  expiresAt?: string
}

const props = defineProps<{ action: TaskActionView; busy?: boolean }>()
const emit = defineEmits<{
  (e: 'confirm'): void
  (e: 'reject'): void
  (e: 'refresh'): void
}>()

const STATUS_LABELS: Record<TaskActionStatus, string> = {
  WAITING_CONFIRMATION: '等待确认',
  WAITING_AUTHORIZATION: '等待授权',
  READY: '可执行',
  RUNNING: '执行中',
  SUCCEEDED: '已完成',
  FAILED: '执行失败',
  REJECTED: '已拒绝',
  EXPIRED: '已过期',
  UNKNOWN: '状态未知',
}
const STATUS_TONES: Record<TaskActionStatus, string> = {
  WAITING_CONFIRMATION: 'waiting',
  WAITING_AUTHORIZATION: 'waiting',
  READY: 'ready',
  RUNNING: 'running',
  SUCCEEDED: 'success',
  FAILED: 'failure',
  REJECTED: 'failure',
  EXPIRED: 'expired',
  UNKNOWN: 'unknown',
}
// Typed states can arrive before the backend enum catches up; anything unrecognized is read-only.
const isKnownStatus = computed(() => Object.hasOwn(STATUS_LABELS, props.action.status))
const effectiveStatus = computed<TaskActionStatus>(() =>
  isKnownStatus.value ? props.action.status : 'UNKNOWN')
const statusLabel = computed(() => STATUS_LABELS[effectiveStatus.value])
const statusTone = computed(() => STATUS_TONES[effectiveStatus.value])

const isExpired = computed(() => effectiveStatus.value === 'EXPIRED')
const isWaitingAuthorization = computed(() => effectiveStatus.value === 'WAITING_AUTHORIZATION')
const isFailed = computed(() => effectiveStatus.value === 'FAILED')
const isTerminal = computed(() =>
  ['SUCCEEDED', 'FAILED', 'REJECTED', 'EXPIRED'].includes(effectiveStatus.value))
const canConfirm = computed(() => effectiveStatus.value === 'WAITING_CONFIRMATION')
const canQuery = computed(() =>
  effectiveStatus.value === 'RUNNING' || effectiveStatus.value === 'UNKNOWN')

const failureNotice = computed(() => {
  const detail = typeof props.action.error === 'string' ? props.action.error.trim() : ''
  return detail
    ? `执行未生效：${detail}。请核对任务最新状态后重新生成预览。`
    : '操作执行失败，请核对任务最新状态后重新生成预览。'
})

const committedResultSummary = computed(() => {
  if (effectiveStatus.value !== 'SUCCEEDED' || !props.action.result) return ''
  const parts: string[] = []
  if (props.action.result.status) parts.push(`状态 ${props.action.result.status}`)
  if (typeof props.action.result.version === 'number') parts.push(`版本 v${props.action.result.version}`)
  return parts.length ? `已按权威结果生效（${parts.join('，')}）。` : ''
})

const ARGUMENT_LABELS: Array<{ key: keyof TaskActionArguments; label: string }> = [
  { key: 'taskId', label: '任务' },
  { key: 'expectedVersion', label: '预期版本' },
  { key: 'status', label: '目标状态' },
  { key: 'scheduledDate', label: '计划日期' },
  { key: 'actualMinutes', label: '实际用时(分)' },
  { key: 'reason', label: '说明' },
]
const argumentRows = computed(() =>
  ARGUMENT_LABELS.flatMap(({ key, label }) => {
    const value = props.action.arguments?.[key]
    if (value === undefined || value === null || value === '') return []
    return [{ key, label, value: String(value) }]
  }))

function confirm() { if (!props.busy && canConfirm.value) emit('confirm') }
function reject() { if (!props.busy && canConfirm.value) emit('reject') }
function refresh() { if (!props.busy && (isExpired.value || canQuery.value)) emit('refresh') }
function formatExpiry(iso: string) {
  const parsed = new Date(iso)
  return Number.isNaN(parsed.getTime()) ? iso : parsed.toLocaleString('zh-CN')
}
</script>

<style scoped>
.task-action-card {
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 12px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.task-action-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.task-action-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: #422006;
}
.task-action-status {
  flex: 0 0 auto;
  padding: 2px 8px;
  border-radius: 9999px;
  font-size: 11px;
  font-weight: 600;
  border: 1px solid transparent;
}
.task-action-status.is-waiting { background: #fef3c7; border-color: #fcd34d; color: #92400e; }
.task-action-status.is-ready { background: #e0e7ff; border-color: #a5b4fc; color: #3730a3; }
.task-action-status.is-running { background: #dbeafe; border-color: #93c5fd; color: #1e40af; }
.task-action-status.is-success { background: #dcfce7; border-color: #86efac; color: #166534; }
.task-action-status.is-failure { background: #fee2e2; border-color: #fca5a5; color: #991b1b; }
.task-action-status.is-expired { background: #f1f5f9; border-color: #cbd5e1; color: #475569; }
.task-action-status.is-unknown { background: #f8fafc; border-color: #e2e8f0; color: #64748b; }
.task-action-args {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.arg-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
.arg-row dt { color: #78716c; }
.arg-row dd { margin: 0; color: #292524; font-weight: 500; word-break: break-all; text-align: right; }
.task-action-note {
  margin: 0;
  font-size: 11px;
  color: #78716c;
}
.task-action-note.is-error {
  color: #991b1b;
}
.task-action-note.is-success {
  color: #166534;
}
.task-action-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}
.task-action-btn {
  padding: 5px 12px;
  border-radius: 6px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #0f172a;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.task-action-btn.is-primary { background: #4f46e5; border-color: #4f46e5; color: #fff; }
.task-action-btn.is-danger { background: #fff; border-color: #fca5a5; color: #b91c1c; }
.task-action-btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
