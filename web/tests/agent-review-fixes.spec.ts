import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'
import type { AgentExecution } from '@/types/api'
import type { PlanAdjustment } from '@/types/agent'

const agentOpsApiMock = vi.hoisted(() => ({
  listExecutions: vi.fn(),
  listGrants: vi.fn(),
  listAuditLogs: vi.fn(),
  createGrant: vi.fn(),
  confirmExecution: vi.fn(),
}))

const plannedMock = vi.hoisted(() => ({
  analyzePlanAdjustment: vi.fn(),
  getPlanAdjustment: vi.fn(),
  confirmPlanAdjustment: vi.fn(),
}))

vi.mock('@/services/current/agentOps', () => ({ agentOpsApi: agentOpsApiMock }))
vi.mock('@/services/planned', () => ({
  agentGateway: plannedMock,
  gatewayMode: 'http',
}))

import ActivityView from '@/modules/agent/ActivityView.vue'
import PlanAdjustmentPanel from '@/modules/agent/PlanAdjustmentPanel.vue'

function waitingExecution(): AgentExecution {
  return {
    id: 'exec-1',
    idempotencyKey: 'task-action:conversation-1',
    executionType: 'TASK_STATUS_CHANGE',
    triggerType: 'USER_REQUEST',
    riskLevel: 'HIGH',
    requiredScope: 'TASK_MANAGEMENT',
    status: 'WAITING_CONFIRMATION',
    summary: '完成任务',
    resultSummary: null,
    errorMessage: null,
    modelName: null,
    promptTokens: null,
    completionTokens: null,
    latencyMs: null,
    estimatedCost: null,
    createdAt: '2026-07-28T08:00:00Z',
  }
}

describe('ActivityView 治理确认安全边界', () => {
  it('执行记录页只展示待确认状态，不提供无法恢复工作流的通用确认按钮', async () => {
    agentOpsApiMock.listExecutions.mockResolvedValueOnce([waitingExecution()])
    agentOpsApiMock.listGrants.mockResolvedValueOnce([])
    agentOpsApiMock.listAuditLogs.mockResolvedValueOnce([])

    const wrapper = mount(ActivityView, {
      global: {
        plugins: [createPinia()],
        stubs: { Teleport: true },
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('请返回发起该操作的 Agent 页面')
    expect(wrapper.text()).not.toContain('查看并确认执行')
    expect(agentOpsApiMock.confirmExecution).not.toHaveBeenCalled()
  })
})

describe('PlanAdjustmentPanel 复习任务契约', () => {
  it('使用 Java INSERT_REVIEW_TASK 的 title/estimatedMinutes/scheduledDate 字段展示预览', async () => {
    const adjustment: PlanAdjustment = {
      id: 'adjustment-1',
      planId: 'plan-1',
      analysisDate: '2026-07-28',
      triggerType: 'USER_REQUEST',
      signals: [],
      summary: '插入复习任务',
      operations: [{
        type: 'INSERT_REVIEW_TASK',
        taskId: 'task-1',
        expectedVersion: 1,
        scheduledDate: '2026-07-29',
        estimatedMinutes: 30,
        title: '复习依赖注入',
        taskKind: 'REVIEW',
        firstTitle: null,
        firstEstimatedMinutes: null,
        secondTitle: null,
        secondScheduledDate: null,
        secondEstimatedMinutes: null,
        knowledgePoint: '依赖注入',
        sourceAttemptId: 'attempt-1',
      }],
      riskLevel: 'LOW',
      status: 'DRAFT_READY',
      executionId: 'exec-1',
      beforePlanVersion: 1,
      afterPlanVersion: null,
      error: null,
      createdAt: '2026-07-28T08:00:00Z',
      updatedAt: '2026-07-28T08:00:00Z',
    }
    plannedMock.analyzePlanAdjustment.mockResolvedValueOnce(adjustment)

    const wrapper = mount(PlanAdjustmentPanel, {
      props: { planId: 'plan-1' },
      global: { plugins: [createPinia()] },
    })
    await wrapper.get('button.btn-primary').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('复习依赖注入')
    expect(wrapper.text()).toContain('30 分钟')
    expect(wrapper.text()).toContain('2026-07-29')
    expect(wrapper.text()).not.toContain('undefined')
  })
})
