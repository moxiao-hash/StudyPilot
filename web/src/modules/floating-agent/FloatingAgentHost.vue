<template>
  <div class="floating-agent-root" role="region" aria-label="StudyPilot 离线悬浮助手">
    <!-- 悬浮触发球：兼顾鼠标点击/拖动、键盘 Space/Enter、触屏 touchstart -->
    <button
      v-if="!store.open"
      ref="triggerRef"
      data-testid="floating-agent-trigger"
      class="floating-trigger"
      :class="{ 'is-working': store.working }"
      aria-label="打开 StudyPilot Agent 悬浮助手（离线演示）"
      aria-haspopup="dialog"
      :aria-expanded="store.open"
      tabindex="0"
      @click="onTriggerClick"
      @keydown.enter.prevent="store.openPanel"
      @keydown.space.prevent="store.openPanel"
    >
      <span class="trigger-icon" aria-hidden="true">✦</span>
      <span v-if="store.working" class="working-dot" aria-label="生成中" />
      <span class="trigger-badge">M1 离线</span>
    </button>

    <!-- 悬浮对话面板 -->
    <section
      v-if="store.open"
      data-testid="floating-agent-panel"
      class="floating-panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby="panel-title"
    >
      <header class="panel-header">
        <div class="header-title-wrap">
          <span class="panel-icon" aria-hidden="true">✦</span>
          <h2 id="panel-title" class="panel-title">StudyPilot Agent</h2>
          <span class="panel-tag">离线演示</span>
        </div>
        <div class="header-actions">
          <button
            class="icon-btn"
            title="新建会话"
            aria-label="新建会话"
            :disabled="store.restarting || store.working"
            @click="onNewConversation"
          >
            ↺
          </button>
          <button
            class="icon-btn close-btn"
            title="关闭面板"
            aria-label="关闭面板"
            @click="store.closePanel"
          >
            ✕
          </button>
        </div>
      </header>

      <!-- 必须展示的显著免责声明（派发卡 §11/§13 强制要求） -->
      <aside data-testid="offline-demo-banner" class="demo-banner">
        <span class="banner-icon" aria-hidden="true">ℹ️</span>
        <div class="banner-body">
          <p class="banner-text">
            <strong>离线演示 · 合成数据</strong>
            <span>（M1 工程闭环，不使用真实模型/用户数据/付费 API/写操作）</span>
          </p>
        </div>
      </aside>

      <!-- 状态胶囊：断线重连 / 工作中 / Stop / 真实故障 -->
      <div class="status-strip">
        <span
          v-if="store.connState === 'disconnected'"
          data-testid="reconnecting-badge"
          class="badge badge-warn"
        >
          ⚡ 断线重连中...
        </span>
        <span
          v-else-if="store.connState === 'connecting'"
          class="badge badge-info"
        >
          连接中...
        </span>
        <span
          v-if="store.streamFatal"
          data-testid="stream-fatal-badge"
          class="badge badge-warn"
        >
          事件流连接失败，请检查 Agent 服务
        </span>
        <span
          v-if="store.working"
          data-testid="working-indicator"
          class="badge badge-working"
        >
          <span class="spinner" aria-hidden="true" />
          正在思考与调用工具...
        </span>
        <button
          v-if="store.working"
          data-testid="stop-turn-btn"
          class="btn-stop"
          aria-label="停止生成"
          @click="store.requestStop()"
        >
          ⏹ 停止 (Stop)
        </button>
        <span
          v-if="store.endReason && store.endReason !== 'COMPLETED'"
          data-testid="end-reason-badge"
          class="badge badge-warn"
        >
          终态：{{ store.endReason }}
        </span>
        <span
          v-else-if="store.endReason === 'COMPLETED'"
          data-testid="end-reason-badge"
          class="badge badge-info"
        >
          已完成
        </span>
      </div>

      <!-- 真实网络/服务错误（不阻断原业务页，只在本面板显示） -->
      <div v-if="store.lastError" data-testid="agent-error-banner" class="error-banner">
        <span>⚠ {{ store.lastError }}</span>
        <button
          v-if="store.lastError.includes('4/4') || store.lastError.includes('limit reached')"
          data-testid="reclaim-and-retry-btn"
          class="btn-error-action"
          @click="store.restartSession()"
        >
          重置并清理会话
        </button>
      </div>

      <!-- 工具调用过程折叠卡片（先于消息或内嵌于消息） -->
      <div v-if="store.toolCalls.length > 0" class="tool-calls-container">
        <div class="tool-calls-header">
          <span class="tool-calls-title">🛠 工具调用过程 ({{ store.toolCalls.length }})</span>
        </div>
        <ul class="tool-calls-list">
          <li
            v-for="call in store.toolCalls"
            :key="call.callId"
            class="tool-call-item"
          >
            <span class="tool-name">{{ call.toolName }}</span>
            <span
              class="tool-status"
              :class="`status-${call.status.toLowerCase()}`"
            >
              {{ call.status }}
            </span>
            <span v-if="call.summary" class="tool-summary">{{ formatSummary(call.summary) }}</span>
          </li>
        </ul>
      </div>

      <!-- 消息气泡区 -->
      <div class="panel-body">
        <div v-if="store.messages.length === 0 && !store.activeTurn" class="empty-hint">
          <p>在任意业务页面向 Agent 提问：</p>
          <div class="quick-starters">
            <button
              v-for="s in quickStarters"
              :key="s"
              data-testid="quick-starter-btn"
              class="starter-chip"
              @click="submitPrompt(s)"
            >
              {{ s }}
            </button>
          </div>
        </div>

        <div v-for="(msg, idx) in store.messages" :key="idx" class="message-bubble" :class="`msg-${msg.role}`">
          <div class="msg-header">
            <span class="msg-role">{{ msg.role === 'user' ? '你' : 'StudyPilot Agent' }}</span>
          </div>
          <div class="msg-text">{{ msg.content }}</div>
        </div>

        <!-- 正在生成的流式文本（由 ASSISTANT_DELTA 累积） -->
        <div v-if="store.activeTurn" class="message-bubble msg-assistant streaming">
          <div class="msg-header">
            <span class="msg-role">StudyPilot Agent (流式)</span>
          </div>
          <div class="msg-text">{{ store.activeTurn.textContent }}</div>
        </div>
      </div>

      <!-- 输入栏 -->
      <footer class="panel-footer">
        <form class="input-form" @submit.prevent="onFormSubmit">
          <input
            v-model="inputQuery"
            class="chat-input"
            type="text"
            placeholder="输入关于学习进度、路线的问题..."
            :disabled="store.working"
            aria-label="输入消息"
            @keydown.enter.prevent="onFormSubmit"
          />
          <button
            class="btn-send"
            type="submit"
            :disabled="store.working || !inputQuery.trim()"
            aria-label="发送消息"
          >
            发送
          </button>
        </form>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useFloatingAgentStore } from './floatingAgentStore'

