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

    <!-- 纯聊天窗口：仅对话 + 输入发送 + M3 会话历史/提问卡片/插话；支持网页内拖拽位置与调整大小 -->
    <section
      v-if="store.open"
      data-testid="floating-agent-panel"
      class="floating-panel"
      :class="{ 'is-interacting': isInteracting }"
      :style="panelStyle"
      role="dialog"
      aria-modal="false"
      aria-labelledby="panel-title"
      @wheel="onPanelWheel"
      @touchstart.passive="onTouchStart"
      @touchmove="onPanelTouchMove"
      @keydown="onPanelKeydown"
      @dragover.prevent
      @drop.prevent="onPanelDrop"
    >
      <div
        v-for="dir in RESIZE_DIRS"
        :key="dir"
        class="resize-handle"
        :class="`resize-${dir}`"
        :data-testid="`floating-resize-${dir}`"
        aria-hidden="true"
        @mousedown.prevent.stop="startResize(dir, $event)"
      />
      <header
        class="panel-header"
        data-testid="floating-panel-header"
        @mousedown="startDrag"
      >
        <h2 id="panel-title" class="panel-title">StudyPilot Agent</h2>
        <div class="header-actions">
          <button
            type="button"
            class="icon-btn"
            data-testid="floating-history-btn"
            title="历史会话"
            aria-label="历史会话"
            @click="store.toggleHistory()"
          >
            历史
          </button>
          <button
            type="button"
            class="icon-btn"
            data-testid="floating-new-session-btn"
            title="新建会话"
            aria-label="新建会话"
            @click="store.startNewSession()"
          >
            新建
          </button>
          <button
            type="button"
            class="icon-btn close-btn"
            title="关闭窗口"
            aria-label="关闭窗口"
            @click="store.closePanel"
          >
            ✕
          </button>
        </div>
      </header>

      <div
        v-if="store.showHistory"
        class="history-drawer"
        data-testid="floating-history-list"
        role="region"
        aria-label="历史会话列表"
      >
        <p v-if="store.sessionHistory.length === 0" class="history-empty">
          暂无历史会话
        </p>
        <button
          v-for="item in store.sessionHistory"
          :key="item.sessionId"
          type="button"
          class="history-item"
          :class="{ 'is-current': item.sessionId === store.sessionId }"
          data-testid="floating-history-item"
          :data-session-id="item.sessionId"
          @click="store.switchSession(item.sessionId)"
        >
          <span class="history-title">{{ item.title || '新对话' }}</span>
          <span v-if="item.sessionId === store.sessionId" class="history-tag">当前</span>
        </button>
      </div>

      <div ref="scrollRegion" class="panel-scroll" data-testid="panel-scroll" role="region" aria-label="对话内容" tabindex="0" @scroll="onContentScroll">
        <p v-if="store.messages.length === 0 && !store.activeTurn && !store.pendingQuestion && !store.working" class="empty-hint">
          有什么想聊的？直接输入即可。
        </p>

        <div v-for="(msg, idx) in store.messages" :key="idx" class="message-bubble" :class="`msg-${msg.role}`">
          <div v-if="msg.attachments && msg.attachments.length > 0" class="msg-attachments">
            <template v-for="att in msg.attachments" :key="att.attachmentId">
              <a
                v-if="att.isImage"
                class="msg-att-image-link"
                :href="attachmentUrl(att.previewUrl)"
                target="_blank"
                rel="noopener noreferrer"
              >
                <img class="msg-att-image" :src="attachmentUrl(att.previewUrl)" :alt="att.filename" />
              </a>
              <span v-else class="msg-att-file">
                📎 {{ att.filename }}（{{ formatSize(att.sizeBytes) }}）
              </span>
            </template>
          </div>
          <AiMarkdownMessage :content="msg.content" />
        </div>

        <div v-if="store.activeTurn && store.activeTurn.textContent.trim().length > 0" class="message-bubble msg-assistant streaming">
          <AiMarkdownMessage :content="store.activeTurn.textContent" />
        </div>

        <div
          v-if="store.working && !store.pendingQuestion"
          class="thinking-indicator"
          data-testid="agent-working-indicator"
          role="status"
          aria-live="polite"
        >
          <span class="thinking-spinner" aria-hidden="true" />
          <span class="thinking-text">{{ workingStatusLabel }}</span>
        </div>

        <AgentTaskActionCard
          v-for="action in store.taskActions"
          :key="action.actionId"
          :action="action"
          :busy="store.taskActionBusy[action.actionId]"
          @confirm="store.updateTaskAction(action.actionId, 'confirm')"
          @reject="store.updateTaskAction(action.actionId, 'reject')"
          @refresh="store.updateTaskAction(action.actionId, 'refresh')"
        />

        <AgentQuestionCard
          v-if="store.pendingQuestion"
          :question="store.pendingQuestion"
          :submitting="store.questionSubmitting"
          @respond="onQuestionRespond"
        />

        <p v-if="store.lastError" class="chat-error-line" data-testid="chat-error-line">
          {{ failureHint }}
          <button
            v-if="canRetry"
            class="btn-retry"
            data-testid="chat-retry-btn"
            :disabled="store.restarting"
            @click="onRetry"
          >
            重试
          </button>
          <RouterLink v-else class="btn-retry" to="/settings?section=ai">去设置</RouterLink>
        </p>
      </div>

      <footer class="panel-footer">
        <div v-if="store.attachmentError" class="attachment-error" data-testid="attachment-error">
          {{ store.attachmentError }}
        </div>
        <div v-if="store.uploadingAttachment" class="attachment-uploading" data-testid="attachment-uploading">
          <span class="thinking-spinner" aria-hidden="true" />
          <span>正在上传附件…</span>
        </div>
        <div v-if="store.pendingAttachments.length > 0" class="pending-attachments" data-testid="pending-attachments">
          <div v-for="att in store.pendingAttachments" :key="att.attachmentId" class="pending-att-item">
            <img
              v-if="att.isImage"
              class="pending-att-thumb"
              :src="attachmentUrl(att.previewUrl)"
              :alt="att.filename"
            />
            <span v-else class="pending-att-icon" aria-hidden="true">📄</span>
            <span class="pending-att-name" :title="att.filename">{{ att.filename }}</span>
            <span class="pending-att-size">{{ formatSize(att.sizeBytes) }}</span>
            <button
              type="button"
              class="pending-att-remove"
              :aria-label="`移除 ${att.filename}`"
              @click="store.removePendingAttachment(att.attachmentId)"
            >
              ×
            </button>
          </div>
        </div>
        <form class="input-form" @submit.prevent="onSubmit">
          <input
            ref="fileInputRef"
            type="file"
            multiple
            class="sr-only-file"
            data-testid="chat-file-input"
            @change="onFileSelected"
          />
          <button
            type="button"
            class="btn-attach"
            data-testid="chat-attach-btn"
            title="上传图片或文件（最大 100MB，支持粘贴或拖拽）"
            aria-label="上传图片或文件"
            :disabled="store.uploadingAttachment"
            @click="triggerFilePicker"
          >
            📎
          </button>
          <textarea
            ref="composerRef"
            v-model="inputQuery"
            class="chat-composer"
            data-testid="chat-composer"
            rows="1"
            placeholder="输入消息，支持粘贴或拖拽附件"
            aria-label="输入消息"
            @input="onComposerInput"
            @keydown.enter="onComposerEnter"
            @paste="onComposerPaste"
          />
          <button
            v-if="!store.working"
            class="btn-send"
            type="submit"
            data-testid="chat-send-btn"
            :disabled="(!inputQuery.trim() && store.pendingAttachments.length === 0) || store.uploadingAttachment"
            aria-label="发送消息"
          >
            发送
          </button>
          <template v-else>
            <button
              v-if="inputQuery.trim()"
              class="btn-steer"
              type="button"
              data-testid="chat-steer-btn"
              aria-label="插话补充"
              @click="onSteer"
            >
              插话
            </button>
            <button
              class="btn-stop"
              type="button"
              data-testid="chat-stop-btn"
              aria-label="停止生成"
              @click="store.requestStop()"
            >
              停止
            </button>
          </template>
        </form>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AiMarkdownMessage from '@/components/AiMarkdownMessage.vue'
