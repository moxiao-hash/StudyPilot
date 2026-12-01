import { randomUUID } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ATTACHMENTS_ROOT = process.env.STUDYPILOT_AGENT_ATTACHMENTS_DIR
  || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../.runtime/attachments')
const IMG_MARKER_RE = /\[\[SP_IMG:([A-Za-z0-9_-]+)\/([A-Za-z0-9_-]+)\]\]/g

const pending = new Map()
const MAX_BODY_BYTES = 48_000
const MAX_RESPONSE_BYTES = 2_000_000
const M5_EXTENDED_TOOL_INTERN_TO_EXTERN = Object.freeze({
  // 扩展「查」工具（免审批直通）
  'learning.goals.list': 'learning_goals_list',
  'learning.plans.list': 'learning_plans_list',
  'learning.plan.get': 'learning_plan_get',
  'roadmap.stage.get': 'roadmap_stage_get',
  'roadmap.module.get': 'roadmap_module_get',
  'assessment.wrong_questions.list': 'assessment_wrong_questions_list',
  'assessment.node_quiz_status.get': 'assessment_node_quiz_status_get',
  'assessment.quiz.get': 'assessment_quiz_get',
  'materials.list': 'materials_list',
  'materials.get': 'materials_get',
  'automation.settings.get': 'automation_settings_get',
  'automation.rules.list': 'automation_rules_list',
  'workspaces.list': 'workspaces_list',
  'notifications.list': 'notifications_list',
  'navigation.resolve': 'navigation_resolve',
  // 全站「增」工具（免审批直通）
  'learning.goal.create': 'learning_goal_create',
  'learning.plan.create': 'learning_plan_create',
  'learning.plan.confirm': 'learning_plan_confirm',
  'learning.task.create': 'learning_task_create',
  'roadmap.enroll': 'roadmap_enroll',
  'assessment.node_quiz.generate': 'assessment_node_quiz_generate',
  'assessment.node_quiz.retry': 'assessment_node_quiz_retry',
  'assessment.task_quiz.generate': 'assessment_task_quiz_generate',
  'assessment.wrong_question_review.create': 'assessment_wrong_question_review_create',
  'materials.text.import': 'materials_text_import',
  'materials.web.import': 'materials_web_import',
  'workspaces.register': 'workspaces_register',
  'notifications.mark_read': 'notifications_mark_read',
  'automation.rule.create': 'automation_rule_create',
  // 全站「改」工具（人话确认卡审批）
  'learning.goal.update': 'learning_goal_update',
  'learning.plan.update': 'learning_plan_update',
  'roadmap.upgrade': 'roadmap_upgrade',
  'schedule.refresh': 'schedule_refresh',
  'materials.update': 'materials_update',
  'settings.learning.update': 'settings_learning_update',
  'automation.rule.update': 'automation_rule_update',
  'automation.settings.update': 'automation_settings_update',
  // 全站「删」工具（人话确认卡审批）
  'learning.goal.delete': 'learning_goal_delete',
  'learning.plan.delete': 'learning_plan_delete',
  'learning.task.delete': 'learning_task_delete',
  'materials.delete': 'materials_delete',
  'assessment.wrong_question.delete': 'assessment_wrong_question_delete',
  'automation.rule.delete': 'automation_rule_delete',
  'workspaces.delete': 'workspaces_delete',
})

// Nine reviewed read tools plus native questions and governed/CRUD capabilities.
const TOOL_INTERN_TO_EXTERN = Object.freeze({
  'roadmap.current.get': 'roadmap_current_get',
  'roadmap.node.get': 'roadmap_node_get',
  'learning.tasks.list': 'learning_tasks_list',
  'learning.task.update': 'learning_task_update',
  'assessment.mastery.list': 'assessment_mastery_list',
  'schedule.today.get': 'schedule_today_get',
  'schedule.unfinished.get': 'schedule_unfinished_get',
  'settings.learning.get': 'settings_learning_get',
  'learning.context.get': 'learning_context_get',
  'assessment.wrong_questions.summary': 'assessment_wrong_questions_summary',
  'ask_user_question': 'ask_user_question',
  ...M5_EXTENDED_TOOL_INTERN_TO_EXTERN,
})
const TOOL_EXTERN_TO_INTERN = Object.freeze(Object.fromEntries(Object.entries(TOOL_INTERN_TO_EXTERN).map(([k, v]) => [v, k])))
const tools = new Set(Object.keys(TOOL_INTERN_TO_EXTERN))

