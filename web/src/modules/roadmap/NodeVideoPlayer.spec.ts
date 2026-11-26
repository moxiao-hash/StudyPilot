import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import NodeView from './NodeView.vue'
import { roadmapApi } from '@/services/roadmap'
import type { RoadmapNode } from '@/types/roadmap'

vi.mock('@/services/roadmap', () => ({
  roadmapApi: {
    getNode: vi.fn(),
    getCurrentMap: vi.fn(),
    getNodeQuiz: vi.fn(),
    checkIn: vi.fn(),
    retryNodeQuiz: vi.fn(),
    quickVerification: vi.fn(),
  },
}))

const baseNode: RoadmapNode = {
  id: 'studypilot-java-ai-v2-spring-web-quickstart',
  code: 'spring-web-quickstart',
  order: 1,
  title: 'SpringBootWeb 快速入门',
  objectives: ['编写第一个 SpringBoot Controller 接口'],
  highFrequency: ['RestController 与 RequestMapping'],
  commonMistakes: ['忘记导入 web starter 依赖'],
  searchKeywords: ['SpringBootWeb 快速入门'],
  estimatedMinutes: 60,
  practiceMinutes: 30,
  difficulty: 'MEDIUM',
  required: true,
  prerequisiteCodes: [],
  availabilityStatus: 'AVAILABLE',
  learningStatus: 'NOT_STARTED',
  checkInStatus: 'MISSING',
  quizStatus: 'NOT_GENERATED',
  artifactStatus: 'NOT_REQUIRED',
  completionStatus: 'INCOMPLETE',
  diagnosticMastered: false,
  displayStatus: 'AVAILABLE',
  version: 0,
  videoResources: [
    {
      bvid: 'BV1yGydYEE3H',
      page: 28,
      title: 'Web入门-SpringBootWeb-快速入门',
      durationSeconds: 780,
    },
    {
      bvid: 'BV1yGydYEE3H',
      page: 29,
      title: 'Web入门-SpringBootWeb-入门程序解析',
      durationSeconds: 540,
    },
  ],
}

async function mountNode() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/roadmap', name: 'roadmap', component: { template: '<div />' } },
      { path: '/roadmap/modules/:id', name: 'roadmap-module', component: { template: '<div />' } },
      { path: '/roadmap/nodes/:id', name: 'roadmap-node', component: NodeView },
    ],
  })
  await router.push('/roadmap/nodes/studypilot-java-ai-v2-spring-web-quickstart')
  await router.isReady()
  return mount(NodeView, { global: { plugins: [router] } })
}

describe('NodeView embedded Bilibili video player', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(roadmapApi.getNodeQuiz).mockRejectedValue({ response: { status: 404 } })
  })

  it('renders the embedded player and switches episodes when clicking playlist items', async () => {
    vi.mocked(roadmapApi.getNode).mockResolvedValue(baseNode)
    const wrapper = await mountNode()
    await flushPromises()

    const iframe = wrapper.get('iframe')
    expect(iframe.attributes('src')).toBe(
      'https://player.bilibili.com/player.html?bvid=BV1yGydYEE3H&p=28&autoplay=0&danmaku=0',
    )
    expect(wrapper.text()).toContain('当前播放：P28 · Web入门-SpringBootWeb-快速入门')

    const episodeButtons = wrapper.findAll('[data-testid="video-episode-btn"]')
    expect(episodeButtons).toHaveLength(2)
    await episodeButtons[1].trigger('click')

    expect(wrapper.get('iframe').attributes('src')).toBe(
      'https://player.bilibili.com/player.html?bvid=BV1yGydYEE3H&p=29&autoplay=0&danmaku=0',
    )
    expect(wrapper.text()).toContain('当前播放：P29 · Web入门-SpringBootWeb-入门程序解析')
  })

  it('omits the video block when the node has no videoResources', async () => {
    vi.mocked(roadmapApi.getNode).mockResolvedValue({ ...baseNode, videoResources: [] })
    const wrapper = await mountNode()
    await flushPromises()

    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.find('[data-testid="video-playlist"]').exists()).toBe(false)
  })
})