import { FROZEN_RESOURCE_MATRIX, resolveNamedRouteFromUiAction } from '@/modules/assistant/uiActionDispatcher'
import { useUiActionAdapterStore } from '@/stores/uiActionAdapter'
import AgentQuestionCard from './AgentQuestionCard.vue'
import AgentTaskActionCard from './AgentTaskActionCard.vue'
import { defaultBaseUrl, resolveAttachmentUrl } from './floatingAgentClient'
import { useFloatingAgentStore } from './floatingAgentStore'
import { extractPageContextFromRoute } from './pageContext'

const store = useFloatingAgentStore()
const inputQuery = ref('')
const scrollRegion = ref<HTMLElement | null>(null)
const composerRef = ref<HTMLTextAreaElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
let followLatest = true
let touchY = 0
let lastSent = ''

const RESIZE_DIRS = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'] as const
type ResizeDir = (typeof RESIZE_DIRS)[number]

const DEFAULT_WIDTH = 380
const DEFAULT_HEIGHT = 540
const MIN_WIDTH = 300
const MIN_HEIGHT = 360
const EDGE_MARGIN = 16

const panelWidth = ref(DEFAULT_WIDTH)
const panelHeight = ref(DEFAULT_HEIGHT)
const panelLeft = ref<number | null>(null)
const panelTop = ref<number | null>(null)
const isInteracting = ref(false)

