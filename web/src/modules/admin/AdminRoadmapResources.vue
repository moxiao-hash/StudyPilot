<template>
  <section class="resources">
    <form v-if="!association" class="actions" role="search" @submit.prevent="load">
      <input v-model.trim="query" type="search" class="input" aria-label="搜索平台资源" placeholder="搜索平台资源" />
      <select v-model="type" class="input" aria-label="资源类型" @change="load">
        <option value="">全部类型</option>
        <option v-for="(label, value) in types" :key="value" :value="value">{{ label }}</option>
      </select>
      <button class="btn btn-secondary">搜索</button>
    </form>
    <div class="actions">
      <button type="button" class="btn btn-primary" :disabled="busy" @click="open('FILE')">上传文件</button>
      <button type="button" class="btn btn-secondary" :disabled="busy" @click="open('LINK')">添加链接 / 视频 / 笔记</button>
    </div>
    <p v-if="error" class="alert alert-danger" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" class="muted" aria-live="polite">正在读取资源…</p>
    <p v-else-if="!items.length && !error" class="muted">暂无资源。</p>
    <ul v-if="items.length" class="resource-list">
      <li v-for="item in items" :key="item.id">
        <div>
          <strong>{{ item.title }}</strong>
          <div class="muted">{{ types[item.resourceType] }} · {{ item.enabled ? '已启用' : '已停用' }}<template v-if="item.originalFilename"> · {{ item.originalFilename }}</template></div>
          <p v-if="item.description" class="description">{{ item.description }}</p>
          <RoadmapResourceAccess :resource="item" :allow-download="item.enabled" />
          <span v-if="!item.enabled && item.originalFilename" class="muted">启用文件后可下载或预览。</span>
        </div>
        <div class="actions">
          <button type="button" class="btn btn-secondary btn-sm" :disabled="busy" @click="open(item.resourceType, item)">编辑</button>
          <button type="button" class="btn btn-ghost btn-sm danger" :disabled="busy" @click="remove(item)">删除</button>
        </div>
      </li>
    </ul>
    <dialog ref="dialog" aria-labelledby="resource-dialog-title" @cancel="onCancel" @close="clearDialog">
      <form class="resources" @submit.prevent="save">
        <h2 id="resource-dialog-title">{{ editing ? '编辑资源' : form.resourceType === 'FILE' ? '上传文件' : '添加资源' }}</h2>
        <label>标题<input v-model.trim="form.title" class="input" required maxlength="200" /></label>
        <label v-if="!editing && form.resourceType !== 'FILE'">类型
          <select v-model="form.resourceType" class="input">
            <option v-for="value in linkTypes" :key="value" :value="value">{{ types[value] }}</option>
          </select>
        </label>
        <label v-if="!editing && form.resourceType === 'FILE'">文件（最大 50 MB）
          <input :key="fileInputVersion" type="file" class="input" required @change="selectFile" />
        </label>
        <label v-if="form.resourceType !== 'FILE' && !editing?.originalFilename">链接
          <input v-model.trim="form.url" class="input" type="url" maxlength="2048" :required="form.resourceType !== 'NOTE'" placeholder="https://" />
        </label>
        <label>{{ form.resourceType === 'NOTE' ? '笔记内容' : '描述' }}<textarea v-model.trim="form.description" class="input" rows="4" maxlength="2000" :required="form.resourceType === 'NOTE'" /></label>
        <label>排序<input v-model.number="form.sortOrder" class="input" type="number" min="0" step="1" required /></label>
        <label><input v-model="form.enabled" type="checkbox" /> 启用给学员</label>
        <p v-if="dialogError" class="alert alert-danger" role="alert">{{ dialogError }}</p>
        <div class="actions">
          <button type="button" class="btn btn-ghost" :disabled="busy" @click="dialog?.close()">取消</button>
          <button class="btn btn-primary" :disabled="busy">{{ busy ? '正在提交…' : '保存' }}</button>
        </div>
      </form>
    </dialog>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import RoadmapResourceAccess from '@/components/RoadmapResourceAccess.vue'
