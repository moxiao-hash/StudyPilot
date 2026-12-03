<template>
  <section class="workspace">
    <header class="actions">
      <h1 class="page-title">学习路线与资源</h1>
      <button type="button" class="btn btn-secondary" :aria-pressed="library" :disabled="busy" @click="library = !library">
        {{ library ? '返回路线目录' : '全部平台资源库' }}
      </button>
    </header>
    <p v-if="error" class="alert alert-danger" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <div v-if="library" class="card workspace">
      <h2>全部平台资源库</h2>
      <AdminRoadmapResources />
    </div>
    <div v-else class="workspace-columns">
      <aside class="card workspace roadmap-directory" aria-label="路线目录">
        <label>学习路线
          <select v-model="templateId" class="input" :disabled="busy" @change="chooseRoadmap">
            <option value="" disabled>请选择路线</option>
            <option v-for="roadmap in roadmaps" :key="roadmap.id" :value="roadmap.id">{{ roadmap.title }} · v{{ roadmap.templateVersion }}</option>
          </select>
        </label>
        <button type="button" class="btn btn-primary" :disabled="busy" @click="openTemplate()">+ 新建路线</button>
        <p v-if="loading" class="muted" aria-live="polite">正在读取路线…</p>
        <template v-if="tree">
          <button type="button" class="tree-item" :class="{ selected: selection?.kind === 'roadmaps' }"
            :disabled="busy" @click="select({ kind: 'roadmaps', id: tree.template.id })">路线概览</button>
          <ul class="directory">
            <li v-for="stage in tree.stages" :key="stage.id">
              <button type="button" class="tree-item stage" :class="{ selected: selection?.id === stage.id }" :disabled="busy"
                @click="select({ kind: 'stages', id: stage.id })">{{ stage.stageCode }} · {{ stage.title }}</button>
              <ul>
                <li v-for="module in stage.modules" :key="module.id">
                  <button type="button" class="tree-item module" :class="{ selected: selection?.id === module.id }" :disabled="busy"
                    @click="select({ kind: 'modules', id: module.id, stageId: stage.id })">{{ module.moduleCode }} · {{ module.title }}</button>
                  <ul>
                    <li v-for="node in module.nodes" :key="node.id">
                      <button type="button" class="tree-item node" :class="{ selected: selection?.id === node.id }" :disabled="busy"
                        @click="select({ kind: 'nodes', id: node.id, stageId: stage.id, moduleId: module.id })">{{ node.nodeCode }} · {{ node.title }}</button>
                    </li>
                  </ul>
                </li>
                <li v-for="node in stage.nodes" :key="node.id">
                  <button type="button" class="tree-item node" :class="{ selected: selection?.id === node.id }" :disabled="busy"
                    @click="select({ kind: 'nodes', id: node.id, stageId: stage.id })">{{ node.nodeCode }} · {{ node.title }}</button>
                </li>
              </ul>
            </li>
          </ul>
        </template>
      </aside>
      <div v-if="tree && selection" class="card workspace editor">
        <div class="actions">
          <h2>{{ creatingNode ? '新建节点' : selectedItem?.title }}</h2>
          <template v-if="!creatingNode">
            <button v-if="selection.kind !== 'nodes'" type="button" class="btn btn-secondary btn-sm" :disabled="busy" @click="editSelection">编辑{{ currentLabel }}</button>
            <button v-if="selection.kind !== 'nodes'" type="button" class="btn btn-secondary btn-sm" :disabled="busy" @click="createChild">+ {{ childLabel }}</button>
            <button type="button" class="btn btn-ghost btn-sm danger" :disabled="busy" @click="deleteSelection">删除{{ currentLabel }}</button>
          </template>
        </div>
        <div class="actions" role="group" aria-label="编辑分区">
          <button type="button" class="btn btn-sm" :class="activeTab === 'content' ? 'btn-primary' : 'btn-ghost'"
            :aria-pressed="activeTab === 'content'" :disabled="busy" @click="activeTab = 'content'">学习内容编辑</button>
          <button type="button" class="btn btn-sm" :class="activeTab === 'resources' ? 'btn-primary' : 'btn-ghost'"
            :aria-pressed="activeTab === 'resources'" :disabled="busy || creatingNode" @click="activeTab = 'resources'">关联资源与文件</button>
        </div>
        <div v-show="activeTab === 'content'">
          <AdminRoadmapNodeEditor v-if="creatingNode || selectedNode" :key="`${selection.id}:${creatingNode}:${treeRevision}`"
            :creating="creatingNode" :node="selectedNode" :busy="busy" :next-order="nextNodeOrder" :candidates="otherNodes"
            @save="saveNode" @cancel="creatingNode = false" />
          <p v-else-if="selectedItem && 'description' in selectedItem" class="description">{{ selectedItem.description || '暂无描述。' }}</p>
        </div>
        <AdminRoadmapResources v-if="activeTab === 'resources'" :key="selection.id" :association="association" />
      </div>
      <div v-else-if="!loading" class="card muted">请选择或新建一条学习路线。</div>
    </div>
    <dialog ref="dialog" aria-labelledby="roadmap-dialog-title" @cancel="onDialogCancel">
      <form class="workspace" @submit.prevent="saveDirectoryItem">
        <h2 id="roadmap-dialog-title">{{ directoryEdit?.id ? '编辑' : '新建' }}{{ directoryEdit && labels[directoryEdit.kind] }}</h2>
        <label>标题<input v-model.trim="form.title" class="input" required /></label>
        <label>编号<input v-model.trim="form.code" class="input" required /></label>
        <label>描述<textarea v-model.trim="form.description" class="input" rows="3" /></label>
        <template v-if="directoryEdit?.kind === 'roadmaps'">
          <label>版本<input v-model.number="form.templateVersion" class="input" type="number" min="1" step="1" required /></label>
          <label>发布状态<select v-model="form.publicationStatus" class="input">
            <option value="DRAFT">草稿</option><option value="PUBLISHED">已发布</option><option value="RETIRED">已归档</option>
          </select></label>
        </template>
        <template v-else>
          <label>顺序<input v-model.number="form.order" class="input" type="number" min="1" step="1" required /></label>
          <label v-if="directoryEdit?.kind === 'stages'">毕业项目标题<input v-model.trim="form.graduationProjectTitle" class="input" /></label>
        </template>
        <p v-if="dialogError" class="alert alert-danger" role="alert">{{ dialogError }}</p>
        <div class="actions">
          <button type="button" class="btn btn-ghost" :disabled="busy" @click="dialog?.close()">取消</button>
          <button class="btn btn-primary" :disabled="busy">保存</button>
        </div>
      </form>
    </dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { describeError } from '@/services/http'