function getViewportSize() {
  if (typeof window === 'undefined') return { vw: 1280, vh: 800 }
  return {
    vw: Math.max(window.innerWidth || 1280, MIN_WIDTH),
    vh: Math.max(window.innerHeight || 800, MIN_HEIGHT),
  }
}

function clampRect(left: number, top: number, width: number, height: number) {
  const { vw, vh } = getViewportSize()
  const w = Math.min(Math.max(width, MIN_WIDTH), vw)
  const h = Math.min(Math.max(height, MIN_HEIGHT), vh)
  const l = Math.min(Math.max(0, left), Math.max(0, vw - w))
  const t = Math.min(Math.max(0, top), Math.max(0, vh - h))
  return { left: l, top: t, width: w, height: h }
}

function getCurrentRect() {
  const { vw, vh } = getViewportSize()
  const w = Math.min(panelWidth.value, vw)
  const h = Math.min(panelHeight.value, vh)
  const l = panelLeft.value ?? Math.max(0, vw - w - EDGE_MARGIN)
  const t = panelTop.value ?? Math.max(0, vh - h - EDGE_MARGIN)
  return clampRect(l, t, w, h)
}

const panelStyle = computed(() => {
  const style: Record<string, string> = {
    width: `${panelWidth.value}px`,
    height: `${panelHeight.value}px`,
  }
  if (panelLeft.value !== null && panelTop.value !== null) {
    style.left = `${panelLeft.value}px`
    style.top = `${panelTop.value}px`
    style.right = 'auto'
    style.bottom = 'auto'
  }
  return style
})

const INTERACTION_IDLE_MS = 350
let activeCleanup: (() => void) | null = null
let idleTimer: ReturnType<typeof setTimeout> | null = null

function clearIdleTimer() {
  if (idleTimer !== null) {
    clearTimeout(idleTimer)
    idleTimer = null
  }
}

function scheduleIdleRelease() {
  clearIdleTimer()
  idleTimer = setTimeout(() => {
    stopInteraction()
  }, INTERACTION_IDLE_MS)
}

function isPrimaryButtonReleased(e: MouseEvent): boolean {
  return typeof e.buttons === 'number' && (e.buttons & 1) === 0
}

function stopInteraction() {
  clearIdleTimer()
  if (activeCleanup) {
    activeCleanup()
    activeCleanup = null
  }
  isInteracting.value = false
}

function bindGlobalPointerEnd(onMove: (e: MouseEvent) => void, onUp: () => void) {
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp, true)
  window.addEventListener('pointerup', onUp, true)
  window.addEventListener('pointercancel', onUp, true)
  window.addEventListener('blur', onUp)
  document.addEventListener('mouseleave', onUp)
  activeCleanup = () => {
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp, true)
    window.removeEventListener('pointerup', onUp, true)
    window.removeEventListener('pointercancel', onUp, true)
    window.removeEventListener('blur', onUp)
    document.removeEventListener('mouseleave', onUp)
  }
}

