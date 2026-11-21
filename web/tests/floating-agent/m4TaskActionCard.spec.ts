import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import AgentTaskActionCard from '@/modules/floating-agent/AgentTaskActionCard.vue'
import type { TaskActionStatus, TaskActionView } from '@/modules/floating-agent/AgentTaskActionCard.vue'

const action: TaskActionView = {
  actionId: 'act-m4-0001',
  summary: '把「线性代数」任务标记为已完成',
  status: 'WAITING_CONFIRMATION',
  arguments: { taskId: 'task-42', expectedVersion: 3, status: 'DONE' },
  expiresAt: '2026-11-21T06:00:00Z',
}
const card = (patch: Partial<TaskActionView> = {}, busy?: boolean) =>
  mount(AgentTaskActionCard, { props: { action: { ...action, ...patch }, busy } })

describe('M4 task action card', () => {
  it('renders the summary, arguments, and a Chinese status label', () => {
    const wrapper = card()
    expect(wrapper.text()).toContain(action.summary)
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('等待确认')
    expect(wrapper.text()).toContain('task-42')
    expect(wrapper.text()).toContain('3')
    expect(wrapper.text()).toContain('DONE')
  })

  it('only offers confirm and reject, each emitting solely on its own click', async () => {
    const wrapper = card()
    expect(wrapper.find('[data-testid="task-action-refresh"]').exists()).toBe(false)
    await wrapper.get('[data-testid="task-action-confirm"]').trigger('click')
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    expect(wrapper.emitted('reject')).toBeUndefined()
  })

  it('rejects without confirming and performs no auto submission', async () => {
    const wrapper = card()
    await wrapper.get('[data-testid="task-action-reject"]').trigger('click')
    expect(wrapper.emitted('reject')).toHaveLength(1)
    expect(wrapper.emitted('confirm')).toBeUndefined()
  })

  it('never submits before an explicit click', () => {
    const wrapper = card()
    expect(wrapper.emitted()).toEqual({})
  })

  it('disables every action while busy', async () => {
    const wrapper = card({}, true)
    for (const id of ['task-action-confirm', 'task-action-reject']) {
      const button = wrapper.get(`[data-testid="${id}"]`)
      expect(button.attributes('disabled')).toBeDefined()
      await button.trigger('click')
    }
    expect(wrapper.emitted()).toEqual({})
  })

  it('hides confirm and reject when the action is no longer waiting', () => {
    for (const status of ['WAITING_AUTHORIZATION', 'READY', 'SUCCEEDED', 'FAILED', 'REJECTED'] as TaskActionStatus[]) {
      const wrapper = card({ status })
      expect(wrapper.find('[data-testid="task-action-confirm"]').exists()).toBe(false)
      expect(wrapper.find('[data-testid="task-action-reject"]').exists()).toBe(false)
    }
  })

  it('explains that authorization is still required', () => {
    const wrapper = card({ status: 'WAITING_AUTHORIZATION' })
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('等待授权')
    expect(wrapper.get('[data-testid="task-action-authorization-note"]').text()).toContain('授权')
  })

  it('allows a read-only status query while running or unknown', async () => {
    for (const status of ['RUNNING', 'UNKNOWN'] as TaskActionStatus[]) {
      const wrapper = card({ status })
      expect(wrapper.find('[data-testid="task-action-confirm"]').exists()).toBe(false)
      await wrapper.get('[data-testid="task-action-refresh"]').trigger('click')
      expect(wrapper.emitted('refresh')).toHaveLength(1)
    }
  })

  it('asks for a fresh preview once the action expired', async () => {
    const wrapper = card({ status: 'EXPIRED' })
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('已过期')
    expect(wrapper.get('[data-testid="task-action-expired-note"]').text()).toContain('重新生成预览')
    expect(wrapper.find('[data-testid="task-action-confirm"]').exists()).toBe(false)
    await wrapper.get('[data-testid="task-action-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('falls back to a read-only unknown state for an unrecognized typed status', async () => {
    const wrapper = card({ status: 'PAUSED_FOR_REVIEW' as TaskActionStatus })
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('状态未知')
    expect(wrapper.find('[data-testid="task-action-confirm"]').exists()).toBe(false)
    await wrapper.get('[data-testid="task-action-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('tolerates missing arguments and expiry', () => {
    const wrapper = card({ arguments: undefined, expiresAt: undefined })
    expect(wrapper.text()).toContain(action.summary)
    expect(wrapper.find('[data-testid="task-action-expiry"]').exists()).toBe(false)
  })

  it('displays authoritative committed result on SUCCEEDED', () => {
    const wrapper = card({
      status: 'SUCCEEDED',
      result: { id: 'task-42', status: 'COMPLETED', version: 4 },
    })
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('已完成')
    const note = wrapper.get('[data-testid="task-action-result-note"]').text()
    expect(note).toContain('COMPLETED')
    expect(note).toContain('v4')
  })

  it('displays authoritative failure reason and re-preview guidance on FAILED', () => {
    const wrapper = card({
      status: 'FAILED',
      error: '学习任务版本已过期，请刷新后重试',
    })
    expect(wrapper.get('[data-testid="task-action-status"]').text()).toBe('执行失败')
    const note = wrapper.get('[data-testid="task-action-error-note"]').text()
    expect(note).toContain('学习任务版本已过期')
    expect(note).toContain('重新生成预览')
    expect(wrapper.find('[data-testid="task-action-confirm"]').exists()).toBe(false)
  })
})
