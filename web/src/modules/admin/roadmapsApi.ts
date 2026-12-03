import { http } from '@/services/http'
import type { RoadmapNode, RoadmapResource, RoadmapResourceType, RoadmapVideoResource } from '@/types/roadmap'

export interface RoadmapTemplateInput {
  roadmapCode: string
  templateVersion: number
  title: string
  description: string
  publicationStatus: 'DRAFT' | 'PUBLISHED' | 'RETIRED'
}

export interface AdminRoadmap extends RoadmapTemplateInput {
  id: string
  managedByAdmin: boolean
  enrollmentCount: number
}

export interface RoadmapBranchInput {
  code: string
  order: number
  title: string
  description: string
  graduationProjectTitle?: string
}

export interface RoadmapNodeInput {
  nodeCode: string
  nodeOrder: number
  title: string
  difficulty: RoadmapNode['difficulty']
  estimatedMinutes: number
  practiceMinutes: number
  required: boolean
  objectives: string[]
  highFrequency: string[]
  commonMistakes: string[]
  searchKeywords: string[]
  videoResources: RoadmapVideoResource[]
  prerequisiteNodeIds: string[]
  artifactRequirement?: unknown
  quizBlueprint?: unknown
}

export interface AdminNode extends RoadmapNodeInput { id: string }
export interface AdminModule extends Omit<RoadmapBranchInput, 'code' | 'order'> {
  id: string
  moduleCode: string
  moduleOrder: number
  nodes: AdminNode[]
}
export interface AdminStage extends Omit<RoadmapBranchInput, 'code' | 'order'> {
  id: string
  stageCode: string
  stageOrder: number
  modules: AdminModule[]
  nodes?: AdminNode[]
}
export interface RoadmapTree { template: AdminRoadmap; stages: AdminStage[] }

type RoadmapCollection = 'roadmaps' | 'stages' | 'modules' | 'nodes'
const path = (collection: RoadmapCollection, id?: string) => `/api/admin/${collection}${id ? `/${encodeURIComponent(id)}` : ''}`

export const adminRoadmaps = {
  async list() {
    return (await http.get<{ items: AdminRoadmap[] }>(path('roadmaps'))).data.items
  },
  async tree(id: string) {
    return (await http.get<RoadmapTree>(`${path('roadmaps', id)}/tree`)).data
  },
  saveTemplate(input: RoadmapTemplateInput, id?: string) {
    return id ? http.patch(path('roadmaps', id), input) : http.post<{ id: string }>(path('roadmaps'), input)
  },
  saveBranch(input: RoadmapBranchInput, kind: 'stages' | 'modules', parentId: string, id?: string) {
    const parent = kind === 'stages' ? 'roadmaps' : 'stages'
    const { code, order, ...fields } = input
    const body = kind === 'stages' ? { ...fields, stageCode: code, stageOrder: order }
      : { ...fields, moduleCode: code, moduleOrder: order }
    return id ? http.patch(path(kind, id), body) : http.post(`${path(parent, parentId)}/${kind}`, body)
  },
  saveNode(input: RoadmapNodeInput, moduleId?: string, id?: string) {
    if (id) return http.patch(path('nodes', id), input)
    if (!moduleId) throw new Error('请选择新增节点所属的模块。')
    return http.post<{ id: string }>(`${path('modules', moduleId)}/nodes`, input)
  },
  remove(collection: RoadmapCollection, id: string) {
    return http.delete(path(collection, id))
  },
}

export interface ResourceAssociation {
  templateId?: string | null
  stageId?: string | null
  moduleId?: string | null
  nodeId?: string | null
}

export interface AdminResource extends RoadmapResource, ResourceAssociation {
  sortOrder: number
  enabled: boolean
}

export type ResourceInput = ResourceAssociation & {
  title: string
  resourceType: RoadmapResourceType
  description: string
  url?: string
  sortOrder: number
  enabled: boolean
}

const resources = '/api/admin/resources'
export const adminResources = {
  async list(params: ResourceAssociation & { type?: RoadmapResourceType; q?: string }) {
    return (await http.get<{ items: AdminResource[] }>(resources, { params })).data.items
  },
  save(input: ResourceInput, id?: string) {
    return id ? http.patch(`${resources}/${encodeURIComponent(id)}`, input) : http.post(resources, input)
  },
  upload(data: FormData) {
    return http.post(`${resources}/upload`, data, { timeout: 120_000 })
  },
  remove(id: string) {
    return http.delete(`${resources}/${encodeURIComponent(id)}`)
  },
}