function internToExtern(name) { return TOOL_INTERN_TO_EXTERN[name] ?? name }
function externToIntern(name) { return TOOL_EXTERN_TO_INTERN[name] ?? name }

// 出站：内部点号工具名 → 官方合法下划线名（tools 声明与 assistant 工具调用历史）
function mapOutboundToolNames(body, { normalizeCustomOpenAi = false } = {}) {
  if (typeof body !== 'string') return body
  let parsed
  try { parsed = JSON.parse(body) } catch { return body }
  if (!parsed || typeof parsed !== 'object') return body
  if (normalizeCustomOpenAi && !String(parsed.model || '').toLowerCase().includes('deepseek')) {
    if (parsed.thinking && typeof parsed.thinking === 'object') {
      if (parsed.thinking.type === 'disabled') {
        delete parsed.reasoning_effort
      }
      delete parsed.thinking
    }
  }
  if (Array.isArray(parsed.tools)) {
    for (const tool of parsed.tools) {
      if (tool?.function && typeof tool.function.name === 'string') tool.function.name = internToExtern(tool.function.name)
    }
  }
  if (Array.isArray(parsed.messages)) {
    for (const message of parsed.messages) {
      if (message?.role === 'user' && typeof message.content === 'string' && message.content.includes('[[SP_IMG:')) {
        const imageUrls = []
        const cleaned = message.content.replace(IMG_MARKER_RE, (_full, sid, attId) => {
          const sidecar = path.join(ATTACHMENTS_ROOT, sid, `${attId}.llm.json`)
          if (existsSync(sidecar)) {
            try {
              const info = JSON.parse(readFileSync(sidecar, 'utf8'))
              if (typeof info?.dataUrl === 'string' && info.dataUrl.startsWith('data:image/')) {
                imageUrls.push(info.dataUrl)
              }
            } catch {
              // ignore unreadable image sidecar
            }
          }
          return ''
        }).trim()
        if (imageUrls.length > 0) {
          message.content = [
            { type: 'text', text: cleaned || '请查看我上传的图片。' },
            ...imageUrls.map((url) => ({ type: 'image_url', image_url: { url } })),
          ]
        } else {
          message.content = cleaned
        }
      }
      if (Array.isArray(message?.tool_calls)) {
        for (const call of message.tool_calls) {
          if (call?.function && typeof call.function.name === 'string') call.function.name = internToExtern(call.function.name)
        }
      }
    }
  }
  return JSON.stringify(parsed)
}

const ALL_VALID_TOOL_NAMES = new Set([
  ...Object.keys(TOOL_INTERN_TO_EXTERN),
  ...Object.values(TOOL_INTERN_TO_EXTERN),
])

function isPrefixOfValidTool(str) {
  for (const name of ALL_VALID_TOOL_NAMES) {
    if (name.startsWith(str)) return true
  }
  return false
}

