import { http } from '@/services/http'
import type { User } from '@/types/api'

export type UserRole = NonNullable<User['role']>
export type UserStatus = NonNullable<User['status']>
export interface AdminUser {
  id: string
  email: string
  displayName: string
  role: UserRole
  status: UserStatus
  createdAt: string
  lastLoginAt: string | null
  hasCustomAiProvider: boolean
  activeRoadmapTitle: string | null
  taskCount: number
}

const path = '/api/admin/users'
const userPath = (id: string) => `${path}/${encodeURIComponent(id)}`

export const adminUsers = {
  async list(params: { q?: string; role?: UserRole; status?: UserStatus }) {
    return (await http.get<{ items: AdminUser[]; total: number }>(path, { params })).data
  },
  create(input: Pick<AdminUser, 'email' | 'displayName' | 'role' | 'status'> & { password: string }) {
    return http.post(path, input)
  },
  update(id: string, input: Partial<Pick<AdminUser, 'displayName' | 'role' | 'status'>>) {
    return http.patch(userPath(id), input)
  },
  resetPassword(id: string, password: string) {
    return http.post(`${userPath(id)}/reset-password`, { password })
  },
  remove(id: string) {
    return http.delete(userPath(id))
  },
}
