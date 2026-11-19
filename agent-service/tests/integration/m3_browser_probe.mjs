/**
 * M3-J4 实际浏览器场景探针库（Owner: MiniMax Code）。
 *
 * 交付边界（与派发卡 m3-j4-browser-probe-minimax-20261119 一致）：
 * - 只提供库实现：不启动浏览器 / 服务 / 模型 / 网络，不创建 BrowserContext，不登录，不调用 API，
 *   不设置 Pinia 或 storage。
 * - 调用方传入真实 Playwright Page 与统一凭据脱敏函数 redact；所有文字与异常输出统一经由 redact。
 * - 只读取真实 UI DOM 与网络响应允许元数据（URL pathname / method / status）；
 *   不读取 header、body、token、HAR、trace、storage。
 * - 不伪造成功：任何一步观测不到就保持 false，不补造 true。
 */

/** 整体目标预算：40 秒。 */
const TOTAL_BUDGET_MS = 40_000

/** 各步骤有限超时（实际以整体预算封顶）。 */
const STEP_TIMEOUTS = {
  step1: 12_000,
  step2: 8_000,
  step3: 8_000,
  step4: 8_000,
  step5: 6_000,
  step6: 10_000,
}

const SELECTORS = {
  trigger: '[data-testid="floating-agent-trigger"]',
  panel: '[data-testid="floating-agent-panel"]',
  composer: '[data-testid="chat-composer"]',
  sendBtn: '[data-testid="chat-send-btn"]',
  stopBtn: '[data-testid="chat-stop-btn"]',
  steerBtn: '[data-testid="chat-steer-btn"]',
  questionCard: '[data-testid="agent-question-card"]',
  questionText: '[data-testid="agent-question-text"]',
  optionBtn: '[data-testid="question-option-btn"]',
  historyBtn: '[data-testid="floating-history-btn"]',
  historyList: '[data-testid="floating-history-list"]',
  historyItem: '[data-testid="floating-history-item"]',
  currentHistoryItem: '[data-testid="floating-history-item"].is-current',
  newSessionBtn: '[data-testid="floating-new-session-btn"]',
  errorLine: '[data-testid="chat-error-line"]',
  assistantBubble: '.message-bubble.msg-assistant',
  assistantFinal: '.message-bubble.msg-assistant:not(.streaming)',
  userBubble: '.message-bubble.msg-user',
}

/** 场景固定文案。 */
const PROMPT_STRUCTURED = '请结构化提问'
const OPTION_REVIEW_WRONG = '复盘活跃错题'
const PROMPT_SCHEDULE = '查看今日日程安排'
const PROMPT_WRONG_SUMMARY = '查看错题汇总'
const PROMPT_STEER = '插话演示'
const STEER_TEXT = '请优先复习错题'

const CHINESE_RE = /[\u4e00-\u9fff]/

/** 冻结的 check 表面：全部先置 false，只有真实观测到才置 true。 */
const CHECK_KEYS = [
  'step1_prompt_http_200',
  'step1_question_card_visible',
  'step1_question_text_chinese',
  'step1_option_found',
  'step1_respond_http_200',
  'step1_reply_mentions_choice',
  'step1_card_dismissed',
  'step1_no_error',
  'step2_prompt_http_200',
  'step2_assistant_reply_present',
  'step2_no_error',
  'step3_prompt_http_200',
  'step3_assistant_reply_present',
  'step3_no_error',
  'step4_reloaded',
  'step4_panel_visible',
  'step4_saved_prompts_restored',
  'step4_user_choice_restored',
  'step4_no_duplicate_option_bubbles',
  'step4_assistant_order_preserved',
  'step4_no_stale_question_answered',
  'step5_history_drawer_opened',
  'step5_history_has_current_record',
  'step5_new_session_created',
  'step5_history_reopened',
  'step5_history_returned_to_old',
  'step5_history_restored',
  'step5_history_restored_no_duplicate',
  'step6_prompt_http_200',
  'step6_steer_clicked',
  'step6_steer_http_200',
  'step6_final_reply_includes_steer',
  'step6_no_error',
]

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

