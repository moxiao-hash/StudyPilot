import { main, isCliEntry } from './m2_codex_browser_helper.mjs'
import { runM3Scenario } from './m3_browser_probe.mjs'

async function runM4Scenario({ page, redact }) {
  const result = await runM3Scenario({ page, redact })
  const checks = {
    ...result.checks,
    task_preview_waits: false,
    task_chat_ok_does_not_confirm: false,
    task_reject: false,
    task_post_reject_continuation: false,
    task_confirm: false,
    task_post_confirm_continuation: false,
    task_reload_preserves_terminal_states: false,
  }
  const card = page.getByTestId('agent-task-action-card')
  const assistantBubbles = page.locator('[data-testid="chat-msg-assistant"]')
  async function sendAndWaitAssistant(text, expectedSnippet) {
    const before = await assistantBubbles.count()
    await page.getByTestId('chat-composer').fill(text, { timeout: 4000 })
    await page.getByTestId('chat-send-btn').click({ timeout: 4000 })
    const next = assistantBubbles.nth(before)
    await next.getByText(expectedSnippet).waitFor({ timeout: 7000 })
    return next
  }
  async function preview(index) {
    await page.getByTestId('chat-composer').fill('演示任务完成预览', { timeout: 4000 })
    await page.getByTestId('chat-send-btn').click({ timeout: 4000 })
    const action = card.nth(index)
    await action.getByTestId('task-action-confirm').waitFor({ timeout: 7000 })
    return action
  }
  async function waitStatus(action, status) {
    await action.getByTestId('task-action-status').getByText(status, { exact: true }).waitFor({ timeout: 5000 })
  }
  try {
    const first = await preview(0)
    await waitStatus(first, '等待确认')
    checks.task_preview_waits = true

    await sendAndWaitAssistant('好的', '不会执行或确认任务变更')
    await waitStatus(first, '等待确认')
    checks.task_chat_ok_does_not_confirm = await first.getByTestId('task-action-confirm').isVisible()

    await first.getByTestId('task-action-reject').click({ timeout: 4000 })
    await waitStatus(first, '已拒绝')
    checks.task_reject = true

    await sendAndWaitAssistant('核对刚才的任务操作并继续建议下一步', '仍为 TODO')
    checks.task_post_reject_continuation = true

    const second = await preview(1)
    await second.getByTestId('task-action-confirm').click({ timeout: 4000 })
    await waitStatus(second, '已完成')
    await second.getByTestId('task-action-result-note').getByText('COMPLETED').waitFor({ timeout: 5000 })
    checks.task_confirm = true

    await sendAndWaitAssistant('核对刚才的任务操作并继续建议下一步', '当前为 COMPLETED')
    checks.task_post_confirm_continuation = true

    await page.reload({ waitUntil: 'domcontentloaded', timeout: 6000 })
    if (!await page.getByTestId('floating-agent-panel').isVisible()) {
      await page.getByTestId('floating-agent-trigger').click({ timeout: 6000 })
    }
    await waitStatus(card.nth(0), '已拒绝')
    await waitStatus(card.nth(1), '已完成')
    await card.nth(1).getByTestId('task-action-result-note').getByText('COMPLETED').waitFor({ timeout: 5000 })
    checks.task_reload_preserves_terminal_states = await card.count() === 2
  } catch (error) {
    result.observed.taskActionError = redact(String(error))
  }
  return { checks, observed: result.observed }
}

if (isCliEntry(process.argv[1], import.meta.url)) await main({ scenarioProbe: runM4Scenario })
