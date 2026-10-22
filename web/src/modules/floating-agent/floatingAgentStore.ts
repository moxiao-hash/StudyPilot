// M1-Z1 薄前端 store：悬浮 Agent 状态机（离线演示合成数据）。
// 仅消费 M1 契约事件（ASSISTANT_DELTA, CALL_*, TURN_*, INTERACTION_REQUIRED 等）。
// 不订阅第二套 AgentHandle；后端唯一 TS 控制插件负责真实 Runtime。
import { ref } from 'vue'
import { defineStore } from 'pinia'

export type ConnState = 'idle' | 'connecting' | 'connected' | 'disconnected'

export interface FloatingAgentEvent {
  eventId: string
  sequence: number
  type: string
  turnId?: string
  callId?: string
  payload?: Record<string, unknown>
}

export interface ToolCallView {
  callId: string
  toolName: string
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'PENDING' | 'DENIED'
  summary?: string
}

export interface TurnView {
  turnId: string
  textContent: string
}

export const useFloatingAgentStore = defineStore('floatingAgent', () => {
  // 离线演示
  const offlineDemo = ref(true)
  const demoLabel = ref('离线演示 · 合成数据（M1，不接真实模型/用户数据）')

  const open = ref(false)
  const working = ref(false)
  const stopRequested = ref(false)
  const endReason = ref<string | null>(null)
  const connState = ref<ConnState>('idle')
  const lastSequence = ref(0)
  const seenEventIds = ref(new Set<string>())
  const turnText = ref('')
  const activeTurnId = ref<string | null>(null)
  const toolCalls = ref<ToolCallView[]>([])

  const activeTurn = ref<TurnView | null>(null)

  function openPanel() {
    open.value = true
  }
  function closePanel() {
    open.value = false
  }

  function applyEvent(e: FloatingAgentEvent) {
    if (seenEventIds.value.has(e.eventId)) return
    seenEventIds.value.add(e.eventId)
    if (e.sequence > lastSequence.value) lastSequence.value = e.sequence
    switch (e.type) {
      case 'TURN_STARTED':
        activeTurnId.value = e.turnId ?? null
        working.value = true
        endReason.value = null
        break
      case 'ASSISTANT_DELTA': {
        const content = (e.payload?.content as string) ?? ''
        turnText.value += content
        if (!activeTurn.value) {
          activeTurn.value = { turnId: e.turnId ?? '', textContent: content }
        } else {
          activeTurn.value.textContent += content
        }
        break
      }
      case 'ASSISTANT_MESSAGE': {
        // 完整回复替换正在累积的 delta 文本（契约：完整消息一次到达时）
        const content = (e.payload?.content as string) ?? ''
        if (!activeTurn.value) {
          activeTurn.value = { turnId: e.turnId ?? '', textContent: content }
        } else {
          activeTurn.value.textContent = content
        }
        break
      }
      case 'CALL_STARTED': {
        const callId = e.callId ?? ''
        toolCalls.value.push({ callId, toolName: (e.payload?.toolName as string) ?? '', status: 'RUNNING' })
        break
      }
      case 'CALL_FINISHED': {
        const callId = e.callId ?? ''
        const call = toolCalls.value.find(c => c.callId === callId)
        if (call) {
          call.status = ((e.payload?.status as ToolCallView['status']) ?? 'FAILED')
          call.summary = (e.payload?.summary as string) ?? undefined
        }
        break
      }
      case 'TURN_FINISHED':
        working.value = false
        stopRequested.value = false
        endReason.value = (e.payload?.endReason as string) ?? 'FAILED'
        break
      case 'ERROR':
        working.value = false
        endReason.value = 'FAILED'
        break
    }
  }

  function markConnecting() { connState.value = 'connecting' }
  function markConnected() { connState.value = 'connected' }
  function markDisconnected() { connState.value = 'disconnected' }

  function stop() {
    stopRequested.value = true
  }

  function newTurn() {
    activeTurn.value = null
    turnText.value = ''
    activeTurnId.value = null
    toolCalls.value = []
    lastSequence.value = 0
    seenEventIds.value = new Set()
    working.value = false
    endReason.value = null
    stopRequested.value = false
  }

  return {
    offlineDemo,
    demoLabel,
    open,
    openPanel,
    closePanel,
    working,
    stopRequested,
    stop,
    newTurn,
    endReason,
    connState,
    markConnecting,
    markConnected,
    markDisconnected,
    lastSequence,
    seenEventIds,
    activeTurn,
    activeTurnId,
    toolCalls,
    applyEvent,
  }
})
