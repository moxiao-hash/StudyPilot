<template>
  <section class="admin-page">
    <header class="toolbar">
      <h1 class="page-title">用户管理</h1>
      <button type="button" class="btn btn-primary" :disabled="busy" @click="openCreate">
        + 新建账号 / 添加管理员
      </button>
    </header>
    <form class="card toolbar" role="search" @submit.prevent="loadUsers">
      <input v-model.trim="filters.q" class="input" type="search" aria-label="搜索账号" placeholder="搜索账号或显示名称" />
      <select v-model="filters.role" class="input" aria-label="筛选角色" @change="loadUsers">
        <option value="">全部角色</option>
        <option value="USER">学员</option>
        <option value="ADMIN">管理员</option>
      </select>
      <select v-model="filters.status" class="input" aria-label="筛选状态" @change="loadUsers">
        <option value="">全部状态</option>
        <option value="ACTIVE">启用</option>
        <option value="DISABLED">禁用</option>
      </select>
      <button class="btn btn-secondary">搜索</button>
    </form>
    <p v-if="error" class="alert alert-danger" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p class="muted" aria-live="polite">{{ loading ? '正在读取账号…' : `共 ${total} 个账号` }}</p>
    <div v-if="users.length" class="card table-scroll">
      <table>
        <thead>
          <tr><th>账号</th><th>角色</th><th>状态</th><th>自配 AI</th><th>学习路线 / 任务数</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="user in users" :key="user.id">
            <td><strong>{{ user.displayName }}</strong><br /><span class="muted">{{ user.email }}</span></td>
            <td>
              <select :key="`${user.role}-${selectionVersion}`" class="input" :value="user.role" :disabled="busy || isSelf(user)"
                :aria-label="`${user.email} 的角色`" @change="changeRole(user, $event)">
                <option value="USER">学员</option><option value="ADMIN">管理员</option>
              </select>
            </td>
            <td>
              <button type="button" class="btn btn-ghost btn-sm" :disabled="busy || isSelf(user)"
                @click="changeStatus(user)">{{ user.status === 'ACTIVE' ? '已启用 · 禁用' : '已禁用 · 启用' }}</button>
            </td>
            <td>{{ user.hasCustomAiProvider ? '已配置' : '未配置' }}</td>
            <td>{{ user.activeRoadmapTitle || '—' }} / {{ user.taskCount }}</td>
            <td>
              <button type="button" class="btn btn-ghost btn-sm" :disabled="busy" @click="openReset(user)">重置密码</button>
              <button type="button" class="btn btn-ghost btn-sm danger" :disabled="busy || isSelf(user)" @click="remove(user)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <dialog ref="dialog" aria-labelledby="user-dialog-title" @cancel="onDialogCancel" @close="clearDialog">
      <form class="dialog-form" @submit.prevent="submitDialog">
        <h2 id="user-dialog-title">{{ resetTarget ? '重置密码' : '新建账号 / 添加管理员' }}</h2>
        <p v-if="resetTarget">账号 {{ resetTarget.email }} 的现有会话将失效。</p>
        <template v-else>
          <label>邮箱 / 账号<input v-model.trim="form.email" class="input" required maxlength="255" pattern="\S+" /></label>
          <label>显示名称<input v-model.trim="form.displayName" class="input" required maxlength="80" /></label>
          <label>角色<select v-model="form.role" class="input"><option value="USER">学员</option><option value="ADMIN">管理员</option></select></label>
          <label>状态<select v-model="form.status" class="input"><option value="ACTIVE">启用</option><option value="DISABLED">禁用</option></select></label>
        </template>
        <label>{{ resetTarget ? '新密码' : '初始密码' }}<input v-model="form.password" class="input" type="password" required minlength="6" autocomplete="new-password" /></label>
        <p v-if="dialogError" class="alert alert-danger" role="alert">{{ dialogError }}</p>
        <div class="toolbar">
          <button type="button" class="btn btn-ghost" :disabled="busy" @click="dialog?.close()">取消</button>
          <button class="btn btn-primary" :disabled="busy">{{ resetTarget ? '确认重置' : '创建账号' }}</button>
        </div>
      </form>
    </dialog>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { describeError } from '@/services/http'
