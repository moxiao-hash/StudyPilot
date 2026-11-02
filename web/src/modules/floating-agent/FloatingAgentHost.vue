<template>
  <div class="floating-agent-root" role="region" aria-label="StudyPilot 悬浮助手">
    <!-- 悬浮触发球：仅一个自然入口，无技术状态标记 -->
    <button
      v-if="!store.open"
      ref="triggerRef"
      data-testid="floating-agent-trigger"
      class="floating-trigger"
      :class="{ 'is-working': store.working }"
      aria-label="打开 StudyPilot Agent 悬浮助手"
      aria-haspopup="dialog"
      :aria-expanded="store.open"
      tabindex="0"
      @click="onTriggerClick"
      @keydown.enter.prevent="onTriggerClick"
      @keydown.space.prevent="onTriggerClick"
    >
      <span class="trigger-icon" aria-hidden="true">✦</span>
    </button>

    <!-- 纯聊天窗口：仅对话 + 输入发送 -->
    <section
      v-if="store.open"
      data-testid="floating-agent-panel"
      class="floating-panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby="panel-title"
      @wheel="onPanelWheel"
      @touchstart.passive="onTouchStart"
      @touchmove="onPanelTouchMove"
      @keydown="onPanelKeydown"
    >
      <header class="panel-header">
        <h2 id="panel-title" class="panel-title">StudyPilot Agent</h2>
        <button
          class="icon-btn close-btn"
          title="关闭窗口"
          aria-label="关闭窗口"
          @click="store.closePanel"
        >
          ✕
        </button>
      </header>

      <div ref="scrollRegion" class="panel-scroll" data-testid="panel-scroll" role="region" aria-label="对话内容" tabindex="0" @scroll="onContentScroll">
        <p v-if="store.messages.length === 0 && !store.activeTurn" class="empty-hint">
          有什么想聊的？直接输入即可。
        </p>

        <div v-for="(msg, idx) in store.messages" :key="idx" class="message-bubble" :class="`msg-${msg.role}`">
          <AiMarkdownMessage :content="msg.content" />
        </div>

        <div v-if="store.activeTurn" class="message-bubble msg-assistant streaming">
          <AiMarkdownMessage :content="store.activeTurn.textContent" />
        </div>

        <p v-if="store.lastError" class="chat-error-line" data-testid="chat-error-line">
          {{ failureHint }}
          <button
            v-if="canRetry"
            class="btn-retry"
            data-testid="chat-retry-btn"
            @click="onRetry"
          >
            重试
          </button>
          <RouterLink v-else class="btn-retry" to="/settings?section=ai">去设置</RouterLink>
        </p>
      </div>

      <footer class="panel-footer">
        <form class="input-form" @submit.prevent="onSubmit">
          <textarea
            ref="composerRef"
            v-model="inputQuery"
            class="chat-composer"
            data-testid="chat-composer"
            rows="1"
            placeholder="输入消息，Enter 发送，Shift+Enter 换行"
            aria-label="输入消息"
            @input="onComposerInput"
            @keydown.enter="onComposerEnter"
          />
          <button
            v-if="!store.working"
            class="btn-send"
            type="submit"
            data-testid="chat-send-btn"
            :disabled="!inputQuery.trim()"
            aria-label="发送消息"
          >
            发送
          </button>
          <button
            v-else
            class="btn-stop"
            type="button"
            data-testid="chat-stop-btn"
            aria-label="停止生成"
            @click="store.requestStop()"
          >
            停止
          </button>
        </form>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AiMarkdownMessage from '@/components/AiMarkdownMessage.vue'
import { useFloatingAgentStore } from './floatingAgentStore'

const store = useFloatingAgentStore()
const inputQuery = ref('')
const scrollRegion = ref<HTMLElement | null>(null)
const composerRef = ref<HTMLTextAreaElement | null>(null)
let followLatest = true
let touchY = 0
let lastSent = ''

const canRetry = ref(true)
const failureHint = ref('')

watch(
  () => store.lastError,
  message => {
    const text = String(message ?? '')
    if (!text) {
      failureHint.value = ''
      return
    }
    if (text.includes('4/4') || text.includes('limit reached')) {
      failureHint.value = '当前实例已满，稍后再试。'
      canRetry.value = true
      return
    }
    // 区分“尚未发送消息（打开或连接建立失败）”与“已有已发送消息但回复失败”
    if (!lastSent && store.messages.length === 0) {
      failureHint.value = '无法连接到 Agent 服务；请确认服务已启动，或到设置检查连接。'
      canRetry.value = true
      return
    }
    failureHint.value = '这次回复没有成功，请重试；若持续失败，请到设置检查连接。'
    canRetry.value = true
  },
  { immediate: true },
)

function onContentScroll() {
  const region = scrollRegion.value
  if (region) followLatest = region.scrollHeight - region.clientHeight - region.scrollTop < 32
}

function scrollContent(delta: number) {
  scrollRegion.value?.scrollBy({ top: delta, behavior: 'instant' })
}

function onPanelWheel(event: WheelEvent) {
  const region = scrollRegion.value
  if (!region || event.ctrlKey) return
  event.stopPropagation()
  const inside = region.contains(event.target as Node)
  const atBoundary = event.deltaY < 0
    ? region.scrollTop <= 0
    : region.scrollTop + region.clientHeight >= region.scrollHeight - 1
  if (!inside || atBoundary) {
    event.preventDefault()
    if (!inside) scrollContent(event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? region.clientHeight : 1))
  }
}

