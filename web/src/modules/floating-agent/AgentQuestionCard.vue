<template>
  <div class="question-card" data-testid="agent-question-card" role="group" :aria-label="question.text">
    <p v-if="question.header" class="question-title">{{ question.header }}</p>
    <p class="question-title" data-testid="agent-question-text">{{ question.text }}</p>
    <div v-if="question.options.length" class="question-options" :role="multiple ? 'group' : 'radiogroup'">
      <button v-for="opt in question.options" :key="opt.label" type="button"
        class="question-option-btn" :class="{ 'is-selected': selected.includes(opt.label) }"
        data-testid="question-option-btn" :role="multiple ? 'checkbox' : 'radio'"
        :aria-checked="selected.includes(opt.label)" :disabled="submitting" @click="choose(opt.label)">
        <span class="opt-label">{{ opt.label }}</span>
        <span v-if="opt.description" class="opt-desc">{{ opt.description }}</span>
      </button>
    </div>
    <textarea v-else v-model="freeText" data-testid="agent-question-answer" :aria-label="question.text"
      :disabled="submitting" maxlength="8000" />
    <div v-if="multiple || !question.options.length" class="question-actions">
      <button type="button" class="question-submit-btn" data-testid="agent-question-submit"
        :disabled="submitting || (question.options.length ? !selected.length : !freeText.trim())" @click="submit">
        {{ submitting ? '提交中…' : '确认回答' }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'

export interface PendingQuestionView {
  interactionId: string
  questionId: string
  header?: string
  text: string
  options: Array<{ label: string; description?: string }>
  selectionMode: 'single' | 'multiple'
}
const props = defineProps<{ question: PendingQuestionView; submitting?: boolean }>()
const emit = defineEmits<{ (e: 'respond', answer: string | string[]): void }>()
const selected = ref<string[]>([])
const freeText = ref('')
const multiple = computed(() => props.question.selectionMode === 'multiple')
watch(() => props.question.interactionId, () => { selected.value = []; freeText.value = '' })
function choose(label: string) {
  if (props.submitting) return
  if (!multiple.value) {
    emit('respond', label)
    return
  }
  selected.value = selected.value.includes(label)
    ? selected.value.filter(item => item !== label) : [...selected.value, label]
}
function submit() {
  if (props.submitting) return
  if (!props.question.options.length && freeText.value.trim()) emit('respond', freeText.value.trim())
  else if (selected.value.length) emit('respond', [...selected.value])
}
</script>

<style scoped>
.question-card {
  background: #eef2ff;
  border: 1px solid #c7d2fe;
  border-radius: 12px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.question-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: #1e1b4b;
}
.question-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.question-option-btn {
  text-align: left;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #0f172a;
  font-size: 12px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.question-option-btn.is-selected {
  border-color: #4f46e5;
  background: #e0e7ff;
  font-weight: 600;
}
.opt-desc {
  font-size: 11px;
  color: #475569;
}
.question-actions {
  display: flex;
  justify-content: flex-end;
}
.question-submit-btn {
  background: #4f46e5;
  color: #fff;
  border: none;
  border-radius: 6px;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.question-submit-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