function remaining(deadline) {
  return Math.max(0, deadline - Date.now())
}

/** 递归把字符串交给调用方 redact；不引入任何独立凭据表。 */
function redactDeep(redact, value) {
  if (typeof value === 'string') return String(redact(value))
  if (Array.isArray(value)) return value.map(item => redactDeep(redact, item))
  if (value && typeof value === 'object') {
    const out = {}
    for (const [key, item] of Object.entries(value)) out[key] = redactDeep(redact, item)
    return out
  }
  return value
}

function errorText(redact, error) {
  const raw = error instanceof Error ? (error.stack || error.message || String(error)) : String(error)
  return String(redact(raw)).slice(0, 600)
}

/**
 * 网络响应元数据记录器：只保留 pathname / method / status。
 */
function attachNetworkRecorder(page, redact) {
  const events = {
    prompt: [],
    respond: [],
    steer: [],
    stop: [],
    create: [],
    list: [],
    snapshot: [],
    events: [],
    eventsRange: [],
    resume: [],
  }

  const classify = (pathname, method) => {
    if (pathname.endsWith('/prompt')) return 'prompt'
    if (pathname.endsWith('/respond')) return 'respond'
    if (pathname.endsWith('/steer')) return 'steer'
    if (pathname.endsWith('/stop')) return 'stop'
    if (pathname.endsWith('/resume')) return 'resume'
    if (pathname.endsWith('/snapshot')) return 'snapshot'
    if (pathname.endsWith('/events/range')) return 'eventsRange'
    if (pathname.endsWith('/events')) return 'events'
    if (pathname.endsWith('/sessions')) return method === 'POST' ? 'create' : 'list'
    return null
  }

  const handler = response => {
    try {
      const url = new URL(response.url())
      const method = response.request().method()
      const kind = classify(url.pathname, method)
      if (!kind) return
      events[kind].push({ method, path: url.pathname, status: response.status() })
    } catch {
      // 响应元数据不可解析时忽略，绝不读取 header/body。
    }
  }

  try {
    page.on('response', handler)
  } catch (error) {
    events.__setupError = errorText(redact, error)
  }

  return {
    events,
    dispose() {
      try {
        page.off('response', handler)
      } catch {
        // 忽略卸载失败。
      }
    },
  }
}

async function pollUntil(fn, { timeoutMs, deadline, intervalMs = 100 }) {
  const end = Math.min(Date.now() + timeoutMs, deadline)
  while (Date.now() < end) {
    try {
      const value = await fn()
      if (value) return value
    } catch {
      // 单次探测失败继续轮询，直到预算耗尽。
    }
    await sleep(intervalMs)
  }
  return null
}

async function isVisible(page, selector) {
  try {
    return await page.locator(selector).first().isVisible()
  } catch {
    return false
  }
}

async function waitForVisible(page, selector, timeoutMs, deadline) {
  const result = await pollUntil(async () => {
    const locator = page.locator(selector).first()
    if (await locator.isVisible()) return true
    return null
  }, { timeoutMs, deadline })
  return result === true
}

async function waitForHidden(page, selector, timeoutMs, deadline) {
  const result = await pollUntil(async () => {
    const locator = page.locator(selector).first()
    const visible = await locator.isVisible().catch(() => false)
    return visible ? null : true
  }, { timeoutMs, deadline })
  return result === true
}

async function readAllText(page, selector, limit = 60) {
  try {
    const locator = page.locator(selector)
    const total = await locator.count()
    const texts = []
    for (let i = 0; i < Math.min(total, limit); i += 1) {
      try {
        texts.push((await locator.nth(i).innerText()).trim())
      } catch {
        texts.push('')
      }
    }
    return texts
  } catch {
    return []
  }
}

