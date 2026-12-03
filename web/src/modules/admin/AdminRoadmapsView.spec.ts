import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http } from '@/services/http'
import AdminRoadmapsView from './AdminRoadmapsView.vue'
import type { AdminNode, RoadmapTree } from './roadmapsApi'

const template = {
  id: 'roadmap-1', roadmapCode: 'java', templateVersion: 1, title: 'Java 路线', description: '',
  publicationStatus: 'PUBLISHED', managedByAdmin: false, enrollmentCount: 3,
} as const
const legacyNode: AdminNode = {
  id: 'legacy', nodeCode: 'LEGACY', nodeOrder: 5, title: '旧版节点', difficulty: 'EASY',
  estimatedMinutes: 15, practiceMinutes: 0, required: true, objectives: ['了解集合'],
  highFrequency: [], commonMistakes: [], searchKeywords: [], videoResources: [], prerequisiteNodeIds: [],
}
const tree: RoadmapTree = {
  template,
  stages: [{
    id: 'stage-1', stageCode: 'ST1', stageOrder: 1, title: '基础', description: '', nodes: [legacyNode],
    modules: [{ id: 'module-1', moduleCode: 'MOD1', moduleOrder: 1, title: '数据结构', description: '', nodes: [] }],
  }],
}

beforeEach(() => {
  vi.spyOn(http, 'get').mockImplementation(async (path) => {
    if (path === '/api/admin/roadmaps') return { data: { items: [template] } }
    if (path.endsWith('/tree')) return { data: tree }
    return { data: { items: [] } }
  })
})

afterEach(() => vi.restoreAllMocks())

describe('AdminRoadmapsView', () => {
  it('can edit a legacy node whose parent is a stage', async () => {
    const patch = vi.spyOn(http, 'patch').mockResolvedValue({ data: legacyNode })
    const wrapper = mount(AdminRoadmapsView)
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === 'LEGACY · 旧版节点')!.trigger('click')
    await wrapper.get('textarea').setValue('第一项目标\n第二项目标')
    await wrapper.findAll('form').find(form => form.text().includes('保存学习内容'))!.trigger('submit')
    await flushPromises()

    expect(patch).toHaveBeenCalledWith('/api/admin/nodes/legacy', expect.objectContaining({
      nodeCode: 'LEGACY', nodeOrder: 5, objectives: ['第一项目标', '第二项目标'],
    }))
    wrapper.unmount()
  })

  it('creates a module node with the next stage-wide order and lists platform resources without a scope', async () => {
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { id: 'new-node' } })
    const wrapper = mount(AdminRoadmapsView)
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === 'MOD1 · 数据结构')!.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '+ 节点')!.trigger('click')
    const form = wrapper.findAll('form').find(form => form.text().includes('创建节点'))!
    const [title, code] = form.findAll('input')
    await title!.setValue('新节点')
    await code!.setValue('NEW')
    await form.trigger('submit')
    await flushPromises()

    expect(post).toHaveBeenCalledWith('/api/admin/modules/module-1/nodes', expect.objectContaining({
      nodeCode: 'NEW', nodeOrder: 6, title: '新节点',
    }))
    await wrapper.findAll('button').find(button => button.text() === '全部平台资源库')!.trigger('click')
    await flushPromises()
    expect(http.get).toHaveBeenCalledWith('/api/admin/resources', { params: { q: undefined, type: undefined } })
    wrapper.unmount()
  })
})
