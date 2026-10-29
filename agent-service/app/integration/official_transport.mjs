import { randomUUID } from 'node:crypto'

const pending = new Map()
const MAX_BODY_BYTES = 48_000
const MAX_RESPONSE_BYTES = 2_000_000
const tools = new Set(['roadmap.current.get', 'roadmap.node.get', 'learning.tasks.list', 'assessment.mastery.list'])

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

function validate(input, init, endpoint, sessionId) {
  if (typeof input !== 'string' || input !== endpoint || init?.method !== 'POST') throw Error('official target blocked')
  const headers = new Headers(init.headers)
  if (headers.has('x-deepseek-harness-compact')) throw Error('auxiliary compaction blocked')
  const sid = headers.get('x-deepseek-harness-session-id')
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
        if (call.type !== 'function' || typeof call.id !== 'string' || !tools.has(call.function.name) || typeof call.function.arguments !== 'string') throw Error('official tool call rejected')
      }
    }
    if (message.tool_call_id !== undefined && typeof message.tool_call_id !== 'string') throw Error('invalid tool result')
  }
  if (body.tools !== undefined) {
    if (!Array.isArray(body.tools) || body.tools.length > 4) throw Error('official tool count bound')
    for (const tool of body.tools) {
      keys(tool, ['type', 'function'])
      keys(tool.function, ['name', 'description', 'parameters'])
      if (tool.type !== 'function' || !tools.has(tool.function.name)) throw Error('official tool rejected')
    }
  }
  if (body.temperature !== undefined && (typeof body.temperature !== 'number' || !Number.isFinite(body.temperature) || body.temperature < 0 || body.temperature > 2)) throw Error('invalid temperature')
  if (body.stop !== undefined && !(typeof body.stop === 'string' || Array.isArray(body.stop) && body.stop.length <= 16 && body.stop.every(s => typeof s === 'string'))) throw Error('invalid stop')
}

export function createGuardedFetch({ endpoint, sessionId, apiKey, rpc, fetchImpl, timeoutMs = 30_000 }) {
  return async (input, init) => {
    validate(input, init, endpoint, sessionId)
    if (!apiKey) throw Error('official key missing')
    init.signal?.throwIfAborted()
    const { reservationId } = await rpc('reserve', {})
    if (!reservationId) throw Error('official reservation missing')
    if (init.signal?.aborted) {
      await rpc('notSent', { reservationId })
      init.signal.throwIfAborted()
    }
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
      response = await fetchImpl(endpoint, { method: 'POST', headers: { authorization: `Bearer ${apiKey}`, 'content-type': 'application/json', accept: 'text/event-stream' }, body: init.body, redirect: 'error', signal })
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
    const consume = text => {
      line += text
      let index
      while ((index = line.indexOf('\n')) >= 0) {
        const current = line.slice(0, index).trim()
        line = line.slice(index + 1)
        if (!current.startsWith('data:')) continue
        const data = current.slice(5).trim()
        if (done) { invalid = true; continue }
        if (data === '[DONE]') { done = true; continue }
        try {
          const event = JSON.parse(data)
          if (event.error) invalid = true
          if (event.choices?.some(choice => ['stop', 'tool_calls', 'length'].includes(choice.finish_reason))) terminal = true
          if (event.usage != null) { usage = event.usage; usages++ }
        } catch { invalid = true }
      }
    }
    // Finish evidence is emitted only at verified stream EOF, never on H01 completion.
    const reader = response.body.getReader()
    const held = []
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
              // Native adapter returns at DONE. Withhold its final chunk until EOF
              // validation/settlement so that parser cancellation cannot bypass evidence.
              held.push(next.value)
            } else {
              controller.enqueue(next.value)
              return
            }
          }
          consume(decoder.decode() + '\n')
          const validUsage = Number.isInteger(usage?.prompt_tokens) && usage.prompt_tokens >= 0 && usage.prompt_tokens <= 64_000 && Number.isInteger(usage?.completion_tokens) && usage.completion_tokens >= 0 && usage.completion_tokens <= 2048
          if (done && usages === 1 && !invalid && validUsage) {
            const result = await rpc('settle', { reservationId, usage })
            if (terminal && result?.settled !== false) {
              await rpc('complete', { reservationId })
              finished = true
            }
          }
          await failed()
          for (const chunk of held) controller.enqueue(chunk)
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
  globalThis.fetch = createGuardedFetch({ endpoint: target, sessionId: process.env.STUDYPILOT_OFFICIAL_SESSION, apiKey: process.env.STUDYPILOT_DEEPSEEK_KEY, rpc: budgetRpc, fetchImpl: globalThis.fetch.bind(globalThis) })
}