function startDrag(event: MouseEvent) {
  if (event.button !== 0) return
  const target = event.target as HTMLElement | null
  if (target?.closest('button, a, input, textarea, select')) return
  event.preventDefault()
  stopInteraction()

  const startX = event.clientX
  const startY = event.clientY
  const initial = getCurrentRect()
  panelWidth.value = initial.width
  panelHeight.value = initial.height
  panelLeft.value = initial.left
  panelTop.value = initial.top
  isInteracting.value = true

  const onMove = (e: MouseEvent) => {
    if (isPrimaryButtonReleased(e)) {
      stopInteraction()
      return
    }
    const dx = e.clientX - startX
    const dy = e.clientY - startY
    const next = clampRect(initial.left + dx, initial.top + dy, initial.width, initial.height)
    panelLeft.value = next.left
    panelTop.value = next.top
    scheduleIdleRelease()
  }

  const onUp = () => {
    stopInteraction()
  }

  bindGlobalPointerEnd(onMove, onUp)
}

function startResize(dir: ResizeDir, event: MouseEvent) {
  if (event.button !== 0) return
  stopInteraction()

  const startX = event.clientX
  const startY = event.clientY
  const initial = getCurrentRect()
  const rightEdge = initial.left + initial.width
  const bottomEdge = initial.top + initial.height
  panelWidth.value = initial.width
  panelHeight.value = initial.height
  panelLeft.value = initial.left
  panelTop.value = initial.top
  isInteracting.value = true

  const onMove = (e: MouseEvent) => {
    if (isPrimaryButtonReleased(e)) {
      stopInteraction()
      return
    }
    const { vw, vh } = getViewportSize()
    const dx = e.clientX - startX
    const dy = e.clientY - startY

    let nextLeft = initial.left
    let nextTop = initial.top
    let nextWidth = initial.width
    let nextHeight = initial.height

    if (dir.includes('e')) {
      nextWidth = Math.min(Math.max(initial.width + dx, MIN_WIDTH), vw - initial.left)
    }
    if (dir.includes('s')) {
      nextHeight = Math.min(Math.max(initial.height + dy, MIN_HEIGHT), vh - initial.top)
    }
    if (dir.includes('w')) {
      const maxLeft = rightEdge - MIN_WIDTH
      nextLeft = Math.min(Math.max(0, initial.left + dx), Math.max(0, maxLeft))
      nextWidth = rightEdge - nextLeft
    }
    if (dir.includes('n')) {
      const maxTop = bottomEdge - MIN_HEIGHT
      nextTop = Math.min(Math.max(0, initial.top + dy), Math.max(0, maxTop))
      nextHeight = bottomEdge - nextTop
    }

    const clamped = clampRect(nextLeft, nextTop, nextWidth, nextHeight)
    panelLeft.value = clamped.left
    panelTop.value = clamped.top
    panelWidth.value = clamped.width
    panelHeight.value = clamped.height
    scheduleIdleRelease()
  }

  const onUp = () => {
    stopInteraction()
  }

  bindGlobalPointerEnd(onMove, onUp)
}

function onWindowResize() {
  if (panelLeft.value === null && panelTop.value === null) return
  const clamped = getCurrentRect()
  panelLeft.value = clamped.left
  panelTop.value = clamped.top
  panelWidth.value = clamped.width
  panelHeight.value = clamped.height
}

let routerInstance: ReturnType<typeof useRouter> | null = null
try {
  routerInstance = useRouter()
} catch {
  routerInstance = null
}