import AdminRoadmapResources from './AdminRoadmapResources.vue'
import AdminRoadmapNodeEditor from './AdminRoadmapNodeEditor.vue'
import {
  adminRoadmaps, type AdminRoadmap, type RoadmapBranchInput, type RoadmapNodeInput,
  type RoadmapTemplateInput, type RoadmapTree, type ResourceAssociation,
} from './roadmapsApi'

type Selection =
  | { kind: 'roadmaps' | 'stages'; id: string }
  | { kind: 'modules'; id: string; stageId: string }
  | { kind: 'nodes'; id: string; stageId: string; moduleId?: string }
type DirectoryEdit = { kind: 'roadmaps' | 'stages' | 'modules'; id?: string; parentId: string }
const labels = { roadmaps: '路线', stages: '阶段', modules: '模块', nodes: '节点' }
const roadmaps = ref<AdminRoadmap[]>([])
const templateId = ref('')
const tree = ref<RoadmapTree>()
const treeRevision = ref(0)
const selection = ref<Selection>()
const library = ref(false)
const loading = ref(false)
const busy = ref(false)
const creatingNode = ref(false)
const activeTab = ref<'content' | 'resources'>('content')
const notice = ref('')
const error = ref('')
const dialogError = ref('')
const dialog = ref<HTMLDialogElement>()
const directoryEdit = ref<DirectoryEdit>()
const form = reactive({
  title: '', code: '', description: '', order: 1, graduationProjectTitle: '', templateVersion: 1,
  publicationStatus: 'DRAFT' as RoadmapTemplateInput['publicationStatus'],
})
let treeRequest = 0

