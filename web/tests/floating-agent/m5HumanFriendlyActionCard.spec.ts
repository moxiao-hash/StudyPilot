import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import AgentTaskActionCard from '@/modules/floating-agent/AgentTaskActionCard.vue'
import type { TaskActionView } from '@/modules/floating-agent/AgentTaskActionCard.vue'

describe('M5 human-friendly ("说人话") approval card', () => {
  it('renders plain Chinese update summary and before/after changes without exposing UUIDs, versions, or English enums', () => {
    const updateAction: TaskActionView = {
      actionId: '7f9c2e10-81c4-4c9a-9f12-0a8b3d1e5c21',
      toolName: 'learning.task.update',
      actionKind: 'UPDATE',
      cardTitle: '修改学习任务',
      targetTitle: '复习 Spring Boot 事务与幂等性',
      summary: '把任务《复习 Spring Boot 事务与幂等性》延期到 2026-11-25',
      status: 'WAITING_CONFIRMATION',
      displayChanges: [
        { label: '任务状态', before: '待完成', after: '已延期' },
        { label: '计划日期', before: '2026-11-24', after: '2026-11-25' },
      ],
      confirmText: '确认修改',
      rejectText: '取消',
      arguments: {
        taskId: '00000000-1111-2222-3333-444444444444',
        expectedVersion: 7,
        status: 'DEFERRED',
      },
      expiresAt: '2026-11-25T10:00:00Z',
    }

    const wrapper = mount(AgentTaskActionCard, { props: { action: updateAction } })
    const text = wrapper.text()

    expect(wrapper.get('[data-testid="task-action-card-title"]').text()).toBe('修改学习任务')
    expect(wrapper.get('[data-testid="task-action-summary"]').text()).toBe(
      '把任务《复习 Spring Boot 事务与幂等性》延期到 2026-11-25',
    )
    expect(text).toContain('任务状态')
    expect(text).toContain('待完成')
    expect(text).toContain('已延期')
    expect(text).toContain('计划日期')
    expect(wrapper.get('[data-testid="task-action-confirm"]').text()).toBe('确认修改')
    expect(wrapper.get('[data-testid="task-action-reject"]').text()).toBe('取消')

    // 严禁暴露底层代码字段（UUID、乐观锁版本号、英文枚举）
    expect(text).not.toContain('00000000-1111-2222-3333-444444444444')
    expect(text).not.toContain('预期版本')
    expect(text).not.toContain('DEFERRED')
  })

  it('renders plain Chinese delete card with danger styling and human-friendly completion notice', () => {
    const deleteAction: TaskActionView = {
      actionId: '8f9c2e10-81c4-4c9a-9f12-0a8b3d1e5c22',
      toolName: 'materials.delete',
      actionKind: 'DELETE',
      cardTitle: '删除学习资料',
      targetTitle: 'Spring 事务传播机制笔记',
      summary: '删除学习资料《Spring 事务传播机制笔记》',
      status: 'WAITING_CONFIRMATION',
      displayChanges: [
        { label: '资料标题', before: 'Spring 事务传播机制笔记', after: '将被永久移除' },
      ],
      confirmText: '确认删除',
      rejectText: '取消',
    }

    const waitingWrapper = mount(AgentTaskActionCard, { props: { action: deleteAction } })
    expect(waitingWrapper.classes()).toContain('is-delete-card')
    expect(waitingWrapper.get('[data-testid="task-action-confirm"]').text()).toBe('确认删除')
    expect(waitingWrapper.get('[data-testid="task-action-reject"]').text()).toBe('取消')

    const succeededWrapper = mount(AgentTaskActionCard, {
      props: {
        action: {
          ...deleteAction,
          status: 'SUCCEEDED',
          result: { id: 'mat-1', title: 'Spring 事务传播机制笔记', deleted: true },
        },
      },
    })
    expect(succeededWrapper.get('[data-testid="task-action-result-note"]').text()).toBe(
      '已删除《Spring 事务传播机制笔记》。',
    )
  })
})