// 入站流式：外部下划线工具名 → 内部点号名；名称可能跨 chunk 分片，按 index 累积到完整外部名后还原为单个内部名。
function createInboundToolNameMapper(allowedTools) {
  const states = new Map() // index -> { accum: string, resolved: string | null, emitted: boolean }
  return {
    // 原地还原事件中的 tool_calls 名称（外部合法名 → 内部点号名）；未知名称立即抛出阻断。
    remap(event) {
      const choices = event?.choices
      if (!Array.isArray(choices)) return event
      for (const choice of choices) {
        const calls = choice?.delta?.tool_calls
        if (!Array.isArray(calls)) continue
        for (const call of calls) {
          const idx = call?.index
          if (typeof idx !== 'number' || !call?.function) continue
          const state = states.get(idx) ?? { accum: '', resolved: null, emitted: false }
          const frag = call.function.name
          const carriesName = typeof frag === 'string'
          if (carriesName) {
            state.accum += frag
            if (!isPrefixOfValidTool(state.accum)) {
              throw Error(`unknown inbound tool name: ${state.accum}`)
            }
            const target = TOOL_EXTERN_TO_INTERN[state.accum] ?? (tools.has(state.accum) ? state.accum : undefined)
            if (target !== undefined) {
              if (!allowedTools.has(target)) throw Error('official inbound tool is disabled')
              state.resolved = target
              if (!state.emitted) {
                call.function.name = target
                state.emitted = true
              } else {
                delete call.function.name
              }
            } else {
              delete call.function.name
            }
          } else {
            // 后续仅带参数的帧不得重复输出工具名
            delete call.function.name
          }
          states.set(idx, state)
        }
      }
      return event
    },
    assertComplete() {
      for (const [, state] of states) {
        if (!state.resolved) {
          throw Error(`incomplete inbound tool name: ${state.accum}`)
        }
      }
    },
  }
}

export function acceptBudgetResponse(message) {
  if (!['budgetResponse', 'requestResponse'].includes(message.type)) return false
  const entry = pending.get(message.requestId)
  if (entry) {
    pending.delete(message.requestId)
    clearTimeout(entry.timer)
    if (message.ok) entry.resolve(message.result)
    else entry.reject(new Error('official budget rejected request'))
  }
  return true
}

function budgetRpc(action, payload) {
  return new Promise((resolve, reject) => {
    const requestId = randomUUID()
    const timer = setTimeout(() => {
      pending.delete(requestId)
      reject(new Error('official budget controller unavailable'))
    }, 10_000)
    const type = ['attempt', 'response', 'complete', 'failed'].includes(action) ? 'request' : 'budget'
    pending.set(requestId, { resolve, reject, timer })
    process.stdout.write(`${JSON.stringify({ type, requestId, action, ...payload })}\n`)
  })
}

function keys(value, allowed) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(k => !allowed.includes(k))) throw Error('unsupported official request shape')
}

