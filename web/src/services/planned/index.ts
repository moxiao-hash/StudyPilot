import type { AgentGateway } from '@/types/agent'
import { HttpAgentGateway } from './httpGateway'

export const gatewayMode = 'http' as const
export const agentGateway: AgentGateway = new HttpAgentGateway()