const store = useFloatingAgentStore()
const inputQuery = ref('')

// 派发卡要求提供的固定多轮测试问题（§11 / 设计 §7）
const quickStarters = [
  '我现在进度怎样？',
  '下一步先学什么？',
  '今天只有三十分钟呢？',
]

function onTriggerClick() {
  store.openPanel()
  // 面板打开即建立/复用会话并订阅事件流；失败仅显示在本面板，不阻断业务页
  void store.initSession()
}

function onNewConversation() {
  void store.restartSession()
}

function submitPrompt(text: string) {
  void store.sendUserMessage(text)
  inputQuery.value = ''
}

function onFormSubmit() {
  const q = inputQuery.value
  inputQuery.value = ''
  void store.sendUserMessage(q)
}

/** 工具摘要可读性：长 JSON 截断展示（完整数据在事件流中保留）。 */
function formatSummary(s: string): string {
  return s.length > 140 ? `${s.slice(0, 140)}…` : s
}

onBeforeUnmount(() => {
  store.dispose()
})
</script>

<style scoped>
.floating-agent-root {
  position: fixed;
  bottom: 24px;
  right: 24px;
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
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}

.floating-trigger:hover {
  transform: translateY(-2px);
  box-shadow: 0 14px 28px -5px rgba(79, 70, 229, 0.5);
}