const selectedStage = computed(() => {
  const item = selection.value
  if (!item || item.kind === 'roadmaps') return undefined
  const id = 'stageId' in item ? item.stageId : item.id
  return tree.value?.stages.find(stage => stage.id === id)
})
const selectedModule = computed(() => {
  const item = selection.value
  if (item?.kind !== 'nodes' && item?.kind !== 'modules') return undefined
  const id = item.kind === 'nodes' ? item.moduleId : item.id
  return selectedStage.value?.modules.find(module => module.id === id)
})
const selectedNode = computed(() => {
  if (selection.value?.kind !== 'nodes') return undefined
  return (selectedModule.value?.nodes ?? selectedStage.value?.nodes)?.find(node => node.id === selection.value?.id)
})
const selectedItem = computed(() => {
  switch (selection.value?.kind) {
    case 'roadmaps': return tree.value?.template
    case 'stages': return selectedStage.value
    case 'modules': return selectedModule.value
    case 'nodes': return selectedNode.value
  }
})
const currentLabel = computed(() => selection.value && labels[selection.value.kind])
const childLabel = computed(() => selection.value?.kind === 'roadmaps' ? '阶段' : selection.value?.kind === 'stages' ? '模块' : '节点')
const nextOrder = (orders: number[] = []) => Math.max(0, ...orders) + 1
const stageNodes = (stage: RoadmapTree['stages'][number]) => [...(stage.nodes ?? []), ...stage.modules.flatMap(module => module.nodes)]
const nextNodeOrder = computed(() => nextOrder(selectedStage.value && stageNodes(selectedStage.value).map(node => node.nodeOrder)))
const otherNodes = computed(() => tree.value?.stages.flatMap(stageNodes)
  .filter(node => node.id !== selectedNode.value?.id) ?? [])
const association = computed<ResourceAssociation>(() => ({
  templateId: templateId.value, stageId: selectedStage.value?.id,
  moduleId: selectedModule.value?.id, nodeId: selectedNode.value?.id,
}))

function select(item: Selection) {
  selection.value = item
  creatingNode.value = false
  activeTab.value = 'content'
}

async function loadTree(preferred?: Selection) {
  const request = ++treeRequest
  const id = templateId.value
  if (!id) {
    tree.value = undefined
    selection.value = undefined
    return
  }
  loading.value = true
  try {
    const result = await adminRoadmaps.tree(id)
    if (request !== treeRequest) return
    tree.value = result
    treeRevision.value++
    if (preferred) select(preferred)
    if (!selectedItem.value) select({ kind: 'roadmaps', id })
  } catch (cause) {
    if (request === treeRequest) error.value = describeError(cause)
  } finally {
    if (request === treeRequest) loading.value = false
  }
}

async function chooseRoadmap() {
  error.value = ''
  notice.value = ''
  tree.value = undefined
  selection.value = undefined
  await loadTree()
}

async function loadRoadmaps(preferred?: string) {
  loading.value = true
  try {
    roadmaps.value = await adminRoadmaps.list()
    const wanted = preferred ?? templateId.value
    templateId.value = roadmaps.value.find(item => item.id === wanted)?.id ?? roadmaps.value[0]?.id ?? ''
    if (tree.value?.template.id !== templateId.value) {
      tree.value = undefined
      selection.value = undefined
    }
    await loadTree()
  } catch (cause) {
    error.value = describeError(cause)
  } finally {
    loading.value = false
  }
}

function openDirectory(edit: DirectoryEdit, values: Partial<typeof form>) {
  directoryEdit.value = edit
  dialogError.value = ''
  Object.assign(form, { title: '', code: '', description: '', order: 1, graduationProjectTitle: '', templateVersion: 1, publicationStatus: 'DRAFT' }, values)
  dialog.value?.showModal()
}

function openTemplate(item?: AdminRoadmap) {
  openDirectory({ kind: 'roadmaps', parentId: '', id: item?.id }, item ? {
    title: item.title, code: item.roadmapCode, description: item.description,
    templateVersion: item.templateVersion, publicationStatus: item.publicationStatus,
  } : {})
}

function editSelection() {
  const item = selection.value
  if (item?.kind === 'roadmaps') openTemplate(tree.value?.template)
  if (item?.kind === 'stages' && selectedStage.value) {
    const { stageCode, stageOrder, title, description, graduationProjectTitle } = selectedStage.value
    openDirectory({ kind: 'stages', id: item.id, parentId: templateId.value }, {
      code: stageCode, order: stageOrder, title, description, graduationProjectTitle,
    })
  }
  if (item?.kind === 'modules' && selectedModule.value) {
    const { moduleCode, moduleOrder, title, description } = selectedModule.value
    openDirectory({ kind: 'modules', id: item.id, parentId: item.stageId }, {
      code: moduleCode, order: moduleOrder, title, description,
    })
  }
}

