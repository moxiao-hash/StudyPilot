<template>
  <form class="node-form" @submit.prevent="save">
    <div class="fields">
      <label>节点标题<input v-model.trim="form.title" class="input" required /></label>
      <label>节点编号<input v-model.trim="form.nodeCode" class="input" required /></label>
      <label>顺序<input v-model.number="form.nodeOrder" class="input" type="number" min="1" step="1" required /></label>
      <label>难度<select v-model="form.difficulty" class="input">
        <option value="EASY">简单</option><option value="MEDIUM">中等</option><option value="HARD">困难</option>
      </select></label>
      <label>预估学习（分钟）<input v-model.number="form.estimatedMinutes" class="input" type="number" min="0" step="1" required /></label>
      <label>练习（分钟）<input v-model.number="form.practiceMinutes" class="input" type="number" min="0" step="1" required /></label>
    </div>
    <label><input v-model="form.required" type="checkbox" /> 必修节点</label>
    <div class="fields">
      <label v-for="(label, key) in lines" :key="key">
        {{ label }}<textarea v-model="content[key]" class="input" rows="4" placeholder="每行一条" />
      </label>
    </div>
    <fieldset>
      <legend>配套视频</legend>
      <div v-for="(video, index) in form.videoResources" :key="index" class="video-row">
        <label>视频标题<input v-model.trim="video.title" class="input" required /></label>
        <label>B 站链接或 BV 号<input v-model.trim="video.bvid" class="input" required placeholder="https://www.bilibili.com/video/BV…" /></label>
        <label>分集<input v-model.number="video.page" class="input" type="number" min="1" step="1" required /></label>
        <label>时长（秒）<input v-model.number="video.durationSeconds" class="input" type="number" min="0" step="1" /></label>
        <button type="button" class="btn btn-ghost" @click="form.videoResources.splice(index, 1)">移除</button>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" @click="form.videoResources.push({ title: '', bvid: '', page: 1 })">添加配套视频</button>
      <p class="muted">其他平台的视频链接可添加到「关联资源与文件」。</p>
    </fieldset>
    <label>前置节点
      <select v-model="form.prerequisiteNodeIds" class="input" multiple :size="Math.min(6, Math.max(2, candidates.length))">
        <option v-for="node in candidates" :key="node.id" :value="node.id">{{ node.nodeCode }} · {{ node.title }}</option>
      </select>
    </label>
    <details>
      <summary>成果要求与测验蓝图</summary>
      <label>成果要求（JSON）<textarea v-model="artifact" class="input" rows="4" /></label>
      <label>测验蓝图（JSON）<textarea v-model="quiz" class="input" rows="4" /></label>
    </details>
    <p v-if="error" class="alert alert-danger" role="alert">{{ error }}</p>
    <div class="actions">
      <button type="button" v-if="creating" class="btn btn-ghost" :disabled="busy" @click="emit('cancel')">取消</button>
      <button class="btn btn-primary" :disabled="busy">{{ creating ? '创建节点' : '保存学习内容' }}</button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import type { AdminNode, RoadmapNodeInput } from './roadmapsApi'

const props = defineProps<{ node?: AdminNode; candidates: AdminNode[]; nextOrder: number; busy: boolean; creating: boolean }>()
const emit = defineEmits<{ save: [input: RoadmapNodeInput]; cancel: [] }>()
const node = props.node
const lines = { objectives: '学习目标', highFrequency: '高频考点', commonMistakes: '常见误区', searchKeywords: '搜索关键词' } as const
const content = reactive({
  objectives: node?.objectives?.join('\n') ?? '', highFrequency: node?.highFrequency?.join('\n') ?? '',
  commonMistakes: node?.commonMistakes?.join('\n') ?? '', searchKeywords: node?.searchKeywords?.join('\n') ?? '',
})
const form = reactive({
  nodeCode: node?.nodeCode ?? '', title: node?.title ?? '', nodeOrder: node?.nodeOrder ?? props.nextOrder,
  difficulty: node?.difficulty ?? 'MEDIUM', estimatedMinutes: node?.estimatedMinutes ?? 30,
  practiceMinutes: node?.practiceMinutes ?? 15, required: node?.required ?? true,
  videoResources: (node?.videoResources ?? []).map(video => ({ ...video })),
  prerequisiteNodeIds: [...(node?.prerequisiteNodeIds ?? [])],
})
const toJson = (value: unknown) => value == null ? '' : JSON.stringify(value, null, 2)
const artifact = ref(toJson(node?.artifactRequirement))
const quiz = ref(toJson(node?.quizBlueprint))
const error = ref('')
const split = (text: string) => text.split('\n').map(line => line.trim()).filter(Boolean)

function save() {
  error.value = ''
  const videoResources = []
  for (const video of form.videoResources) {
    const bvid = /^(?:BV[\da-z]+)$/i.test(video.bvid)
      ? video.bvid : /^https?:\/\/(?:www\.)?bilibili\.com\/video\/(BV[\da-z]+)/i.exec(video.bvid)?.[1]
    if (!bvid) {
      error.value = '请输入 B 站视频链接或 BV 号。'
      return
    }
    videoResources.push({ ...video, bvid, durationSeconds: typeof video.durationSeconds === 'number' ? video.durationSeconds : null })
  }
  let artifactRequirement: unknown
  let quizBlueprint: unknown
  try {
    artifactRequirement = artifact.value.trim() ? JSON.parse(artifact.value) : undefined
    quizBlueprint = quiz.value.trim() ? JSON.parse(quiz.value) : undefined
  } catch {
    error.value = '成果要求和测验蓝图应填写有效 JSON。'
    return
  }
  emit('save', {
    ...form, videoResources, objectives: split(content.objectives), highFrequency: split(content.highFrequency),
    commonMistakes: split(content.commonMistakes), searchKeywords: split(content.searchKeywords),
    artifactRequirement, quizBlueprint,
  })
}
</script>

<style scoped>
.node-form { display: grid; gap: 14px; }
.fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(210px, 100%), 1fr)); gap: 12px; }
fieldset { min-width: 0; border: 1px solid var(--color-border); border-radius: var(--radius-sm); }
.video-row { display: flex; flex-wrap: wrap; align-items: end; gap: 8px; padding-bottom: 10px; }
.video-row label { flex: 1 1 110px; }
details label { display: block; margin-top: 8px; }
</style>
