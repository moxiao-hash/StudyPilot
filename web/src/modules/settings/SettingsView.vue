<template>
  <div class="page">
    <div v-if="!embedded" class="page-header">
      <div>
        <h1 class="page-title">学习设置</h1>
        <p class="page-subtitle">每日学习上限、周末偏好与每周可用时间</p>
      </div>
      <RouterLink :to="{ name: 'settings', query: { section: 'ai' } }" class="btn btn-secondary">AI 与连接设置</RouterLink>
    </div>

    <LoadingBlock v-if="loading" />
    <ErrorState v-else-if="error" :message="error" @retry="load" />

    <form v-else-if="settings && embedded !== 'automation'" class="card" @submit.prevent="onSave">
      <div class="grid cols-2">
        <div class="form-field">
          <label class="form-label">时区（IANA 名称）</label>
          <input v-model.trim="settings.timeZone" class="input" placeholder="Asia/Shanghai" required />
        </div>
        <div class="form-field">
          <label class="form-label">每日学习上限（分钟，15～720）</label>
          <input
            v-model.number="settings.dailyStudyLimitMinutes"
            class="input"
            type="number"
            min="15"
            max="720"
            required
          />
        </div>
        <div class="form-field">
          <label class="form-label">周末偏好</label>
          <select v-model="settings.weekendPreference" class="select">
            <option v-for="(label, key) in weekendPreferenceLabels" :key="key" :value="key">
              {{ label }}
            </option>
          </select>
        </div>
        <div class="form-field">
          <label class="form-label">默认隐私级别</label>
          <select v-model="settings.defaultPrivacyLevel" class="select">
            <option v-for="(label, key) in privacyLevelLabels" :key="key" :value="key">
              {{ label }}
            </option>
          </select>
        </div>
      </div>

      <hr class="divider" />
      <div class="row" style="margin-bottom: 10px">
        <h2 class="section-title">每周可用时间</h2>
        <span class="spacer" />
        <button type="button" class="btn btn-secondary btn-sm" @click="addSlot">添加时间段</button>
      </div>
      <p v-if="settings.weeklyAvailability.length === 0" class="muted" style="font-size: 13px">
        未设置可用时间，系统会认为全周可用。
      </p>
      <div v-for="(slot, index) in settings.weeklyAvailability" :key="index" class="slot-row">
        <select v-model="slot.dayOfWeek" class="select slot-day">
          <option v-for="(label, day) in dayOfWeekLabels" :key="day" :value="day">{{ label }}</option>
        </select>
        <input v-model="slot.startTime" class="input slot-time" type="time" step="1" />
        <span class="muted">至</span>
        <input v-model="slot.endTime" class="input slot-time" type="time" step="1" />
        <button type="button" class="btn btn-ghost btn-sm" @click="settings.weeklyAvailability.splice(index, 1)">
          删除
        </button>
      </div>
      <span v-if="slotError" class="field-error">{{ slotError }}</span>

      <div v-if="saveError" class="alert alert-danger" style="margin-top: 14px">{{ saveError }}</div>
      <div class="row" style="justify-content: flex-end; margin-top: 18px">
        <button type="submit" class="btn btn-primary" :disabled="saving">
          {{ saving ? '保存中…' : '保存设置' }}
        </button>
      </div>
    </form>

    <section v-if="embedded !== 'learning'" class="card automation-card">
      <div class="row automation-heading">
        <div>
          <h2 class="section-title automation-title">主动 Agent</h2>
          <p class="muted automation-copy">
            只在你创建的规则和有效长期授权范围内运行；高风险操作仍会要求逐次确认。
          </p>
        </div>
        <span class="spacer" />
        <button
          data-testid="automation-master-toggle"
          type="button"
          class="btn"
          :class="automationSettings?.paused ? 'btn-primary' : 'btn-secondary'"
          :disabled="automationSaving"
          @click="toggleAllAutomation"
        >
          {{ automationSettings?.paused ? '恢复全部自动化' : '暂停全部自动化' }}
        </button>
      </div>

      <div v-if="automationSettings?.paused" class="alert alert-warning">
        全部主动自动化已暂停，已有规则和历史记录不会被删除。
      </div>
      <p v-if="automationError" class="field-error">{{ automationError }}</p>
      <p v-if="automationLoading" class="muted">正在读取主动规则…</p>
      <div v-else class="automation-list">
        <div v-for="rule in automationRules" :key="rule.id" class="automation-rule">
          <div>
            <strong>{{ automationRuleLabels[rule.type] }}</strong>
            <p class="muted rule-meta">
              每天 {{ rule.localTime.slice(0, 5) }} · {{ rule.timezone }} ·
              {{ rule.requiredScope }}
            </p>
          </div>
          <span class="badge" :class="rule.status === 'ACTIVE' ? 'badge-success' : ''">
            {{ rule.status === 'ACTIVE' ? '运行中' : '已暂停' }}
          </span>
          <button type="button" class="btn btn-ghost btn-sm" @click="toggleRule(rule)">
            {{ rule.status === 'ACTIVE' ? '暂停' : '恢复' }}
          </button>
          <button type="button" class="btn btn-ghost btn-sm" @click="removeRule(rule.id)">
            删除
          </button>
        </div>
        <p v-if="automationRules.length === 0" class="muted">尚未创建主动规则。</p>
      </div>

      <div class="automation-create">
        <select v-model="newRuleType" class="select">
          <option v-for="(label, type) in automationRuleLabels" :key="type" :value="type">
            {{ label }}
          </option>
        </select>
        <input v-model="newRuleTime" class="input rule-time" type="time" />
        <button type="button" class="btn btn-primary" :disabled="automationSaving" @click="addRule">
          添加规则
        </button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { AxiosError } from 'axios'