function createChild() {
  const item = selection.value
  if (item?.kind === 'roadmaps') openDirectory({ kind: 'stages', parentId: item.id }, { order: nextOrder(tree.value?.stages.map(stage => stage.stageOrder)) })
  if (item?.kind === 'stages') openDirectory({ kind: 'modules', parentId: item.id }, { order: nextOrder(selectedStage.value?.modules.map(module => module.moduleOrder)) })
  if (item?.kind === 'modules') {
    creatingNode.value = true
    activeTab.value = 'content'
  }
}

async function mutate(operation: () => Promise<void>, inDialog = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  dialogError.value = ''
  try {
    await operation()
  } catch (cause) {
    if (inDialog) dialogError.value = describeError(cause)
    else error.value = describeError(cause)
  } finally {
    busy.value = false
  }
}

function onDialogCancel(event: Event) {
  if (busy.value) event.preventDefault()
}

function saveDirectoryItem() {
  const edit = directoryEdit.value
  if (!edit) return
  const { title, description, code, order, graduationProjectTitle, templateVersion, publicationStatus } = form
  void mutate(async () => {
    if (edit.kind === 'roadmaps') {
      const result = await adminRoadmaps.saveTemplate({ title, description, roadmapCode: code, templateVersion, publicationStatus }, edit.id)
      dialog.value?.close()
      notice.value = '已保存路线。'
      await loadRoadmaps(edit.id ?? result.data?.id)
    } else {
      const body: RoadmapBranchInput = { title, description, code, order }
      if (edit.kind === 'stages') body.graduationProjectTitle = graduationProjectTitle
      await adminRoadmaps.saveBranch(body, edit.kind, edit.parentId, edit.id)
      dialog.value?.close()
      notice.value = `已保存${labels[edit.kind]}。`
      await loadTree()
    }
  }, true)
}

function saveNode(input: RoadmapNodeInput) {
  const stage = selectedStage.value
  const module = selectedModule.value
  const node = selectedNode.value
  if (!stage || (!node && !module)) return
  void mutate(async () => {
    const result = await adminRoadmaps.saveNode(input, module?.id, node?.id)
    creatingNode.value = false
    notice.value = '已保存学习内容。'
    const id = node?.id ?? result.data?.id
    await loadTree(id ? { kind: 'nodes', id, stageId: stage.id, moduleId: module?.id } : undefined)
  })
}

function deleteSelection() {
  const item = selection.value
  if (!item || !selectedItem.value || !window.confirm(`确认删除${labels[item.kind]}「${selectedItem.value.title}」？`)) return
  const stage = selectedStage.value
  const module = selectedModule.value
  void mutate(async () => {
    await adminRoadmaps.remove(item.kind, item.id)
    notice.value = `已删除${labels[item.kind]}。`
    if (item.kind === 'roadmaps') await loadRoadmaps()
    else if (item.kind === 'nodes' && stage && module) await loadTree({ kind: 'modules', id: module.id, stageId: stage.id })
    else if ((item.kind === 'modules' || item.kind === 'nodes') && stage) await loadTree({ kind: 'stages', id: stage.id })
    else await loadTree({ kind: 'roadmaps', id: templateId.value })
  })
}

onMounted(() => loadRoadmaps())
</script>

<style scoped>
.workspace { display: grid; gap: 14px; align-content: start; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.actions h1, .actions h2 { margin-right: auto; }
.workspace-columns { display: grid; grid-template-columns: minmax(210px, 280px) minmax(0, 1fr); gap: 16px; align-items: start; }
.directory, .directory ul { list-style: none; margin: 0; padding: 0; }
.directory ul { padding-left: 12px; border-left: 1px solid var(--color-border); }
.tree-item { width: 100%; background: none; border: 0; border-radius: var(--radius-sm); color: var(--color-text); padding: 6px 8px; cursor: pointer; text-align: left; overflow-wrap: anywhere; }
.tree-item:hover, .tree-item.selected { background: var(--color-primary-soft); color: var(--color-primary); }
.tree-item.stage { font-weight: 700; }
.tree-item.module { font-weight: 600; }
.description { white-space: pre-wrap; }
.danger { color: var(--color-danger); }
dialog { width: min(520px, calc(100% - 24px)); max-height: calc(100% - 24px); border: 1px solid var(--color-border); border-radius: var(--radius); padding: 24px; }
dialog::backdrop { background: rgba(15, 23, 42, .55); }
@media (max-width: 900px) { .workspace-columns { grid-template-columns: minmax(0, 1fr); } }
</style>
