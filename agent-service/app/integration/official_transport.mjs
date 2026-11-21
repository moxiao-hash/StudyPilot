import { randomUUID } from 'node:crypto'

const pending = new Map()
const MAX_BODY_BYTES = 48_000
const MAX_RESPONSE_BYTES = 2_000_000
// Nine reviewed read tools plus native questions and an opt-in governed preview.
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
})
const TOOL_EXTERN_TO_INTERN = Object.freeze(Object.fromEntries(Object.entries(TOOL_INTERN_TO_EXTERN).map(([k, v]) => [v, k])))
const tools = new Set(Object.keys(TOOL_INTERN_TO_EXTERN))

function internToExtern(name) { return TOOL_INTERN_TO_EXTERN[name] ?? name }
function externToIntern(name) { return TOOL_EXTERN_TO_INTERN[name] ?? name }

// 出站：内部点号工具名 → 官方合法下划线名（tools 声明与 assistant 工具调用历史）
function mapOutboundToolNames(body) {
  if (typeof body !== 'string') return body
  let parsed
  try { parsed = JSON.parse(body) } catch { return body }
  if (!parsed || typeof parsed !== 'object') return body
  if (Array.isArray(parsed.tools)) {
    for (const tool of parsed.tools) {
      if (tool?.function && typeof tool.function.name === 'string') tool.function.name = internToExtern(tool.function.name)
    }
  }
  if (Array.isArray(parsed.messages)) {
    for (const message of parsed.messages) {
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

function validate(input, init, endpoint, sessionId, allowCompaction, allowedTools) {
  if (typeof input !== 'string' || input !== endpoint || init?.method !== 'POST') throw Error('official target blocked')
  const headers = new Headers(init.headers)
  const sid = headers.get('x-deepseek-harness-session-id')
  if (headers.has('x-deepseek-harness-compact') && (allowCompaction !== true
    || headers.get('x-deepseek-harness-compact') !== '1' || sid !== sessionId)) {
    throw Error('auxiliary compaction blocked')
  }
  if (sid && sid !== sessionId) throw Error('official session mismatch')
  if (typeof init.body !== 'string' || Buffer.byteLength(init.body, 'utf8') > MAX_BODY_BYTES) throw Error('official full request exceeds byte bound')
  const body = JSON.parse(init.body)
  keys(body, ['model', 'messages', 'stream', 'stream_options', 'thinking', 'max_tokens', 'tools', 'temperature', 'stop'])
  if (body.model !== 'deepseek-flash' || body.stream !== true || !Number.isInteger(body.max_tokens) || body.max_tokens < 1 || body.max_tokens > 2048) throw Error('official model/output bound rejected')
  keys(body.stream_options, ['include_usage'])
  if (body.stream_options.include_usage !== true) throw Error('official usage required')
  keys(body.thinking, ['type'])
  if (body.thinking.type !== 'disabled') throw Error('official thinking must be disabled')
  if (!Array.isArray(body.messages) || body.messages.length < 1 || body.messages.length > 64) throw Error('official message count bound')
  let totalCalls = 0
  for (const message of body.messages) {
    keys(message, ['role', 'content', 'tool_calls', 'tool_call_id'])
    if (!['system', 'user', 'assistant', 'tool'].includes(message.role) || typeof message.content !== 'string') throw Error('official text-only history required')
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

export function createGuardedFetch({ endpoint, sessionId, apiKey, rpc, fetchImpl, timeoutMs = 30_000, allowCompaction = false, allowTaskPreview = false }) {
  const allowedTools = new Set(tools)
  if (!allowTaskPreview) allowedTools.delete('learning.task.update')
  return async (input, init) => {
    validate(input, init, endpoint, sessionId, allowCompaction, allowedTools)
    if (!apiKey) throw Error('official key missing')
    init.signal?.throwIfAborted()
    const { reservationId } = await rpc('reserve', {})
    if (!reservationId) throw Error('official reservation missing')
    if (init.signal?.aborted) {
      await rpc('notSent', { reservationId })
      init.signal.throwIfAborted()
    }
    // 出站：内部点号工具名 → 官方合法下划线名（声明与 assistant 历史一致）
    const outboundBody = mapOutboundToolNames(init.body)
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
      // Only server launch facts supply endpoint/key/session; no model headers leave.
      response = await fetchImpl(endpoint, { method: 'POST', headers: { authorization: `Bearer ${apiKey}`, 'content-type': 'application/json', accept: 'text/event-stream' }, body: outboundBody, redirect: 'error', signal })
      await rpc('response', { reservationId, httpStatus: response.status })
      if (response.status >= 300 && response.status < 400) throw Error('official redirect blocked')
      if (!response.ok || !response.body) {
        await failed()
        return response
      }
    } catch (error) {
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
          const validUsage = Number.isInteger(usage?.prompt_tokens) && usage.prompt_tokens >= 0 && usage.prompt_tokens <= 64_000 && Number.isInteger(usage?.completion_tokens) && usage.completion_tokens >= 0 && usage.completion_tokens <= 2048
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
  const target = process.env.STUDYPILOT_OFFICIAL_TEST_TARGET || 'https://api.deepseek.com/chat/completions'
  const url = new URL(target)
  if (target !== 'https://api.deepseek.com/chat/completions' && !(url.protocol === 'http:' && ['127.0.0.1', '[::1]'].includes(url.hostname) && url.pathname === '/chat/completions' && !url.search && !url.username && !url.password)) throw Error('invalid offline wire target')
  globalThis.fetch = createGuardedFetch({ endpoint: target, sessionId: process.env.STUDYPILOT_OFFICIAL_SESSION, apiKey: process.env.STUDYPILOT_DEEPSEEK_KEY, rpc: budgetRpc, fetchImpl: globalThis.fetch.bind(globalThis), allowCompaction: true, allowTaskPreview: process.env.STUDYPILOT_OFFICIAL_TASK_PREVIEW === '1' })
}