import { useBusinessDataRefresh } from '@/composables/useBusinessDataRefresh'
import { settingsApi } from '@/services/current/dashboard'
import { assistantApi } from '@/services/current/assistant'
import { describeError, getApiError } from '@/services/http'
import { useToastStore } from '@/stores/toast'
import { dayOfWeekLabels, privacyLevelLabels, weekendPreferenceLabels } from '@/utils/labels'
import type { UserSettings } from '@/types/api'
import type {
  AutomationRule,
  AutomationRuleType,
  AutomationSettings,
} from '@/types/assistant'
import ErrorState from '@/components/ErrorState.vue'
import LoadingBlock from '@/components/LoadingBlock.vue'

const props = withDefaults(defineProps<{ embedded?: string }>(), { embedded: '' })
const embedded = computed(() => props.embedded)
const toast = useToastStore()
const settings = ref<UserSettings | null>(null)
const loading = ref(true)
const error = ref('')
const saving = ref(false)
const saveError = ref('')
const slotError = ref('')
const automationRules = ref<AutomationRule[]>([])
const automationSettings = ref<AutomationSettings | null>(null)
const automationLoading = ref(true)
const automationSaving = ref(false)
const automationError = ref('')
const newRuleType = ref<AutomationRuleType>('AUTHORIZED_PLAN_ADJUSTMENT')
const newRuleTime = ref('00:15')

const automationRuleLabels: Record<AutomationRuleType, string> = {
  AUTHORIZED_PLAN_ADJUSTMENT: '夜间计划整理',
  OVERDUE_NODE_ROLLOVER: '逾期节点滚动',
  QUIZ_GENERATION_RETRY: '测验生成失败重试',
  WEAKNESS_REVIEW_REMINDER: '薄弱点复习提醒',
  ARTIFACT_REVIEW_REMINDER: '待验收成果提醒',
}

function defaultSettings(): UserSettings {
  return {
    timeZone: 'Asia/Shanghai',
    dailyStudyLimitMinutes: 120,
    weekendPreference: 'MORE',
    defaultPrivacyLevel: 'NORMAL',
    weeklyAvailability: [],
  }
}

function normalizeTime(t: string): string {
  // 契约要求 HH:mm:ss；time input 可能只给 HH:mm
  return t.length === 5 ? `${t}:00` : t
}

function addSlot() {
  settings.value?.weeklyAvailability.push({
    dayOfWeek: 'SATURDAY',
    startTime: '09:00:00',
    endTime: '12:00:00',
  })
}

function validate(): boolean {
  slotError.value = ''
  if (!settings.value) return false
  const limit = settings.value.dailyStudyLimitMinutes
  if (!Number.isFinite(limit) || limit < 15 || limit > 720) {
    slotError.value = '每日学习上限需为 15～720 分钟'
    return false
  }
  for (const slot of settings.value.weeklyAvailability) {
    if (normalizeTime(slot.endTime) <= normalizeTime(slot.startTime)) {
      slotError.value = `${dayOfWeekLabels[slot.dayOfWeek]}的结束时间必须晚于开始时间`
      return false
    }
  }
  return true
}