import { describeError } from '@/services/http'
import type { RoadmapResourceType } from '@/types/roadmap'
import { adminResources, type AdminResource, type ResourceAssociation, type ResourceInput } from './roadmapsApi'

const { association } = defineProps<{ association?: ResourceAssociation }>()
const types: Record<RoadmapResourceType, string> = { FILE: '文件', LINK: '链接', VIDEO: '视频', DOCUMENT: '文档', NOTE: '笔记' }
const linkTypes = ['LINK', 'VIDEO', 'DOCUMENT', 'NOTE'] as const
const items = ref<AdminResource[]>([])
const query = ref('')
const type = ref<RoadmapResourceType | ''>('')
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const dialogError = ref('')
const dialog = ref<HTMLDialogElement>()
const editing = ref<AdminResource>()
const file = ref<File>()
const fileInputVersion = ref(0)
const form = reactive({ title: '', resourceType: 'LINK' as RoadmapResourceType, url: '', description: '', sortOrder: 0, enabled: true })
let requestId = 0

async function load() {
  const request = ++requestId
  loading.value = true
  error.value = ''
  try {
    const result = await adminResources.list({ ...association, type: type.value || undefined, q: query.value || undefined })
    if (request === requestId) items.value = result
  } catch (cause) {
    if (request === requestId) error.value = describeError(cause)
  } finally {
    if (request === requestId) loading.value = false
  }
}

function clearDialog() {
  file.value = undefined
  dialogError.value = ''
}

function open(resourceType: RoadmapResourceType, item?: AdminResource) {
  clearDialog()
  editing.value = item
  fileInputVersion.value++
  Object.assign(form, {
    resourceType, title: item?.title ?? '', url: item?.url ?? '', description: item?.description ?? '',
    sortOrder: item?.sortOrder ?? 0, enabled: item?.enabled ?? true,
  })
  dialog.value?.showModal()
}

function selectFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  if (!form.title && file.value) form.title = file.value.name.slice(0, 200)
}

function onCancel(event: Event) {
  if (busy.value) event.preventDefault()
}

async function save() {
  if (busy.value) return
  const attachment = file.value
  const isUpload = !editing.value && form.resourceType === 'FILE'
  dialogError.value = ''
  if (isUpload && (!attachment || attachment.size > 50 * 1024 * 1024)) {
    dialogError.value = '请选择一个不超过 50 MB 的文件。'
    return
  }
  if (form.url && !/^https?:\/\//i.test(form.url)) {
    dialogError.value = '请输入以 http:// 或 https:// 开头的链接。'
    return
  }
  busy.value = true
  notice.value = ''
  try {
    const input: ResourceInput = { ...form }
    if (!editing.value) Object.assign(input, association)
    if (isUpload && attachment) {
      const data = new FormData()
      data.set('file', attachment)
      for (const [key, value] of Object.entries(input)) {
        if (value != null && value !== '') data.set(key, String(value))
      }
      await adminResources.upload(data)
    } else {
      if (!editing.value && !input.url) delete input.url
      await adminResources.save(input, editing.value?.id)
    }
    dialog.value?.close()
    notice.value = '已保存资源。'
    await load()
  } catch (cause) {
    dialogError.value = describeError(cause)
  } finally {
    busy.value = false
  }
}

async function remove(item: AdminResource) {
  if (busy.value || !window.confirm(`确认永久删除资源「${item.title}」？`)) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await adminResources.remove(item.id)
    notice.value = '已删除资源。'
    await load()
  } catch (cause) {
    error.value = describeError(cause)
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.resources { display: grid; gap: 12px; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.actions .input { width: auto; }
.resource-list { margin: 0; padding: 0; list-style: none; }
.resource-list li { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 12px 0; border-top: 1px solid var(--color-border); overflow-wrap: anywhere; }
.description { margin: 4px 0 8px; white-space: pre-wrap; }
.danger { color: var(--color-danger); }
dialog { width: min(520px, calc(100% - 24px)); border: 1px solid var(--color-border); border-radius: var(--radius); padding: 24px; }
dialog::backdrop { background: rgba(15, 23, 42, .55); }
</style>