function validate(input, init, endpoint, sessionId, allowCompaction, allowedTools, {
  allowedModel = 'deepseek-flash',
  maxOutputTokens = 2048,
  allowThinking = false,
  maxBodyBytes = MAX_BODY_BYTES,
} = {}) {
  if (typeof input !== 'string' || input !== endpoint || init?.method !== 'POST') throw Error('official target blocked')
  const headers = new Headers(init.headers)
  const sid = headers.get('x-deepseek-harness-session-id')
  if (headers.has('x-deepseek-harness-compact') && (allowCompaction !== true
    || headers.get('x-deepseek-harness-compact') !== '1' || sid !== sessionId)) {
    throw Error('auxiliary compaction blocked')
  }
  if (sid && sid !== sessionId) throw Error('official session mismatch')
  if (typeof init.body !== 'string' || Buffer.byteLength(init.body, 'utf8') > maxBodyBytes) throw Error('official full request exceeds byte bound')
  const body = JSON.parse(init.body)
  const allowedBodyKeys = ['model', 'messages', 'stream', 'stream_options', 'thinking', 'max_tokens', 'tools', 'temperature', 'stop']
  if (allowThinking) allowedBodyKeys.push('reasoning_effort')
  keys(body, allowedBodyKeys)
  if (body.model !== allowedModel || body.stream !== true || !Number.isInteger(body.max_tokens) || body.max_tokens < 1 || body.max_tokens > maxOutputTokens) throw Error('official model/output bound rejected')
  if (body.stream_options !== undefined) {
    keys(body.stream_options, ['include_usage'])
    if (body.stream_options.include_usage !== true) throw Error('official usage required')
  } else if (!allowThinking && allowedModel === 'deepseek-flash') {
    throw Error('official usage required')
  }
  if (body.thinking !== undefined) {
    keys(body.thinking, ['type'])
    if (allowThinking) {
      if (!['disabled', 'enabled'].includes(body.thinking.type)) throw Error('official thinking mode invalid')
    } else if (body.thinking.type !== 'disabled') {
      throw Error('official thinking must be disabled')
    }
  } else if (!allowThinking && allowedModel === 'deepseek-flash') {
    throw Error('official thinking must be disabled')
  }
  if (!Array.isArray(body.messages) || body.messages.length < 1 || body.messages.length > 64) throw Error('official message count bound')
  let totalCalls = 0
  const allowedMsgKeys = allowThinking
    ? ['role', 'content', 'reasoning_content', 'tool_calls', 'tool_call_id']
    : ['role', 'content', 'tool_calls', 'tool_call_id']
  const allowNullAssistantContent = allowThinking || allowedModel !== 'deepseek-flash'
  for (const message of body.messages) {
    keys(message, allowedMsgKeys)
    const validNullableContent = allowNullAssistantContent
      && message.role === 'assistant'
      && message.content === null
      && (message.tool_calls !== undefined || message.reasoning_content !== undefined)
    if (!['system', 'user', 'assistant', 'tool'].includes(message.role)
      || (typeof message.content !== 'string' && !validNullableContent)) {
      throw Error('official text-only history required')
    }
    if (message.tool_calls !== undefined) {
      if (!Array.isArray(message.tool_calls) || message.tool_calls.length > 16) throw Error('official tool call bound')
      totalCalls += message.tool_calls.length
      if (totalCalls > 64) throw Error('official total tool call bound')
      for (const call of message.tool_calls) {
        keys(call, ['id', 'type', 'function'])
        keys(call.function, ['name', 'arguments'])
        if (call.type !== 'function' || typeof call.id !== 'string' || !allowedTools.has(call.function.name) || typeof call.function.arguments !== 'string') throw Error('official tool call rejected')
      }
    }
    if (message.tool_call_id !== undefined && typeof message.tool_call_id !== 'string') throw Error('invalid tool result')
  }
  if (body.tools !== undefined) {
    if (!Array.isArray(body.tools) || body.tools.length > allowedTools.size) throw Error('official tool count bound')
    for (const tool of body.tools) {
      keys(tool, ['type', 'function'])
      keys(tool.function, ['name', 'description', 'parameters'])
      if (tool.type !== 'function' || !allowedTools.has(tool.function.name)) throw Error('official tool rejected')
    }
  }
  if (body.temperature !== undefined && (typeof body.temperature !== 'number' || !Number.isFinite(body.temperature) || body.temperature < 0 || body.temperature > 2)) throw Error('invalid temperature')
  if (body.stop !== undefined && !(typeof body.stop === 'string' || Array.isArray(body.stop) && body.stop.length <= 16 && body.stop.every(s => typeof s === 'string'))) throw Error('invalid stop')
}