function onBusinessDataChanged(event: Event) {
  const detail = (event as CustomEvent<{ toolName?: string; data?: Record<string, unknown> }>).detail
  if (detail?.toolName === 'navigation.resolve' && detail.data && typeof detail.data.routeKey === 'string') {
    const resolved = resolveNamedRouteFromUiAction({
      routeKey: detail.data.routeKey,
      params: (detail.data.params as Record<string, string> | undefined) ?? {},
    })
    if (resolved && routerInstance) {
      void routerInstance.push(resolved)
    }
    return
  }
  try {
    const adapterStore = useUiActionAdapterStore()
    for (const [routeKey, page] of adapterStore.adapters.entries()) {
      const resourceKey = FROZEN_RESOURCE_MATRIX[routeKey] ?? routeKey
      void Promise.resolve(page.resourceManager?.refresh(resourceKey)).catch(() => {})
    }
  } catch {
    // pinia not mounted in minimal test
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', onWindowResize)
    window.addEventListener('studypilot:business-data-changed', onBusinessDataChanged)
  }
  if (store.shouldAutoRestorePanel()) {
    store.openPanel()
    void store.initSession()
  }
})

try {
  const route = useRoute()
  if (route) {
    watch(
      () => [route.path, route.name, route.params, route.query],
      () => {
        store.setPageContext(
          extractPageContextFromRoute({
            path: route.path,
            name: route.name,
            params: route.params as Record<string, unknown>,
            query: route.query as Record<string, unknown>,
          }),
        )
      },
      { immediate: true, deep: true },
    )
  }
} catch {
  // Router not installed in minimal unit mounts
}

const canRetry = ref(true)
const failureHint = ref('')
let closedSessionError = false

const workingStatusLabel = computed(() => {
  if (store.toolCalls.some((call) => call.status === 'RUNNING')) {
    return '正在查询与处理…'
  }
  if (store.activeTurn?.textContent?.trim()) {
    return '正在生成回复…'
  }
  return '正在思考中…'
})

watch(
  () => store.working,
  (isWorking) => {
    if (isWorking && followLatest) {
      void nextTick(() => {
        if (scrollRegion.value) {
          scrollRegion.value.scrollTop = scrollRegion.value.scrollHeight
        }
      })
    }
  },
)