function countOccurrences(texts, token) {
  let total = 0
  for (const text of texts) {
    if (!text) continue
    total += text.split(token).length - 1
  }
  return total
}

async function visibleErrorCount(page) {
  try {
    const locator = page.locator(SELECTORS.errorLine)
    const total = await locator.count()
    let visible = 0
    for (let i = 0; i < total; i += 1) {
      if (await locator.nth(i).isVisible().catch(() => false)) visible += 1
    }
    return visible
  } catch {
    return 0
  }
}

async function waitForHttp(ctx, kind, sinceIndex, timeoutMs) {
  const list = ctx.net.events[kind]
  const found = await pollUntil(async () => {
    if (list.length > sinceIndex) return list[list.length - 1]
    return null
  }, { timeoutMs, deadline: ctx.deadline })
  return found || null
}

async function waitForAssistantReply(ctx, predicate, timeoutMs, sinceIndex = 0) {
  const hit = await pollUntil(async () => {
    const texts = await readAllText(ctx.page, SELECTORS.assistantFinal)
    const match = texts.slice(sinceIndex).find(text => text && predicate(text, texts))
    return match || null
  }, { timeoutMs, deadline: ctx.deadline })
  return hit || null
}

function actionOptions(ctx) { return { timeout: Math.max(1, Math.min(3000, remaining(ctx.deadline))) } }

async function readBubbleSequence(page) {
  return page.locator('.message-bubble:not(.streaming)').evaluateAll(nodes => nodes.map(node => ({
    role: node.classList.contains('msg-user') ? 'user' : 'assistant', text: node.innerText.trim(),
  })))
}

async function sendComposerMessage(ctx, text) {
  const composer = ctx.page.locator(SELECTORS.composer).first()
  await composer.fill(text, actionOptions(ctx))
  await ctx.page.locator(SELECTORS.sendBtn).first().click(actionOptions(ctx))
}

async function ensurePanelOpen(ctx) {
  try {
    const panelVisible = await ctx.page.locator(SELECTORS.panel).first().isVisible()
    if (panelVisible) return true
    const triggerVisible = await waitForVisible(ctx.page, SELECTORS.trigger, 5_000, ctx.deadline)
    if (!triggerVisible) return false
    await ctx.page.locator(SELECTORS.trigger).first().click(actionOptions(ctx))
    return waitForVisible(ctx.page, SELECTORS.panel, 3_000, ctx.deadline)
  } catch (error) {
    ctx.errors.push(errorText(ctx.redact, error))
    return false
  }
}