export function createGuardedFetch({
  endpoint, sessionId, apiKey, rpc, fetchImpl, timeoutMs = 30_000,
  allowCompaction = false, allowTaskPreview = false,
  allowedModel = 'deepseek-flash', maxOutputTokens = 2048,
  allowThinking = false, maxBodyBytes = MAX_BODY_BYTES,
  maxPromptTokens = 256_000, logErrors = false,
  normalizeCustomOpenAi = false,
}) {
  const allowedTools = new Set(tools)
  if (!allowTaskPreview) {
    allowedTools.delete('learning.task.update')
    for (const key of Object.keys(M5_EXTENDED_TOOL_INTERN_TO_EXTERN)) {
      allowedTools.delete(key)
    }
  }
  return async (input, init) => {
    try {
      validate(input, init, endpoint, sessionId, allowCompaction, allowedTools, {
        allowedModel, maxOutputTokens, allowThinking, maxBodyBytes,
      })
    } catch (error) {
      if (logErrors) console.error('[official_transport] validate rejected:', error instanceof Error ? error.message : String(error))
      throw error
    }
    if (!apiKey) throw Error('official key missing')
    init.signal?.throwIfAborted()
    const { reservationId } = await rpc('reserve', {})
    if (!reservationId) throw Error('official reservation missing')
    if (init.signal?.aborted) {
      await rpc('notSent', { reservationId })
      init.signal.throwIfAborted()
    }
    // 出站：内部点号工具名 → 官方合法下划线名（声明与 assistant 历史一致）
    const outboundBody = mapOutboundToolNames(init.body, { normalizeCustomOpenAi })
    const signal = AbortSignal.any([AbortSignal.timeout(timeoutMs), ...(init.signal ? [init.signal] : [])])
    await rpc('attempt', { reservationId })
    let finished = false
    const failed = async () => {
      if (!finished) {
        finished = true
        await rpc('failed', { reservationId })
      }
    }
    let response
    try {
      if (logErrors) {
        console.error('[official_transport] sending POST', endpoint, 'model=' + allowedModel, 'bytes=' + Buffer.byteLength(outboundBody, 'utf8'))
      }
      // Only server launch facts supply endpoint/key/session; no model headers leave.
      response = await fetchImpl(endpoint, {
        method: 'POST',
        headers: {
          authorization: `Bearer ${apiKey}`,
          'content-type': 'application/json',
          accept: 'text/event-stream',
          'user-agent': 'StudyPilot/1.0',
          'x-title': 'StudyPilot',
          'http-referer': 'http://127.0.0.1:15173',
        },
        body: outboundBody,
        redirect: 'error',
        signal,
      })
      await rpc('response', { reservationId, httpStatus: response.status })
      if (response.status >= 300 && response.status < 400) throw Error('official redirect blocked')
      if (!response.ok || !response.body) {
        if (logErrors && !response.ok) {
          const rawSnippet = await response.clone().text().catch(() => '')
          const cleanSnippet = apiKey ? rawSnippet.replaceAll(apiKey, '[REDACTED]') : rawSnippet
          console.error('[official_transport] upstream HTTP', response.status, cleanSnippet.replace(/\s+/g, ' ').slice(0, 300))
        }
        await failed()
        return response
      }
    } catch (error) {
      if (logErrors) {
        const cause = error?.cause
        const causeDetail = cause ? `cause=${cause.code || ''} ${cause.message || String(cause)} errno=${cause.errno || ''} syscall=${cause.syscall || ''}` : 'no-cause'
        console.error('[official_transport] fetch failed:', error instanceof Error ? error.message : String(error), causeDetail.replace(/\s+/g, ' '))
      }
      await failed()
      throw error
    }
    let bytes = 0, line = '', usage, usages = 0, done = false, invalid = false, terminal = false
    const decoder = new TextDecoder()
    const toolNameMapper = createInboundToolNameMapper(allowedTools)
    const mappedLines = []
    const consume = text => {
      line += text
      let index
      while ((index = line.indexOf('\n')) >= 0) {
        const current = line.slice(0, index).trim()
        line = line.slice(index + 1)
        if (!current.startsWith('data:')) continue
        const data = current.slice(5).trim()
        if (done) { invalid = true; continue }
        if (data === '[DONE]') {
          toolNameMapper.assertComplete()
          done = true
          continue
        }
        let event
        try {
          event = JSON.parse(data)
        } catch {
          invalid = true
          continue
        }
        if (event.error) throw Error(`official API error: ${JSON.stringify(event.error)}`)
        // 入站工具名还原为内部点号名（未知名称立即抛出阻断）
        toolNameMapper.remap(event)
        if (event.choices?.some(choice => ['stop', 'tool_calls', 'length'].includes(choice.finish_reason))) {
          terminal = true
          toolNameMapper.assertComplete()
        }
        if (event.usage != null) { usage = event.usage; usages++ }
        mappedLines.push(`data: ${JSON.stringify(event)}\n\n`)
      }
    }
    // Finish evidence is emitted only at verified stream EOF, never on H01 completion.
    const reader = response.body.getReader()
    const encoder = new TextEncoder()
    const flushMapped = () => {
      if (mappedLines.length === 0) return null
      const chunk = encoder.encode(mappedLines.join(''))
      mappedLines.length = 0
      return chunk
    }
    const stream = new ReadableStream({
      async pull(controller) {
        try {
          let eof = false
          while (!eof) {
            const next = await reader.read()
            eof = next.done
            if (eof) break
            bytes += next.value.byteLength
            if (bytes > MAX_RESPONSE_BYTES) throw Error('official response byte limit')
            consume(decoder.decode(next.value, { stream: true }))
            if (done) {
              // Native adapter returns at DONE. Withhold the final [DONE] frame until EOF
              // validation/settlement so that parser cancellation cannot bypass evidence.
            } else {
              const flushed = flushMapped()
              if (flushed) {
                controller.enqueue(flushed)
                return
              }
            }
          }
          consume(decoder.decode() + '\n')
          toolNameMapper.assertComplete()
          const validUsage = Number.isInteger(usage?.prompt_tokens) && usage.prompt_tokens >= 0 && usage.prompt_tokens <= maxPromptTokens && Number.isInteger(usage?.completion_tokens) && usage.completion_tokens >= 0 && usage.completion_tokens <= maxOutputTokens
          if (done && usages === 1 && !invalid && validUsage) {
            const result = await rpc('settle', { reservationId, usage })
            if (terminal && result?.settled !== false) {
              await rpc('complete', { reservationId })
              finished = true
            }
          }
          await failed()
          const finalMapped = flushMapped()
          if (finalMapped) controller.enqueue(finalMapped)
          if (done) controller.enqueue(encoder.encode('data: [DONE]\n\n'))
          controller.close()
        } catch (error) {
          await failed()
          await reader.cancel().catch(() => {})
          controller.error(error)
        }
      },
      async cancel(reason) {
        await failed()
        await reader.cancel(reason)
      },
    })
    return new Response(stream, { status: response.status, statusText: response.statusText, headers: response.headers })
  }
}