.floating-trigger:focus-visible {
  outline: 3px solid #fbbf24;
  outline-offset: 2px;
}

.trigger-icon {
  font-size: 16px;
}

.trigger-badge {
  font-size: 11px;
  background: rgba(0, 0, 0, 0.25);
  padding: 2px 6px;
  border-radius: 4px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.working-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #34d399;
  animation: pulse 1.2s infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(1.3); }
}

.floating-panel {
  width: 380px;
  max-width: calc(100vw - 32px);
  height: 540px;
  max-height: calc(100vh - 48px);
  background: #ffffff;
  color: #1e293b;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.15), 0 8px 10px -6px rgba(0, 0, 0, 0.1);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #f1f5f9;
  background: #f8fafc;
}

.header-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
}

.panel-tag {
  font-size: 11px;
  background: #e0e7ff;
  color: #4338ca;
  padding: 2px 6px;
  border-radius: 4px;
  font-weight: 600;
}

.header-actions {
  display: flex;
  gap: 6px;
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

.icon-btn:hover {
  background: #e2e8f0;
  color: #0f172a;
}

.demo-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  background: #fffbeb;
  border-bottom: 1px solid #fef3c7;
  padding: 8px 14px;
  font-size: 12px;
  color: #92400e;
}

.banner-text {
  margin: 0;
  line-height: 1.4;
}

.banner-text span {
  display: block;
  font-size: 11px;
  color: #b45309;
}

.status-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #f1f5f9;
  font-size: 12px;
}

.badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.badge-warn {
  background: #fee2e2;
  color: #991b1b;
}

.badge-info {
  background: #e0f2fe;
  color: #075985;
}

.badge-working {
  background: #e0e7ff;
  color: #3730a3;
}

.btn-stop {
  background: #ef4444;
  color: #fff;
  border: none;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.btn-stop:hover {
  background: #dc2626;
}

.error-banner {
  background: #fef2f2;
  color: #991b1b;
  border-bottom: 1px solid #fecaca;
  padding: 6px 14px;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.btn-error-action {
  background: #dc2626;
  color: #ffffff;
  border: none;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.btn-error-action:hover {
  background: #b91c1c;
}

.tool-calls-container {
  padding: 8px 14px;
  background: #f1f5f9;
  border-bottom: 1px solid #e2e8f0;
  font-size: 12px;
  max-height: 110px;
  overflow-y: auto;
}

.tool-calls-title {
  font-weight: 600;
  color: #475569;
}

.tool-calls-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
}

.tool-call-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 0;
}

.tool-name {
  font-family: monospace;
  color: #1e293b;
}

.tool-status {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 4px;
  border-radius: 3px;
}

.tool-status.status-succeeded { background: #dcfce7; color: #166534; }
.tool-status.status-running { background: #e0e7ff; color: #3730a3; }
.tool-status.status-failed { background: #fee2e2; color: #991b1b; }

.tool-summary {
  color: #64748b;
  font-size: 11px;
}

.panel-body {
  flex: 1;
  padding: 12px 14px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.empty-hint {
  color: #64748b;
  font-size: 13px;
}

.quick-starters {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
}

.starter-chip {
  text-align: left;
  background: #f8fafc;
  border: 1px solid #cbd5e1;
  padding: 6px 10px;
  border-radius: 8px;
  font-size: 12px;
  color: #334155;
  cursor: pointer;
  transition: all 0.15s;
}

.starter-chip:hover {
  background: #e2e8f0;
  color: #0f172a;
  border-color: #94a3b8;
}

.message-bubble {
  max-width: 85%;
  padding: 8px 12px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.45;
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

.msg-header {
  font-size: 10px;
  font-weight: 600;
  opacity: 0.75;
  margin-bottom: 2px;
}

.panel-footer {
  padding: 10px 14px;
  border-top: 1px solid #f1f5f9;
  background: #ffffff;
}

.input-form {
  display: flex;
  gap: 8px;
}

.chat-input {
  flex: 1;
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 13px;
  outline: none;
}

.chat-input:focus {
  border-color: #6366f1;
}

.btn-send {
  padding: 8px 14px;
  background: #4f46e5;
  color: #fff;
  border: none;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.btn-send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