/** 场景 1：结构化提问 → 点击「复盘活跃错题」→ respond 200 → 答复含选择 → 卡片消失。 */
async function runStep1(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step1 = step
  const timeout = Math.min(STEP_TIMEOUTS.step1, remaining(ctx.deadline))
  const assistantBefore = (await readAllText(ctx.page, SELECTORS.assistantFinal)).length
  const promptBefore = ctx.net.events.prompt.length
  const respondBefore = ctx.net.events.respond.length

  try {
    await sendComposerMessage(ctx, PROMPT_STRUCTURED)
    const promptResponse = await waitForHttp(ctx, 'prompt', promptBefore, timeout)
    checks.step1_prompt_http_200 = promptResponse?.status === 200
    step.promptStatus = promptResponse ? promptResponse.status : null

    const cardVisible = await waitForVisible(ctx.page, SELECTORS.questionCard, timeout, ctx.deadline)
    checks.step1_question_card_visible = cardVisible
    step.questionCardVisible = cardVisible

    let questionText = ''
    if (cardVisible) {
      try {
        questionText = (await ctx.page.locator(SELECTORS.questionText).first().innerText()).trim()
      } catch {
        questionText = ''
      }
    }
    checks.step1_question_text_chinese = CHINESE_RE.test(questionText)
    step.questionText = questionText

    let optionIndex = -1
    const optionLabels = []
    try {
      const options = ctx.page.locator(SELECTORS.optionBtn)
      const total = await options.count()
      for (let i = 0; i < total; i += 1) {
        const label = (await options.nth(i).innerText()).trim()
        optionLabels.push(label)
        if (label.includes(OPTION_REVIEW_WRONG)) optionIndex = i
      }
    } catch {
      optionLabels.length = 0
    }
    checks.step1_option_found = optionIndex >= 0
    step.optionLabels = optionLabels

    if (optionIndex >= 0) {
      await ctx.page.locator(SELECTORS.optionBtn).nth(optionIndex).click(actionOptions(ctx))
      const respondResponse = await waitForHttp(ctx, 'respond', respondBefore, timeout)
      checks.step1_respond_http_200 = respondResponse?.status === 200
      step.respondStatus = respondResponse ? respondResponse.status : null

      const reply = await waitForAssistantReply(ctx, text => text.includes(OPTION_REVIEW_WRONG), timeout, assistantBefore)
      checks.step1_reply_mentions_choice = Boolean(reply)
      step.replyMentionsChoice = Boolean(reply)

      checks.step1_card_dismissed = await waitForHidden(ctx.page, SELECTORS.questionCard, timeout, ctx.deadline)
    } else {
      checks.step1_respond_http_200 = false
      checks.step1_reply_mentions_choice = false
      checks.step1_card_dismissed = false
    }

    const errorCount = await visibleErrorCount(ctx.page)
    checks.step1_no_error = errorCount === 0
    step.visibleErrorCount = errorCount
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/** 场景 2：只读日程查询（允许空或存量，禁止硬造数据）。 */
async function runStep2(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step2 = step
  const timeout = Math.min(STEP_TIMEOUTS.step2, remaining(ctx.deadline))
  const promptBefore = ctx.net.events.prompt.length
  const assistantBefore = (await readAllText(ctx.page, SELECTORS.assistantFinal)).length

  try {
    await sendComposerMessage(ctx, PROMPT_SCHEDULE)
    const promptResponse = await waitForHttp(ctx, 'prompt', promptBefore, timeout)
    checks.step2_prompt_http_200 = promptResponse?.status === 200
    step.promptStatus = promptResponse ? promptResponse.status : null

    const reply = await waitForAssistantReply(
      ctx,
      text => text.includes('日程'),
      timeout, assistantBefore,
    )
    checks.step2_assistant_reply_present = Boolean(reply)
    step.assistantReplyPresent = Boolean(reply)

    const errorCount = await visibleErrorCount(ctx.page)
    checks.step2_no_error = errorCount === 0
    step.visibleErrorCount = errorCount
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/** 场景 3：错题汇总只读查询。 */
async function runStep3(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step3 = step
  const timeout = Math.min(STEP_TIMEOUTS.step3, remaining(ctx.deadline))
  const promptBefore = ctx.net.events.prompt.length
  const assistantBefore = (await readAllText(ctx.page, SELECTORS.assistantFinal)).length

  try {
    await sendComposerMessage(ctx, PROMPT_WRONG_SUMMARY)
    const promptResponse = await waitForHttp(ctx, 'prompt', promptBefore, timeout)
    checks.step3_prompt_http_200 = promptResponse?.status === 200
    step.promptStatus = promptResponse ? promptResponse.status : null

    const reply = await waitForAssistantReply(
      ctx,
      text => text.includes('错题'),
      timeout, assistantBefore,
    )
    checks.step3_assistant_reply_present = Boolean(reply)
    step.assistantReplyPresent = Boolean(reply)

    const errorCount = await visibleErrorCount(ctx.page)
    checks.step3_no_error = errorCount === 0
    step.visibleErrorCount = errorCount
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/** 场景 4：整页 reload 后重新开浮窗，验证历史按序恢复、无重复、旧卡不再被回答。 */
async function runStep4(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step4 = step
  const timeout = Math.min(STEP_TIMEOUTS.step4, remaining(ctx.deadline))
  const respondBefore = ctx.net.events.respond.length

  try {
    const bubblesBefore = await readBubbleSequence(ctx.page)
    const userBefore = await readAllText(ctx.page, SELECTORS.userBubble)
    const assistantBefore = await readAllText(ctx.page, SELECTORS.assistantFinal)
    step.userBubbleCountBefore = userBefore.length
    step.assistantBubbleCountBefore = assistantBefore.length

    await ctx.page.reload({ waitUntil: 'domcontentloaded', timeout })
    checks.step4_reloaded = true

    const opened = await ensurePanelOpen(ctx)
    checks.step4_panel_visible = opened
    step.panelVisible = opened

    const restored = await pollUntil(async () => {
      const userTexts = await readAllText(ctx.page, SELECTORS.userBubble)
      const assistantTexts = await readAllText(ctx.page, SELECTORS.assistantFinal)
      const hasPrompts = userTexts.some(text => text.includes(PROMPT_STRUCTURED))
        && userTexts.some(text => text.includes(PROMPT_WRONG_SUMMARY))
      const assistantGrew = assistantTexts.length === assistantBefore.length && userTexts.length === userBefore.length
      return hasPrompts && assistantGrew ? { userTexts, assistantTexts } : null
    }, { timeoutMs: timeout, deadline: ctx.deadline })

    const userTexts = restored ? restored.userTexts : await readAllText(ctx.page, SELECTORS.userBubble)
    const assistantTexts = restored ? restored.assistantTexts : await readAllText(ctx.page, SELECTORS.assistantFinal)

    checks.step4_saved_prompts_restored = userTexts.some(text => text.includes(PROMPT_STRUCTURED))
      && userTexts.some(text => text.includes(PROMPT_WRONG_SUMMARY))
    const optionCount = countOccurrences(userTexts, OPTION_REVIEW_WRONG)
    checks.step4_user_choice_restored = optionCount >= 1
    checks.step4_no_duplicate_option_bubbles = optionCount === 1
    step.userChoiceOccurrences = optionCount
    step.userBubbleCountAfter = userTexts.length
    step.assistantBubbleCountAfter = assistantTexts.length

    const bubblesAfter = await readBubbleSequence(ctx.page)
    checks.step4_assistant_order_preserved = JSON.stringify(bubblesBefore) === JSON.stringify(bubblesAfter)
      && JSON.stringify(assistantBefore) === JSON.stringify(assistantTexts)
      && JSON.stringify(userBefore) === JSON.stringify(userTexts)
    step.bubbleOrderPreserved = checks.step4_assistant_order_preserved

    const cardVisible = await isVisible(ctx.page, SELECTORS.questionCard)
    const respondAfter = ctx.net.events.respond.length
    checks.step4_no_stale_question_answered = !cardVisible && respondAfter === respondBefore
    step.questionCardVisibleAfterReload = cardVisible
    step.respondCountAfterReload = respondAfter
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/** 场景 5：历史抽屉 → 新建会话 → 从历史返回旧会话，恢复无重复。 */
async function runStep5(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step5 = step
  const timeout = Math.min(STEP_TIMEOUTS.step5, remaining(ctx.deadline))

  try {
    await ctx.page.locator(SELECTORS.historyBtn).first().click(actionOptions(ctx))
    const drawerVisible = await waitForVisible(ctx.page, SELECTORS.historyList, timeout, ctx.deadline)
    checks.step5_history_drawer_opened = drawerVisible
    step.drawerVisible = drawerVisible

    const oldSessionId = await pollUntil(async () => {
      const current = ctx.page.locator(SELECTORS.currentHistoryItem)
      if (await current.count() !== 1) return null
      return current.first().getAttribute('data-session-id', actionOptions(ctx))
    }, { timeoutMs: timeout, deadline: ctx.deadline })
    checks.step5_history_has_current_record = Boolean(oldSessionId)
    step.historyItemCount = await ctx.page.locator(SELECTORS.historyItem).count()
    step.currentItemCount = await ctx.page.locator(SELECTORS.currentHistoryItem).count()
    if (!oldSessionId) throw Error('Current session did not appear in history')

    const bubblesBefore = await readBubbleSequence(ctx.page)
    const userBefore = await readAllText(ctx.page, SELECTORS.userBubble)
    await ctx.page.locator(SELECTORS.newSessionBtn).first().click(actionOptions(ctx))
    const cleared = await pollUntil(async () => {
      const texts = await readAllText(ctx.page, SELECTORS.userBubble)
      return texts.length < userBefore.length ? true : null
    }, { timeoutMs: timeout, deadline: ctx.deadline })
    checks.step5_new_session_created = cleared === true
    step.newSessionCreated = cleared === true

    await ctx.page.locator(SELECTORS.historyBtn).first().click(actionOptions(ctx))
    const drawerAgain = await waitForVisible(ctx.page, SELECTORS.historyList, timeout, ctx.deadline)
    checks.step5_history_reopened = drawerAgain

    let clickedOld = false
    if (drawerAgain) {
      const items = ctx.page.locator(SELECTORS.historyItem)
      const total = await items.count()
      for (let i = 0; i < total; i += 1) {
        const id = await items.nth(i).getAttribute('data-session-id', actionOptions(ctx)).catch(() => null)
        if (oldSessionId && id === oldSessionId) {
          await items.nth(i).click(actionOptions(ctx))
          clickedOld = true
          break
        }
      }
    }
    checks.step5_history_returned_to_old = clickedOld

    const restored = await pollUntil(async () => {
      const userTexts = await readAllText(ctx.page, SELECTORS.userBubble)
      const assistantTexts = await readAllText(ctx.page, SELECTORS.assistantFinal)
      const hasPrompts = userTexts.some(text => text.includes(PROMPT_STRUCTURED))
        && userTexts.some(text => text.includes(PROMPT_WRONG_SUMMARY))
      return hasPrompts && assistantTexts.length > 0 ? { userTexts, assistantTexts } : null
    }, { timeoutMs: timeout, deadline: ctx.deadline })

    const userTexts = restored ? restored.userTexts : await readAllText(ctx.page, SELECTORS.userBubble)
    const assistantTexts = restored ? restored.assistantTexts : await readAllText(ctx.page, SELECTORS.assistantFinal)
    const structuredCount = countOccurrences(userTexts, PROMPT_STRUCTURED)
    const summaryCount = countOccurrences(userTexts, PROMPT_WRONG_SUMMARY)
    const optionCount = countOccurrences(userTexts, OPTION_REVIEW_WRONG)
    checks.step5_history_restored = Boolean(restored)
    checks.step5_history_restored_no_duplicate = structuredCount === 1 && summaryCount === 1 && optionCount === 1
      && countOccurrences(userTexts, PROMPT_SCHEDULE) === 1
      && JSON.stringify(bubblesBefore) === JSON.stringify(await readBubbleSequence(ctx.page))
    step.structuredPromptOccurrences = structuredCount
    step.summaryPromptOccurrences = summaryCount
    step.userChoiceOccurrences = optionCount
    step.userBubbleCount = userTexts.length
    step.assistantBubbleCount = assistantTexts.length
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/** 场景 6（必须最后）：插话演示 → 工作中文本 → steer 200 → 最终答复含插话。 */
async function runStep6(ctx) {
  const { checks, observed } = ctx
  const step = { startedAt: new Date().toISOString() }
  observed.steps.step6 = step
  const timeout = Math.min(STEP_TIMEOUTS.step6, remaining(ctx.deadline))
  const promptBefore = ctx.net.events.prompt.length
  const steerBefore = ctx.net.events.steer.length
  const assistantBefore = (await readAllText(ctx.page, SELECTORS.assistantFinal)).length

  try {
    await sendComposerMessage(ctx, PROMPT_STEER)
    await ctx.page.locator(SELECTORS.composer).first().fill(STEER_TEXT, actionOptions(ctx))
    const promptResponse = await waitForHttp(ctx, 'prompt', promptBefore, timeout)
    checks.step6_prompt_http_200 = promptResponse?.status === 200
    step.promptStatus = promptResponse ? promptResponse.status : null

    // 工作中出现插话按钮的前提是输入框非空：立刻补写插话文本，再轮询按钮。

    const steerClicked = await pollUntil(async () => {
      const visible = await isVisible(ctx.page, SELECTORS.steerBtn)
      if (!visible) return null
      await ctx.page.locator(SELECTORS.steerBtn).first().click(actionOptions(ctx))
      return true
    }, { timeoutMs: timeout, deadline: ctx.deadline, intervalMs: 60 })
    checks.step6_steer_clicked = steerClicked === true
    step.steerClicked = steerClicked === true

    const steerResponse = await waitForHttp(ctx, 'steer', steerBefore, timeout)
    checks.step6_steer_http_200 = steerResponse?.status === 200
    step.steerStatus = steerResponse ? steerResponse.status : null

    const reply = await waitForAssistantReply(
      ctx,
      text => text.includes(STEER_TEXT),
      timeout, assistantBefore,
    )
    checks.step6_final_reply_includes_steer = Boolean(reply)
    step.finalReplyIncludesSteer = Boolean(reply)

    const errorCount = await visibleErrorCount(ctx.page)
    checks.step6_no_error = errorCount === 0
    step.visibleErrorCount = errorCount
  } catch (error) {
    step.error = errorText(ctx.redact, error)
    ctx.errors.push(step.error)
  }
  step.finishedAt = new Date().toISOString()
}

/**
 * 运行 M3 实际浏览器场景探针。
 *
 * @param {{ page: import('playwright').Page, redact: (value: string) => string }} options
 * @returns {Promise<{ checks: Record<string, boolean>, observed: Record<string, unknown> }>}
 */
export async function runM3Scenario({ page, redact }) {
  if (!page || typeof page.locator !== 'function') {
    throw new TypeError('runM3Scenario requires a real Playwright page')
  }
  if (typeof redact !== 'function') {
    throw new TypeError('runM3Scenario requires a caller-provided redact function')
  }

  const startedAt = new Date().toISOString()
  const startedMs = Date.now()
  const deadline = startedMs + TOTAL_BUDGET_MS
  const checks = {}
  for (const key of CHECK_KEYS) checks[key] = false
  const observed = {
    startedAt,
    finishedAt: null,
    durationMs: null,
    totalBudgetMs: TOTAL_BUDGET_MS,
    steps: {},
    network: {},
    errors: [],
  }

  const recorder = attachNetworkRecorder(page, redact)
  const ctx = { page, redact, checks, observed, net: recorder, deadline, errors: observed.errors }

  try {
    const panelReady = await ensurePanelOpen(ctx)
    observed.panelReady = panelReady
    observed.network = recorder.events
    if (!panelReady) {
      observed.errors.push('浮窗未就绪：未找到已展开面板或触发入口')
      observed.finishedAt = new Date().toISOString()
      observed.durationMs = Date.now() - startedMs
      return { checks, observed: redactDeep(redact, observed) }
    }

    await runStep1(ctx)
    await runStep2(ctx)
    await runStep3(ctx)
    await runStep4(ctx)
    await runStep5(ctx)
    await runStep6(ctx)
  } catch (error) {
    observed.errors.push(errorText(redact, error))
  } finally {
    recorder.dispose()
  }

  observed.finishedAt = new Date().toISOString()
  observed.durationMs = Date.now() - startedMs
  observed.network = recorder.events
  return { checks, observed: redactDeep(redact, observed) }
}

export default runM3Scenario
