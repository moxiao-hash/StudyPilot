import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import AgentQuestionCard from '@/modules/floating-agent/AgentQuestionCard.vue'
import { useFloatingAgentStore } from '@/modules/floating-agent/floatingAgentStore'

beforeEach(() => { sessionStorage.clear(); setActivePinia(createPinia()) })
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
const question = { interactionId: 'int-native-0001', questionId: 'q-native-0001', text: '选择学习方向', options: [{ label: '路线' }, { label: '错题' }], selectionMode: 'single' as const }
function ask(store: ReturnType<typeof useFloatingAgentStore>) {
  store.sessionId = 'sess-native-question'
  store.applyEvent({ eventId: 'ask-native', sequence: 1, type: 'INTERACTION_REQUIRED', payload: {
    interactionId: question.interactionId, kind: 'question', question: {
      questionId: question.questionId, text: question.text, options: question.options, selectionMode: 'single',
    },
  } })
}
describe('M3 native question recovery', () => {
  it('projects the actual nested Harness question envelope', () => {
    const store = useFloatingAgentStore(); ask(store)
    expect(store.pendingQuestion).toEqual(question)
  })
  it('renders the text and emits one single choice on an explicit click', async () => {
    const card = mount(AgentQuestionCard, { props: { question } })
    expect(card.text()).toContain(question.text)
    await card.get('[data-testid="question-option-btn"]').trigger('click')
    expect(card.emitted('respond')).toEqual([['路线']])
  })
  it('retains multiple choices until the explicit confirm action', async () => {
    const card = mount(AgentQuestionCard, { props: { question: { ...question, selectionMode: 'multiple' } } })
    const choices = card.findAll('[data-testid="question-option-btn"]')
    await choices[0]!.trigger('click'); await choices[1]!.trigger('click')
    expect(card.emitted('respond')).toBeUndefined()
    await card.get('[data-testid="agent-question-submit"]').trigger('click')
    expect(card.emitted('respond')).toEqual([[['路线', '错题']]])
  })
  it('supports a question with no options using an explicit free-text answer', async () => {
    const card = mount(AgentQuestionCard, { props: { question: { ...question, options: [] } } })
    await card.get('[data-testid="agent-question-answer"]').setValue('每天学习三十分钟')
    await card.get('[data-testid="agent-question-submit"]').trigger('click')
    expect(card.emitted('respond')).toEqual([['每天学习三十分钟']])
  })
  it('keeps the question and avoids a fake answered bubble when delivery fails', async () => {
    const store = useFloatingAgentStore(); ask(store)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'UPSTREAM_FAILED' } }), { status: 502 })))
    await store.respondToQuestion('路线')
    expect(store.pendingQuestion?.interactionId).toBe(question.interactionId)
    expect(store.messages).toEqual([])
    expect(store.lastError).toContain('UPSTREAM_FAILED')
  })
})

it('replays prompt, answer, and assistant messages by durable event anchors', async () => {
  vi.stubGlobal('EventSource', class { close() {} })
  const snapshot = { status: 'READY', configVersion: 'cfg-history', userMessages: [
    { messageId: 'm1', content: '请选择学习方向', kind: 'prompt', afterSequence: 0 },
    { messageId: 'a1', content: '错题', kind: 'answer', afterSequence: 3 },
    { messageId: 'm2', content: '继续安排', kind: 'prompt', afterSequence: 8 },
  ] }
  const events = [
    { eventId: 't1', sequence: 1, type: 'TURN_STARTED', turnId: 'turn-1' },
    { eventId: 'q1', sequence: 3, type: 'INTERACTION_REQUIRED', turnId: 'turn-1', payload: { interactionId: 'i1', question: { questionId: 'q1', text: '方向？', options: [{ label: '错题' }], selectionMode: 'single' } } },
    { eventId: 's1', sequence: 6, type: 'PROGRESS', turnId: 'turn-1', payload: { stage: 'interaction' } },
    { eventId: 'r1', sequence: 7, type: 'ASSISTANT_MESSAGE', turnId: 'turn-1', payload: { content: '收到错题选择' } },
    { eventId: 'f1', sequence: 8, type: 'TURN_FINISHED', turnId: 'turn-1', payload: { endReason: 'COMPLETED' } },
    { eventId: 't2', sequence: 9, type: 'TURN_STARTED', turnId: 'turn-2' },
    { eventId: 'r2', sequence: 10, type: 'ASSISTANT_MESSAGE', turnId: 'turn-2', payload: { content: '继续复习' } },
    { eventId: 'f2', sequence: 11, type: 'TURN_FINISHED', turnId: 'turn-2', payload: { endReason: 'COMPLETED' } },
  ]
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(snapshot)))
    .mockResolvedValueOnce(new Response(JSON.stringify({ events }))))
  const store = useFloatingAgentStore()
  await store.switchSession('sess-anchored-history')
  expect(store.messages).toEqual([
    { role: 'user', content: '请选择学习方向' },
    { role: 'user', content: '错题' },
    { role: 'assistant', content: '收到错题选择' },
    { role: 'user', content: '继续安排' },
    { role: 'assistant', content: '继续复习' },
  ])
})