function onTouchStart(event: TouchEvent) { touchY = event.touches[0]?.clientY ?? 0 }
function onPanelTouchMove(event: TouchEvent) {
  const region = scrollRegion.value
  const y = event.touches[0]?.clientY ?? touchY
  const delta = touchY - y
  touchY = y
  if (!region || event.touches.length !== 1) return
  event.stopPropagation()
  const inside = region.contains(event.target as Node)
  const atBoundary = delta < 0 ? region.scrollTop <= 0 : region.scrollTop + region.clientHeight >= region.scrollHeight - 1
  if (!inside || atBoundary) { event.preventDefault(); if (!inside) scrollContent(delta) }
}

function onPanelKeydown(event: KeyboardEvent) {
  const target = event.target as HTMLElement
  if (target.closest('input,textarea,select,button,[contenteditable="true"]')) return
  const region = scrollRegion.value
  if (!region) return
  const deltas: Record<string, number> = {
    ArrowDown: 40, ArrowUp: -40,
    PageDown: region.clientHeight * .85, PageUp: -region.clientHeight * .85,
    Home: -region.scrollHeight, End: region.scrollHeight,
    ' ': region.clientHeight * (event.shiftKey ? -.85 : .85),
  }
  if (event.key in deltas) { event.preventDefault(); event.stopPropagation(); scrollContent(deltas[event.key]!) }
}

function onTriggerClick() {
  store.openPanel()
  void store.initSession()
}

function resizeComposer(el: HTMLTextAreaElement | null) {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 120)}px`
}

function onComposerInput(event: Event) {
  resizeComposer(event.target as HTMLTextAreaElement)
}

function onComposerEnter(event: KeyboardEvent) {
  // 中文/日文 IME 组合输入期间不发送，避免把候选词当成提交
  if (event.isComposing) return
  if (event.shiftKey) {
    nextTick(() => resizeComposer(event.target as HTMLTextAreaElement))
    return
  }
  event.preventDefault()
  onSubmit()
}

function onSubmit() {
  const text = inputQuery.value.trim()
  if (!text || store.working) return
  lastSent = text
  inputQuery.value = ''
  nextTick(() => resizeComposer(composerRef.value))
  void store.sendUserMessage(text)
}

function onRetry() {
  store.lastError = null
  if (lastSent) void store.sendUserMessage(lastSent)
  else void store.initSession()
}

watch(() => [store.messages.length, store.activeTurn?.textContent], async () => {
  if (!followLatest) return
  await nextTick()
  const region = scrollRegion.value
  if (region) region.scrollTop = region.scrollHeight
})

onBeforeUnmount(() => {
  store.dispose()
})
</script>

<style scoped>
.floating-agent-root {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 9999;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}

.floating-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: #fff;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 9999px;
  box-shadow: 0 10px 25px -5px rgba(79, 70, 229, 0.4), 0 8px 10px -6px rgba(79, 70, 229, 0.3);
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
}

.trigger-icon { font-size: 16px; }

.floating-panel {
  box-sizing: border-box;
  width: 380px;
  max-width: calc(100vw - 32px);
  height: 540px;
  max-height: calc(100vh - 32px);
  max-height: calc(100dvh - 32px);
  background: #fff;
  color: #1e293b;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.15), 0 8px 10px -6px rgba(0, 0, 0, 0.1);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.panel-header {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #f1f5f9;
  background: #f8fafc;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
}

.icon-btn {
  background: transparent;
  border: none;
  font-size: 14px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
  color: #64748b;
}

.icon-btn:hover { background: #e2e8f0; color: #0f172a; }

.panel-scroll {
  flex: 1 1 0;
  min-height: 0;
  min-width: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  touch-action: pan-y;
  scrollbar-gutter: stable;
  overflow-wrap: anywhere;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.empty-hint {
  color: #64748b;
  font-size: 13px;
  margin: 0;
}

.message-bubble {
  max-width: 85%;
  padding: 8px 12px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.45;
  min-width: 0;
}

.msg-user {
  align-self: flex-end;
  background: #4f46e5;
  color: #fff;
}

.msg-assistant {
  align-self: flex-start;
  background: #f1f5f9;
  color: #0f172a;
}

.chat-error-line {
  margin: 0;
  font-size: 12px;
  color: #b91c1c;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 8px;
  padding: 6px 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.btn-retry {
  background: #fff;
  border: 1px solid #fca5a5;
  color: #b91c1c;
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.panel-footer {
  flex: 0 0 auto;
  padding: 10px 14px;
  border-top: 1px solid #f1f5f9;
  background: #fff;
}

.input-form {
  display: flex;
  gap: 8px;
  align-items: flex-end;
}

.chat-composer {
  min-width: 0;
  width: 0;
  flex: 1;
  max-height: 132px;
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 13px;
  font-family: inherit;
  line-height: 1.45;
  outline: none;
  resize: none;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.chat-composer:focus { border-color: #6366f1; }

.btn-send,
.btn-stop {
  flex: 0 0 auto;
  padding: 8px 14px;
  border: none;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.btn-send { background: #4f46e5; color: #fff; }
.btn-send:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-stop { background: #ef4444; color: #fff; }
</style>