if (process.env.STUDYPILOT_OFFICIAL_TRANSPORT === '1') {
  const customProvider = process.env.STUDYPILOT_OFFICIAL_CUSTOM_PROVIDER === '1'
  const target = process.env.STUDYPILOT_OFFICIAL_TEST_TARGET || process.env.STUDYPILOT_OFFICIAL_ENDPOINT || 'https://api.deepseek.com/chat/completions'
  const url = new URL(target)
  const isHttpsCustom = customProvider && url.protocol === 'https:' && Boolean(url.hostname) && !url.search && !url.username && !url.password
  const isLoopback = url.protocol === 'http:' && ['127.0.0.1', '[::1]'].includes(url.hostname) && url.pathname === '/chat/completions' && !url.search && !url.username && !url.password
  if (target !== 'https://api.deepseek.com/chat/completions' && !isHttpsCustom && !isLoopback) throw Error('invalid offline wire target')
  const allowedModel = process.env.STUDYPILOT_OFFICIAL_MODEL || 'deepseek-flash'
  const maxOutputTokens = Number(process.env.STUDYPILOT_OFFICIAL_MAX_TOKENS || 2048)
  const allowThinking = Boolean(process.env.STUDYPILOT_OFFICIAL_REASONING_EFFORT && process.env.STUDYPILOT_OFFICIAL_REASONING_EFFORT !== 'off')
  globalThis.fetch = createGuardedFetch({
    endpoint: target,
    sessionId: process.env.STUDYPILOT_OFFICIAL_SESSION,
    apiKey: process.env.STUDYPILOT_DEEPSEEK_KEY,
    rpc: budgetRpc,
    fetchImpl: globalThis.fetch.bind(globalThis),
    timeoutMs: customProvider ? 120_000 : 30_000,
    allowCompaction: true,
    allowTaskPreview: process.env.STUDYPILOT_OFFICIAL_TASK_PREVIEW === '1',
    allowedModel,
    maxOutputTokens: Number.isInteger(maxOutputTokens) && maxOutputTokens > 0 ? maxOutputTokens : 2048,
    allowThinking,
    maxBodyBytes: customProvider ? 256_000 : MAX_BODY_BYTES,
    maxPromptTokens: customProvider ? 2_000_000 : 256_000,
    logErrors: true,
    normalizeCustomOpenAi: customProvider && !target.startsWith('https://api.deepseek.com'),
  })
}
