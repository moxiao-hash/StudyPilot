import { onBeforeUnmount, onMounted } from 'vue'

/**
 * 订阅悬浮 Agent 或业务操作派发的 `studypilot:business-data-changed` 事件，
 * 在相关变更生效后触发当前页面静默刷新（忽略纯页面跳转事件 `navigation.resolve`）。
 */
export function useBusinessDataRefresh(onRefresh: () => void | Promise<unknown>): void {
  if (typeof window === 'undefined') return

  const handler = (event: Event) => {
    const detail = (event as CustomEvent<{ toolName?: string }>).detail
    if (detail?.toolName === 'navigation.resolve') return
    void Promise.resolve(onRefresh()).catch(() => {})
  }

  onMounted(() => {
    window.addEventListener('studypilot:business-data-changed', handler)
  })

  onBeforeUnmount(() => {
    window.removeEventListener('studypilot:business-data-changed', handler)
  })
}
