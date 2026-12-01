import { nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import FloatingAgentHost from './FloatingAgentHost.vue'
import { useFloatingAgentStore } from './floatingAgentStore'
import { sendPrompt, uploadAttachment } from './floatingAgentClient'

vi.mock('./floatingAgentClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./floatingAgentClient')>()
  return {
    ...actual,
    openEventStream: vi.fn(() => ({ close: vi.fn() })),
    uploadAttachment: vi.fn(),
    sendPrompt: vi.fn(),
  }
})

describe('FloatingAgentHost attachments', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('rejects files larger than 100MB and uploads valid image files for sending', async () => {
    const pinia = createPinia()
    const wrapper = mount(FloatingAgentHost, {
      global: {
        plugins: [pinia],
        stubs: { RouterLink: true },
      },
    })
    const store = useFloatingAgentStore(pinia)
    store.open = true
    store.sessionId = 'sess-upload-1'
    store.runtimeMode = 'offline-mock'
    await nextTick()

    expect(wrapper.find('[data-testid="chat-attach-btn"]').exists()).toBe(true)

    const oversized = { name: 'huge.zip', size: 101 * 1024 * 1024, type: 'application/zip' } as File
    await store.uploadFiles([oversized])
    await nextTick()
    expect(wrapper.get('[data-testid="attachment-error"]').text()).toContain('100MB')

    vi.mocked(uploadAttachment).mockResolvedValue({
      attachmentId: 'att_img_1',
      filename: 'error.png',
      contentType: 'image/png',
      sizeBytes: 2048,
      isImage: true,
      previewUrl: '/agent/v1/sessions/sess-upload-1/attachments/att_img_1',
    })
    vi.mocked(sendPrompt).mockResolvedValue({
      status: 'ACCEPTED',
      turnId: 'turn-1',
    })

    const imgFile = new File(['pngbytes'], 'error.png', { type: 'image/png' })
    await store.uploadFiles([imgFile])
    await flushPromises()

    expect(wrapper.get('[data-testid="pending-attachments"]').text()).toContain('error.png')
    expect(wrapper.get('[data-testid="chat-send-btn"]').attributes('disabled')).toBeUndefined()

    await wrapper.get('form.input-form').trigger('submit')
    await flushPromises()

    expect(sendPrompt).toHaveBeenCalledWith(
      expect.any(String),
      'sess-upload-1',
      expect.any(String),
      '',
      expect.any(Object),
      [
        expect.objectContaining({
          attachmentId: 'att_img_1',
          filename: 'error.png',
          isImage: true,
        }),
      ],
    )
    expect(wrapper.find('[data-testid="pending-attachments"]').exists()).toBe(false)
    expect(wrapper.find('img.msg-att-image').exists()).toBe(true)
  })
})
