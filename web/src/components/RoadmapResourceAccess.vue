<template>
  <div class="resource-access">
    <a v-if="link" :href="link" target="_blank" rel="noopener noreferrer">打开链接</a>
    <template v-if="allowDownload && (resource.downloadUrl || resource.originalFilename || resource.resourceType === 'FILE')">
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="getFile(false)">下载</button>
      <button v-if="canPreview" type="button" class="btn btn-ghost btn-sm" :disabled="loading" @click="getFile(true)">预览</button>
    </template>
    <span v-if="error" class="resource-error" role="alert">{{ error }}</span>
    <dialog ref="previewDialog" aria-label="资源预览" @close="clearPreview">
      <div class="preview-header"><strong>{{ resource.title }}</strong>
        <button type="button" class="btn btn-secondary btn-sm" @click="previewDialog?.close()">关闭</button>
      </div>
      <img v-if="previewUrl && imagePreview" :src="previewUrl" :alt="resource.title" />
      <iframe v-else-if="previewUrl" :src="previewUrl" :title="resource.title" sandbox="allow-same-origin" />
      <a v-if="previewUrl" :href="previewUrl" :download="filename">下载原文件</a>
    </dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { describeError, http } from '@/services/http'
import type { RoadmapResource } from '@/types/roadmap'

const { resource, allowDownload = true } = defineProps<{ resource: RoadmapResource; allowDownload?: boolean }>()
const link = computed(() => {
  try {
    const url = new URL(resource.url ?? '')
    return ['https:', 'http:'].includes(url.protocol) ? url.href : null
  } catch {
    return null
  }
})
const filename = computed(() => resource.originalFilename || resource.title)
const mimeType = computed(() => resource.contentType?.split(';')[0]?.toLowerCase() ?? '')
const imagePreview = computed(() => ['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/avif'].includes(mimeType.value))
const canPreview = computed(() => imagePreview.value || mimeType.value === 'application/pdf')
const previewDialog = ref<HTMLDialogElement>()
const previewUrl = ref('')
const error = ref('')
const loading = ref(false)
let disposed = false

function clearPreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
}

async function getFile(preview: boolean) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const id = encodeURIComponent(resource.id)
    const response = await http.get<Blob>(`/api/resources/${id}/download`, { responseType: 'blob' })
    if (disposed) return
    if (preview && canPreview.value) {
      clearPreview()
      previewUrl.value = URL.createObjectURL(response.data.slice(0, response.data.size, mimeType.value))
      await nextTick()
      previewDialog.value?.showModal()
    } else {
      const url = URL.createObjectURL(response.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename.value
      document.body.append(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
    }
  } catch (cause) {
    error.value = describeError(cause)
  } finally {
    loading.value = false
  }
}

onBeforeUnmount(() => {
  disposed = true
  clearPreview()
})
</script>

<style scoped>
.resource-access, .preview-header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.preview-header { justify-content: space-between; margin-bottom: 8px; }
.resource-error { color: var(--color-danger); }
dialog { width: min(880px, calc(100% - 24px)); border: 1px solid var(--color-border); border-radius: var(--radius); }
dialog::backdrop { background: rgba(15, 23, 42, .55); }
img { display: block; max-width: 100%; max-height: 70vh; margin: auto; object-fit: contain; }
iframe { width: 100%; height: 70vh; border: 0; }
</style>