import { adminUsers, type AdminUser, type UserRole, type UserStatus } from './usersApi'

const auth = useAuthStore()
const filters = reactive<{ q: string; role: UserRole | ''; status: UserStatus | '' }>({ q: '', role: '', status: '' })
const users = ref<AdminUser[]>([])
const total = ref(0)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const dialogError = ref('')
const selectionVersion = ref(0)
const dialog = ref<HTMLDialogElement>()
const resetTarget = ref<AdminUser>()
const emptyForm = () => ({ email: '', displayName: '', role: 'USER' as UserRole, status: 'ACTIVE' as UserStatus, password: '' })
const form = reactive(emptyForm())
let listRequest = 0

const isSelf = (user: AdminUser) => user.id === auth.user?.id

async function loadUsers() {
  const request = ++listRequest
  loading.value = true
  error.value = ''
  try {
    const result = await adminUsers.list({ q: filters.q || undefined, role: filters.role || undefined, status: filters.status || undefined })
    if (request !== listRequest) return
    users.value = result.items
    total.value = result.total
  } catch (cause) {
    if (request === listRequest) error.value = describeError(cause)
  } finally {
    if (request === listRequest) loading.value = false
  }
}

function clearDialog() {
  form.password = ''
  dialogError.value = ''
  resetTarget.value = undefined
}

function openCreate() {
  clearDialog()
  Object.assign(form, emptyForm())
  dialog.value?.showModal()
}

function openReset(user: AdminUser) {
  clearDialog()
  resetTarget.value = user
  dialog.value?.showModal()
}

function onDialogCancel(event: Event) {
  if (busy.value) event.preventDefault()
}

async function mutate(operation: () => Promise<unknown>, message: string, inDialog = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  dialogError.value = ''
  try {
    await operation()
    if (inDialog) {
      clearDialog()
      dialog.value?.close()
    }
    notice.value = message
    await loadUsers()
  } catch (cause) {
    if (inDialog) dialogError.value = describeError(cause)
    else error.value = describeError(cause)
  } finally {
    selectionVersion.value++
    busy.value = false
  }
}

function changeRole(user: AdminUser, event: Event) {
  const role = (event.target as HTMLSelectElement).value as UserRole
  if (!isSelf(user) && role !== user.role) void mutate(() => adminUsers.update(user.id, { role }), '已更新角色。')
}

function changeStatus(user: AdminUser) {
  if (isSelf(user)) return
  const status = user.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  if (status === 'DISABLED' && !window.confirm(`确认禁用 ${user.email} 并结束其所有会话？`)) return
  void mutate(() => adminUsers.update(user.id, { status }), '已更新账号状态。')
}

function remove(user: AdminUser) {
  if (isSelf(user) || !window.confirm(`确认永久删除账号 ${user.email} 及其关联数据？`)) return
  void mutate(() => adminUsers.remove(user.id), '已删除账号。')
}

function submitDialog() {
  const user = resetTarget.value
  if (user) void mutate(() => adminUsers.resetPassword(user.id, form.password), '已重置密码。', true)
  else void mutate(() => adminUsers.create({ ...form }), '已创建账号。', true)
}

onMounted(loadUsers)
</script>

<style scoped>
.admin-page { display: grid; gap: 14px; }
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
header h1 { margin-right: auto; }
.toolbar .input { width: auto; }
.table-scroll { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; text-align: left; }
th, td { padding: 10px 12px; border-bottom: 1px solid var(--color-border); }
th { white-space: nowrap; }
.danger { color: var(--color-danger); }
dialog { width: min(460px, calc(100% - 24px)); border: 1px solid var(--color-border); border-radius: var(--radius); padding: 24px; }
dialog::backdrop { background: rgba(15, 23, 42, .55); }
.dialog-form { display: grid; gap: 12px; }
</style>
