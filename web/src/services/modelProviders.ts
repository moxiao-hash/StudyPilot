import { http } from './http'

export type ReasoningEffort = 'off' | 'low' | 'high' | 'max'
export interface ModelConfigItem {
  id: string
  reasoningEffort: ReasoningEffort
  contextWindow: number
  maxTokens: number
}

export interface ModelProviderProfile {
  id: string
  name: string
  baseUrl: string
  activeModel: string
  models: ModelConfigItem[]
  keyConfigured: boolean
  maskedKey: string | null
  active: boolean
  updatedAt: string
}

interface ProviderList {
  activeProviderId: string | null
  providers: ModelProviderProfile[]
}

interface EffectiveSelection {
  effectiveSource: 'USER' | 'GLOBAL_DEFAULT' | 'NONE'
  globalDefault: { configured: boolean; name: string | null; model: string | null }
}

export type ProviderSettings = ProviderList & Partial<EffectiveSelection>

type ProviderInput = Pick<ModelProviderProfile, 'name' | 'baseUrl' | 'activeModel' | 'models'> & {
  id?: string
  apiKey?: string
  clearKey?: boolean
  activate?: boolean
}

function providersAt(path: string) {
  return {
    async list() {
      return (await http.get<ProviderSettings>(path)).data
    },
    async save(input: ProviderInput) {
      return (await http.post<ProviderSettings & { provider: ModelProviderProfile }>(path, input)).data
    },
    async activate(id: string) {
      return (await http.post<ProviderSettings>(`${path}/${encodeURIComponent(id)}/activate`)).data
    },
    async remove(id: string) {
      return (await http.delete<ProviderSettings>(`${path}/${encodeURIComponent(id)}`)).data
    },
    async fetchModels(input: { baseUrl: string; apiKey?: string; providerId?: string }) {
      return (await http.post<{ baseUrl: string; models: string[]; count: number }>(`${path}/fetch-models`, input)).data
    },
  }
}

const personalPath = '/api/ai-models/providers'
export const personalModelProviders = {
  ...providersAt(personalPath),
  async useDefault() {
    return (await http.post<ProviderSettings>(`${personalPath}/use-default`)).data
  },
}
export const globalModelProviders = providersAt('/api/admin/ai-models/providers')