async function onSave() {
  if (!settings.value || saving.value || !validate()) return
  saving.value = true
  saveError.value = ''
  try {
    const body: UserSettings = {
      ...settings.value,
      weeklyAvailability: settings.value.weeklyAvailability.map((s) => ({
        ...s,
        startTime: normalizeTime(s.startTime),
        endTime: normalizeTime(s.endTime),
      })),
    }
    settings.value = await settingsApi.update(body)
    toast.success('设置已保存')
  } catch (e) {
    const apiError = getApiError(e)
    saveError.value = apiError?.fieldErrors
      ? Object.values(apiError.fieldErrors).join('；')
      : describeError(e)
  } finally {
    saving.value = false
  }
}

async function load(silent = false) {
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    settings.value = await settingsApi.get()
  } catch (e) {
    // 新注册用户还没有 user_settings 记录；PUT 本身支持首次创建，
    // 因此 404 应转换成可编辑的默认表单，而不是不可恢复的错误页。
    if (e instanceof AxiosError && e.response?.status === 404) {
      settings.value = defaultSettings()
    } else if (!silent) {
      error.value = describeError(e)
    }
  } finally {
    if (!silent) loading.value = false
  }
  await loadAutomation(silent)
}

async function loadAutomation(silent = false) {
  if (!silent) {
    automationLoading.value = true
    automationError.value = ''
  }
  try {
    const [rules, state] = await Promise.all([
      assistantApi.listAutomationRules(),
      assistantApi.getAutomationSettings(),
    ])
    automationRules.value = rules
    automationSettings.value = state
  } catch (e) {
    if (!silent) automationError.value = describeError(e)
  } finally {
    if (!silent) automationLoading.value = false
  }
}

async function toggleAllAutomation() {
  if (!automationSettings.value || automationSaving.value) return
  automationSaving.value = true
  automationError.value = ''
  try {
    automationSettings.value = await assistantApi.updateAutomationSettings({
      paused: !automationSettings.value.paused,
    })
  } catch (e) {
    automationError.value = describeError(e)
  } finally {
    automationSaving.value = false
  }
}

async function toggleRule(rule: AutomationRule) {
  if (automationSaving.value) return
  automationSaving.value = true
  try {
    const updated = await assistantApi.updateAutomationRule(rule.id, {
      enabled: rule.status !== 'ACTIVE',
    })
    automationRules.value = automationRules.value.map((item) =>
      item.id === rule.id ? updated : item,
    )
  } catch (e) {
    automationError.value = describeError(e)
  } finally {
    automationSaving.value = false
  }
}

async function removeRule(id: string) {
  if (automationSaving.value) return
  automationSaving.value = true
  try {
    await assistantApi.deleteAutomationRule(id)
    automationRules.value = automationRules.value.filter((item) => item.id !== id)
  } catch (e) {
    automationError.value = describeError(e)
  } finally {
    automationSaving.value = false
  }
}

async function addRule() {
  if (!settings.value || automationSaving.value) return
  automationSaving.value = true
  try {
    const created = await assistantApi.createAutomationRule({
      type: newRuleType.value,
      timezone: settings.value.timeZone,
      localTime: newRuleTime.value,
      enabled: true,
    })
    automationRules.value = [created, ...automationRules.value]
    toast.success('主动规则已创建，请确认对应长期授权仍有效')
  } catch (e) {
    automationError.value = describeError(e)
  } finally {
    automationSaving.value = false
  }
}

onMounted(() => load())
useBusinessDataRefresh(() => load(true))
</script>

<style scoped>
.section-title {
  font-size: 15px;
}

.slot-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.slot-day {
  width: 110px;
}

.slot-time {
  width: 130px;
}

.automation-card {
  margin-top: 20px;
}

.automation-heading {
  align-items: flex-start;
}

.automation-title {
  font-size: 18px;
  margin-bottom: 6px;
}

.automation-copy,
.rule-meta {
  font-size: 13px;
}

.automation-list {
  margin-top: 16px;
}

.automation-rule {
  display: grid;
  grid-template-columns: minmax(220px, 1fr) auto auto auto;
  gap: 10px;
  align-items: center;
  padding: 14px 0;
  border-bottom: 1px solid var(--color-border);
}

.automation-create {
  display: flex;
  gap: 10px;
  margin-top: 18px;
  flex-wrap: wrap;
}

.rule-time {
  width: 140px;
}

@media (max-width: 720px) {
  .automation-rule {
    grid-template-columns: 1fr auto;
  }
}
</style>