watch(
  () => store.lastError,
  message => {
    const text = String(message ?? '')
    closedSessionError = /原会话不可恢复|\b(?:SESSION_)?CLOSED\b/.test(text)
    if (closedSessionError) {
      failureHint.value = '上次对话已结束，点击「重试」开启新对话。'
      canRetry.value = true
      return
    }
    if (!text) {
      failureHint.value = ''
      return
    }
    if (text.includes('4/4') || text.includes('limit reached')) {
      failureHint.value = '当前实例已满，稍后再试。'
      canRetry.value = true
      return
    }
    if (text.includes('官方 Key 未配置')) {
      failureHint.value = '当前模型尚未配置 API Key，请先到「设置 → AI 与连接」填写并保存。'
      canRetry.value = false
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

function isScrollable(el: HTMLElement | null): boolean {
  return !!el && el.scrollHeight > el.clientHeight
}

function atBoundary(el: HTMLElement, deltaY: number): boolean {
  if (deltaY < 0) return el.scrollTop <= 0
  if (deltaY > 0) return el.scrollTop + el.clientHeight >= el.scrollHeight - 1
  return false
}

function findScrollableAncestor(target: EventTarget | null, boundaryRoot: HTMLElement | null): HTMLElement | null {
  let node = target instanceof HTMLElement ? target : null
  while (node && node !== boundaryRoot) {
    if (isScrollable(node)) return node
    node = node.parentElement
  }
  return isScrollable(boundaryRoot) ? boundaryRoot : null
}

function onPanelWheel(event: WheelEvent) {
  const region = scrollRegion.value
  const scroller = findScrollableAncestor(event.target, region)
  if (!scroller || atBoundary(scroller, event.deltaY)) event.preventDefault()
  event.stopPropagation()
}

function onTouchStart(event: TouchEvent) {
  touchY = event.touches[0]?.clientY ?? 0
}

function onPanelTouchMove(event: TouchEvent) {
  const currentY = event.touches[0]?.clientY ?? touchY
  const deltaY = touchY - currentY
  touchY = currentY
  const region = scrollRegion.value
  const scroller = findScrollableAncestor(event.target, region)
  if (!scroller || atBoundary(scroller, deltaY)) event.preventDefault()
  event.stopPropagation()
}

function onPanelKeydown(event: KeyboardEvent) {
  const target = event.target as HTMLElement | null
  if (target && (target.tagName === 'TEXTAREA' || target.tagName === 'INPUT')) return
  const region = scrollRegion.value
  if (!region) return
  const deltas: Record<string, number> = {
    ArrowDown: 40,
    ArrowUp: -40,
    PageDown: region.clientHeight * .85,
    PageUp: -region.clientHeight * .85,
    Home: -region.scrollHeight,
    End: region.scrollHeight,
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
  if (!el.value) {
    el.style.height = '36px'
    el.style.overflowY = 'hidden'
    return
  }
  el.style.height = '36px'
  const next = Math.min(Math.max(el.scrollHeight, 36), 120)
  el.style.height = `${next}px`
  el.style.overflowY = el.scrollHeight > 120 ? 'auto' : 'hidden'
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
  if (store.working) {
    onSteer()
  } else {
    onSubmit()
  }
}

function attachmentUrl(previewUrl: string): string {
  return resolveAttachmentUrl(defaultBaseUrl(), previewUrl)
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function triggerFilePicker() {
  fileInputRef.value?.click()
}

function onFileSelected(event: Event) {
  const input = event.target as HTMLInputElement | null
  const files = input?.files ? Array.from(input.files) : []
  if (files.length > 0) {
    void store.uploadFiles(files)
  }
  if (input) input.value = ''
}

function onComposerPaste(event: ClipboardEvent) {
  const files = Array.from(event.clipboardData?.files ?? [])
  if (files.length > 0) {
    event.preventDefault()
    void store.uploadFiles(files)
  }
}

function onPanelDrop(event: DragEvent) {
  const files = Array.from(event.dataTransfer?.files ?? [])
  if (files.length > 0) {
    void store.uploadFiles(files)
  }
}

function onSubmit() {
  const text = inputQuery.value.trim()
  if ((!text && store.pendingAttachments.length === 0) || store.working || store.uploadingAttachment) return
  lastSent = text || '请查看我上传的附件。'
  inputQuery.value = ''
  nextTick(() => resizeComposer(composerRef.value))
  void store.sendUserMessage(text)
}

function onSteer() {
  const text = inputQuery.value.trim()
  if (!text || !store.working) return
  inputQuery.value = ''
  nextTick(() => resizeComposer(composerRef.value))
  void store.steerUserMessage(text)
}

function onQuestionRespond(answer: string | string[]) {
  void store.respondToQuestion(answer)
}

async function onRetry() {
  if (closedSessionError) {
    const previousSessionId = store.sessionId
    const message = lastSent
    await store.restartSession()
    if (message && store.sessionId && store.sessionId !== previousSessionId && !store.lastError) {
      await store.sendUserMessage(message)
    }
    return
  }
  store.lastError = null
  if (lastSent) void store.sendUserMessage(lastSent)
  else void store.initSession()
}

watch(() => [store.messages.length, store.activeTurn?.textContent, store.pendingQuestion], async () => {
  if (!followLatest) return
  await nextTick()
  const region = scrollRegion.value
  if (region) region.scrollTop = region.scrollHeight
})

onBeforeUnmount(() => {
  stopInteraction()
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', onWindowResize)
    window.removeEventListener('studypilot:business-data-changed', onBusinessDataChanged)
  }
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
  position: fixed;
  right: 16px;
  bottom: 16px;
  box-sizing: border-box;
  width: 380px;
  max-width: 100vw;
  height: 540px;
  max-height: 100vh;
  max-height: 100dvh;
  background: #fff;
  color: #1e293b;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.15), 0 8px 10px -6px rgba(0, 0, 0, 0.1);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.floating-panel.is-interacting {
  user-select: none;
}

.resize-handle {
  position: absolute;
  z-index: 20;
}

.resize-n { top: 0; left: 10px; right: 10px; height: 6px; cursor: ns-resize; }
.resize-s { bottom: 0; left: 10px; right: 10px; height: 6px; cursor: ns-resize; }
.resize-e { right: 0; top: 10px; bottom: 10px; width: 6px; cursor: ew-resize; }
.resize-w { left: 0; top: 10px; bottom: 10px; width: 6px; cursor: ew-resize; }
.resize-nw { top: 0; left: 0; width: 12px; height: 12px; cursor: nwse-resize; z-index: 21; }
.resize-ne { top: 0; right: 0; width: 12px; height: 12px; cursor: nesw-resize; z-index: 21; }
.resize-sw { bottom: 0; left: 0; width: 12px; height: 12px; cursor: nesw-resize; z-index: 21; }
.resize-se { bottom: 0; right: 0; width: 12px; height: 12px; cursor: nwse-resize; z-index: 21; }

.panel-header {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #f1f5f9;
  background: #f8fafc;
  cursor: move;
  user-select: none;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 4px;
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
  font-size: 12px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
  color: #64748b;
}

.icon-btn:hover { background: #e2e8f0; color: #0f172a; }

.history-drawer {
  flex: 0 0 auto;
  max-height: 180px;
  overflow-y: auto;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.history-empty {
  margin: 4px 0;
  font-size: 12px;
  color: #64748b;
}

.history-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  text-align: left;
  padding: 6px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: #fff;
  color: #1e293b;
  font-size: 12px;
  cursor: pointer;
}

.history-item:hover {
  border-color: #cbd5e1;
  background: #f1f5f9;
}

.history-item.is-current {
  border-color: #6366f1;
  background: #eef2ff;
}

.history-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 260px;
}

.history-tag {
  font-size: 10px;
  font-weight: 600;
  color: #4f46e5;
  padding: 1px 6px;
  background: #e0e7ff;
  border-radius: 999px;
}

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

.thinking-indicator {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  border-radius: 999px;
  background: #eef2ff;
  border: 1px solid #e0e7ff;
  color: #4338ca;
  font-size: 12px;
  font-weight: 500;
}

.thinking-spinner {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid #c7d2fe;
  border-top-color: #4f46e5;
  animation: agent-spin 0.75s linear infinite;
  flex-shrink: 0;
}

.thinking-text {
  line-height: 1.2;
}

@keyframes agent-spin {
  to { transform: rotate(360deg); }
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
  box-sizing: border-box;
  min-width: 0;
  width: 0;
  flex: 1;
  height: 36px;
  min-height: 36px;
  max-height: 120px;
  padding: 7px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 13px;
  font-family: inherit;
  line-height: 20px;
  outline: none;
  resize: none;
  overflow-y: hidden;
  overscroll-behavior: contain;
}

.chat-composer:focus { border-color: #6366f1; }

.btn-send,
.btn-steer,
.btn-stop {
  box-sizing: border-box;
  flex: 0 0 auto;
  height: 36px;
  padding: 0 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
}

.btn-send { background: #4f46e5; color: #fff; }
.btn-send:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-steer { background: #0ea5e9; color: #fff; }
.btn-stop { background: #ef4444; color: #fff; }

.sr-only-file {
  display: none;
}

.btn-attach {
  box-sizing: border-box;
  flex: 0 0 auto;
  width: 36px;
  height: 36px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #f8fafc;
  cursor: pointer;
  display: grid;
  place-items: center;
  font-size: 15px;
}
.btn-attach:hover:not(:disabled) {
  border-color: #6366f1;
  background: #eef2ff;
}
.btn-attach:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.pending-attachments {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}

.pending-att-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 4px 8px;
  border-radius: 8px;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  font-size: 12px;
  color: #1e293b;
}

.pending-att-thumb {
  width: 24px;
  height: 24px;
  border-radius: 4px;
  object-fit: cover;
  flex-shrink: 0;
}

.pending-att-name {
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pending-att-size {
  color: #64748b;
  font-size: 11px;
}

.pending-att-remove {
  border: none;
  background: transparent;
  color: #64748b;
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
  padding: 0 2px;
}
.pending-att-remove:hover {
  color: #ef4444;
}

.attachment-uploading {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #4338ca;
  margin-bottom: 6px;
}

.attachment-error {
  font-size: 12px;
  color: #b91c1c;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 6px;
  padding: 4px 8px;
  margin-bottom: 6px;
}

.msg-attachments {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 6px;
}

.msg-att-image {
  display: block;
  max-width: 100%;
  max-height: 220px;
  border-radius: 8px;
  object-fit: contain;
}

.msg-att-file {
  display: inline-block;
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.16);
  font-size: 12px;
}
</style>
