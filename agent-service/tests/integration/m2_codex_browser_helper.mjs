/**
 * M2 Codex isolated browser helper (B1 Alice + B2 Bob + B3 unauthenticated gate).
 *
 * Designed for invocation via M2 owned process-group runner:
 * - Zero side effects on module import (explicit normalized CLI entry guard).
 * - Single shared redaction context scrubbing aliceToken, bobToken, controlToken
 *   across all checks, observed payloads, console/page errors, and catch paths.
 * - Emits a single JSON document conforming to m2_fixture_result.parse_fixture_result.
 */
import { realpathSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const DEFAULT_PLAYWRIGHT_PATH = '/Users/moxiao/.codex/skills/gstack/node_modules/playwright-core'
const DEFAULT_CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

export function normalizeSecrets(secrets) {
  if (!Array.isArray(secrets)) return []
  const unique = new Set()
  for (const item of secrets) {
    if (typeof item === 'string' && item.length > 0) {
      unique.add(item)
    }
  }
  return Array.from(unique).sort((a, b) => b.length - a.length)
}

export function createRedactor(secrets) {
  const list = normalizeSecrets(secrets)
  return function redactText(input) {
    let text = String(input ?? '')
    for (const secret of list) {
      text = text.split(secret).join('[REDACTED]')
    }
    return text
  }
}

export function redactDeep(value, secrets) {
  const redactText = createRedactor(secrets)
  function walk(node) {
    if (typeof node === 'string') return redactText(node)
    if (typeof node === 'number') return Number.isFinite(node) ? node : null
    if (typeof node === 'boolean' || node === null || node === undefined) return node ?? null
    if (node instanceof Error) {
      return {
        name: redactText(node.name || 'Error'),
        message: redactText(node.message || 'error'),
      }
    }
    if (Array.isArray(node)) return node.map(item => walk(item))
    if (typeof node === 'object') {
      const out = {}
      for (const [k, v] of Object.entries(node)) {
        out[redactText(k)] = walk(v)
      }
      return out
    }
    return redactText(String(node))
  }
  return walk(value)
}

export function isCliEntry(argv1, metaUrl) {
  if (typeof argv1 !== 'string' || argv1.length === 0 || typeof metaUrl !== 'string') {
    return false
  }
  try {
    const targetPath = realpathSync(resolve(argv1))
    const selfPath = realpathSync(fileURLToPath(metaUrl))
    return targetPath === selfPath
  } catch {
    try {
      return resolve(argv1) === fileURLToPath(metaUrl)
    } catch {
      return false
    }
  }
}

function buildReport(checks, observed, secrets, extra = {}) {
  const safeChecks = {}
  const entries = Object.entries(checks || {})
  if (entries.length === 0) {
    safeChecks.stdin_contract_valid = false
  } else {
    for (const [key, val] of entries) {
      safeChecks[key] = Boolean(val)
    }
  }
  const total = Object.keys(safeChecks).length
  const passed = Object.values(safeChecks).filter(Boolean).length
  const status = total > 0 && passed === total ? 'ok' : 'fail'
  return redactDeep(
    {
      status,
      passed,
      total,
      checks: safeChecks,
      observed: observed ?? {},
      ...extra,
    },
    secrets,
  )
}

function readStdinText() {
  return new Promise((resolvePromise, rejectPromise) => {
    const chunks = []
    process.stdin.on('data', chunk => chunks.push(Buffer.from(chunk)))
    process.stdin.on('end', () => resolvePromise(Buffer.concat(chunks).toString('utf8')))
    process.stdin.on('error', err => rejectPromise(err))
  })
}

function validateContract(rawObj) {
  if (typeof rawObj !== 'object' || rawObj === null || Array.isArray(rawObj)) {
    return null
  }
  const requiredStrings = [
    'webUrl',
    'agentBaseUrl',
    'javaBaseUrl',
    'aliceToken',
    'aliceOwnerId',
    'bobToken',
    'bobOwnerId',
    'expectedNodeId',
  ]
  for (const key of requiredStrings) {
    if (typeof rawObj[key] !== 'string' || rawObj[key].trim().length === 0) {
      return null
    }
  }
  return {
    webUrl: rawObj.webUrl.replace(/\/+$/, ''),
    agentBaseUrl: rawObj.agentBaseUrl.replace(/\/+$/, ''),
    javaBaseUrl: rawObj.javaBaseUrl.replace(/\/+$/, ''),
    aliceToken: rawObj.aliceToken,
    aliceOwnerId: rawObj.aliceOwnerId,
    bobToken: rawObj.bobToken,
    bobOwnerId: rawObj.bobOwnerId,
    controlToken: typeof rawObj.controlToken === 'string' ? rawObj.controlToken : '',
    expectedNodeId: rawObj.expectedNodeId,
    chromeExecutablePath:
      typeof rawObj.chromeExecutablePath === 'string' && rawObj.chromeExecutablePath.length > 0
        ? rawObj.chromeExecutablePath
        : DEFAULT_CHROME_PATH,
    playwrightModulePath:
      typeof rawObj.playwrightModulePath === 'string' && rawObj.playwrightModulePath.length > 0
        ? rawObj.playwrightModulePath
        : DEFAULT_PLAYWRIGHT_PATH,
  }
}

async function runAuthenticatedChatTurn(context, { webUrl, token, label, runStopDemo, redact, scenarioProbe }) {
  const webOrigin = new URL(webUrl).origin
  const expiresAt = new Date(Date.now() + 3600_000).toISOString()

  await context.addInitScript(
    ({ targetOrigin, jwt, exp }) => {
      if (window.location.origin === targetOrigin) {
        window.sessionStorage.setItem('studypilot.accessToken', jwt)
        window.sessionStorage.setItem('studypilot.accessTokenExpiresAt', exp)
      }
    },
    { targetOrigin: webOrigin, jwt: token, exp: expiresAt },
  )

  const page = await context.newPage()
  const consoleErrors = []
  const pageErrors = []
  const networkSummary = {
    authMeStatuses: [],
    keyStatusStatuses: [],
    sessionsCreated: [],
    promptStatuses: [],
    stopStatuses: [],
  }

  page.on('console', msg => {
    if (msg.type() === 'error') {
      consoleErrors.push(redact(msg.text()).slice(0, 240))
    }
  })
  page.on('pageerror', err => {
    pageErrors.push(redact(err?.message || String(err)).slice(0, 240))
  })
  page.on('response', async resp => {
    try {
      const url = resp.url()
      const status = resp.status()
      const method = resp.request().method()
      if (url.endsWith('/api/auth/me') && method === 'GET') {
        networkSummary.authMeStatuses.push(status)
      } else if (url.endsWith('/agent/v1/settings/key') && method === 'GET') {
        networkSummary.keyStatusStatuses.push(status)
      } else if (url.endsWith('/agent/v1/sessions') && method === 'POST') {
        let body = null
        let reqBody = null
        try {
          body = await resp.json()
        } catch {
          body = null
        }
        try {
          reqBody = JSON.parse(resp.request().postData() || '{}')
        } catch {
          reqBody = {}
        }
        const sess = body?.session ?? {}
        const rtSource = sess.runtimeSource ?? {}
        networkSummary.sessionsCreated.push({
          status,
          sessionId: typeof sess.sessionId === 'string' ? sess.sessionId : null,
          mode: typeof reqBody?.mode === 'string' ? reqBody.mode : (rtSource.transport === 'offline-mock' ? 'offline-mock' : null),
          transport: typeof rtSource.transport === 'string' ? rtSource.transport : null,
          businessSource: typeof reqBody?.businessSource === 'string' ? reqBody.businessSource : null,
          configVersion: typeof sess.configVersion === 'string' ? sess.configVersion : null,
        })
      } else if (url.includes('/agent/v1/sessions/') && url.endsWith('/prompts') && method === 'POST') {
        networkSummary.promptStatuses.push(status)
      } else if (url.includes('/agent/v1/sessions/') && url.endsWith('/stop') && method === 'POST') {
        networkSummary.stopStatuses.push(status)
      }
    } catch {
      // ignore response inspection error
    }
  })

  await page.goto(`${webUrl}/roadmap`, { waitUntil: 'domcontentloaded', timeout: 20000 })
  const trigger = page.locator('[data-testid="floating-agent-trigger"]')
  await trigger.waitFor({ state: 'visible', timeout: 15000 })

  const storageHasToken = await page.evaluate(() => {
    const val = window.sessionStorage.getItem('studypilot.accessToken')
    return typeof val === 'string' && val.length > 0
  })

  await trigger.click()
  const panel = page.locator('[data-testid="floating-agent-panel"]')
  await panel.waitFor({ state: 'visible', timeout: 10000 })

  const composer = page.locator('[data-testid="chat-composer"]')
  const sendBtn = page.locator('[data-testid="chat-send-btn"]')
  await composer.fill('我现在进度怎样，接下来先学什么？')
  await sendBtn.click()

  const completedAssistant = page.locator('.message-bubble.msg-assistant:not(.streaming)')
  await completedAssistant.first().waitFor({ state: 'visible', timeout: 30000 })
  await sendBtn.waitFor({ state: 'visible', timeout: 15000 })

  const assistantText = redact((await completedAssistant.first().innerText()).trim())
  let turn2BudgetText = null
  let turn3RecallText = null
  let stopDemoResult = null

  if (runStopDemo) {
    // Turn 2: 30-minute task suggestion via real Java learning.tasks.list
    await composer.fill('今天只有 30 分钟呢？')
    await sendBtn.click()
    await completedAssistant.nth(1).waitFor({ state: 'visible', timeout: 30000 })
    await sendBtn.waitFor({ state: 'visible', timeout: 15000 })
    turn2BudgetText = redact((await completedAssistant.nth(1).innerText()).trim())

    // Turn 3: multi-turn referential recall without extra tool call
    await composer.fill('刚才我的时间限制是多少？')
    await sendBtn.click()
    await completedAssistant.nth(2).waitFor({ state: 'visible', timeout: 30000 })
    await sendBtn.waitFor({ state: 'visible', timeout: 15000 })
    turn3RecallText = redact((await completedAssistant.nth(2).innerText()).trim())

    // Turn 4: Stop cancellation demo
    await composer.fill('取消演示')
    await sendBtn.click()
    const streamingBubble = page.locator('.message-bubble.msg-assistant.streaming')
    await streamingBubble.waitFor({ state: 'visible', timeout: 15000 })
    const stopBtn = page.locator('[data-testid="chat-stop-btn"]')
    await stopBtn.waitFor({ state: 'visible', timeout: 10000 })
    await stopBtn.click()
    await sendBtn.waitFor({ state: 'visible', timeout: 15000 })
    stopDemoResult = {
      stopButtonClicked: true,
      sendButtonRestored: await sendBtn.isVisible(),
      stopStatuses: networkSummary.stopStatuses,
      note: 'mock cancellation stream triggered via 取消演示',
    }
  }

  const extraProbe = scenarioProbe ? await scenarioProbe({ page, redact }) : undefined
  const errorLineCount = await page.locator('[data-testid="chat-error-line"]').count()

  return {
    ...(extraProbe ? { extraProbe } : {}),
    label,
    finalPath: new URL(page.url()).pathname,
    storageHasToken,
    triggerMounted: true,
    panelOpened: true,
    assistantText,
    turn2BudgetText,
    turn3RecallText,
    errorLineCount,
    networkSummary,
    stopDemoResult,
    consoleErrors,
    pageErrors,
  }
}

export async function main({ scenarioProbe } = {}) {
  let rawStdin = ''
  try {
    rawStdin = await readStdinText()
  } catch {
    const report = buildReport({ stdin_contract_valid: false }, { reason: 'stdin_read_error' }, [])
    process.stdout.write(`${JSON.stringify(report)}\n`)
    process.exitCode = 1
    return
  }

  let parsedStdin = null
  try {
    parsedStdin = JSON.parse(rawStdin)
  } catch {
    const report = buildReport({ stdin_contract_valid: false }, { reason: 'stdin_json_parse_error' }, [])
    process.stdout.write(`${JSON.stringify(report)}\n`)
    process.exitCode = 1
    return
  }

  const candidateSecrets = [
    typeof parsedStdin?.aliceToken === 'string' ? parsedStdin.aliceToken : '',
    typeof parsedStdin?.bobToken === 'string' ? parsedStdin.bobToken : '',
    typeof parsedStdin?.controlToken === 'string' ? parsedStdin.controlToken : '',
  ]
  const redact = createRedactor(candidateSecrets)

  const contract = validateContract(parsedStdin)
  if (contract === null) {
    const report = buildReport(
      { stdin_contract_valid: false },
      { reason: 'missing_or_invalid_contract_fields' },
      candidateSecrets,
    )
    process.stdout.write(`${JSON.stringify(report)}\n`)
    process.exitCode = 1
    return
  }

  const secrets = [contract.aliceToken, contract.bobToken, contract.controlToken]
  const checks = {
    stdin_contract_valid: true,
  }
  const observed = {}
  let browser = null
  let unauthClosed = false
  let aliceClosed = false
  let bobClosed = false
  let browserClosed = false

  try {
    const require = createRequire(import.meta.url)
    const { chromium } = require(contract.playwrightModulePath)
    browser = await chromium.launch({
      executablePath: contract.chromeExecutablePath,
      headless: true,
      ignoreDefaultArgs: ['--no-sandbox', '--disable-web-security'],
    })

    // 1. B3: Unauthenticated context -> redirected to /login, floating trigger absent
    const unauthContext = await browser.newContext()
    try {
      const unauthPage = await unauthContext.newPage()
      await unauthPage.goto(`${contract.webUrl}/roadmap`, {
        waitUntil: 'domcontentloaded',
        timeout: 20000,
      })
      await unauthPage.waitForURL(url => url.pathname === '/login', { timeout: 10000 })
      const triggerCount = await unauthPage.locator('[data-testid="floating-agent-trigger"]').count()
      const panelCount = await unauthPage.locator('[data-testid="floating-agent-panel"]').count()
      checks.b3_unauthenticated_redirected_and_hidden =
        new URL(unauthPage.url()).pathname === '/login' && triggerCount === 0 && panelCount === 0
      observed.unauthenticated = {
        pathname: new URL(unauthPage.url()).pathname,
        triggerCount,
        panelCount,
      }
    } finally {
      await unauthContext.close()
      unauthClosed = true
    }

    // 2. B1: Alice authenticated context -> real /api/auth/me, floating trigger, session, prompt, Stop
    const aliceContext = await browser.newContext()
    try {
      const aliceRun = await runAuthenticatedChatTurn(aliceContext, {
        webUrl: contract.webUrl,
        token: contract.aliceToken,
        label: 'alice',
        runStopDemo: true,
        redact,
        scenarioProbe,
      })
      observed.alice = aliceRun
      if (aliceRun.extraProbe) {
        for (const [key, passed] of Object.entries(aliceRun.extraProbe.checks ?? {})) {
          checks[`m3_${key}`] = passed === true
        }
      }
      const firstSession = aliceRun.networkSummary.sessionsCreated[0] ?? null
      checks.b1_alice_auth_me_200 = aliceRun.networkSummary.authMeStatuses.includes(200)
      checks.b3_alice_key_status_401_stays_offline =
        aliceRun.networkSummary.keyStatusStatuses.includes(401)
        && firstSession?.mode === 'offline-mock'
        && firstSession?.businessSource === 'java-real'
      checks.b1_alice_session_created_java_real =
        Boolean(firstSession?.sessionId)
        && firstSession?.mode === 'offline-mock'
        && firstSession?.businessSource === 'java-real'
      checks.b1_alice_assistant_completed_without_error =
        aliceRun.errorLineCount === 0
        && aliceRun.assistantText.includes('系统记录：当前学习路线')
        && aliceRun.assistantText.includes('系统记录：节点')
      checks.b1_alice_turn2_tasks_and_turn3_recall_completed =
        typeof aliceRun.turn2BudgetText === 'string'
        && aliceRun.turn2BudgetText.includes('M2-J2 fixture task')
        && aliceRun.turn2BudgetText.includes('未在系统中排定日程')
        && typeof aliceRun.turn3RecallText === 'string'
        && aliceRun.turn3RecallText.includes('你刚才给出的限制是 30 分钟')
        && aliceRun.turn3RecallText.includes('未修改任何系统记录')
      checks.b3_alice_stop_demo_completed =
        Boolean(aliceRun.stopDemoResult?.stopButtonClicked)
        && Boolean(aliceRun.stopDemoResult?.sendButtonRestored)
    } finally {
      await aliceContext.close()
      aliceClosed = true
    }

    // 3. B2: Bob isolated non-persistent context -> real /api/auth/me, empty roadmap, no Alice leak
    const bobContext = await browser.newContext()
    try {
      const bobRun = await runAuthenticatedChatTurn(bobContext, {
        webUrl: contract.webUrl,
        token: contract.bobToken,
        label: 'bob',
        runStopDemo: false,
        redact,
      })
      observed.bob = bobRun
      const bobSession = bobRun.networkSummary.sessionsCreated[0] ?? null
      const aliceSessionId = observed.alice?.networkSummary?.sessionsCreated?.[0]?.sessionId ?? null
      checks.b2_bob_auth_me_200 = bobRun.networkSummary.authMeStatuses.includes(200)
      checks.b2_bob_session_isolated_from_alice =
        Boolean(bobSession?.sessionId)
        && bobSession?.sessionId !== aliceSessionId
        && bobSession?.mode === 'offline-mock'
        && bobSession?.businessSource === 'java-real'
      checks.b2_bob_empty_roadmap_no_alice_leak =
        bobRun.errorLineCount === 0
        && bobRun.assistantText.includes('当前路线没有可用节点')
        && !bobRun.assistantText.includes('系统记录：节点')
        && !bobRun.assistantText.includes(contract.expectedNodeId)
    } finally {
      await bobContext.close()
      bobClosed = true
    }
  } catch (err) {
    checks.browser_scenarios_completed_without_exception = false
    observed.error = redact(err?.stack || err?.message || String(err)).slice(0, 500)
  } finally {
    if (browser !== null) {
      try {
        await browser.close()
        browserClosed = true
      } catch {
        browserClosed = false
      }
    }
  }

  const report = buildReport(checks, observed, secrets, {
    contextsClosed: Boolean(unauthClosed && aliceClosed && bobClosed),
    browserClosed: Boolean(browserClosed),
  })
  process.stdout.write(`${JSON.stringify(report)}\n`)
  process.exitCode = report.status === 'ok' ? 0 : 1
}

if (isCliEntry(process.argv[1], import.meta.url)) {
  void main()
}
