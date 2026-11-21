/**
 * M1-Z1 worker stdio bridge driver (ZCode Owner; offline evidence/test scaffolding).
 *
 * Mounted into the m1z1 worker profile only. It owns NO AgentHandle and NO
 * control logic: every operation is forwarded verbatim to the accepted StudyPilot
 * control plugin (`ctx.studyPilotControl`, DeepSeek fixed commit afb8b62), and
 * every projected event is streamed to stdout as one NDJSON message for the
 * Python management plane.
 *
 * Protocol (NDJSON, one JSON document per line):
 *   in:  {"type":"op","requestId":"req-…","op":"create|resume|prompt|cancel|
 *         steer|respond|close|waitForTurn|shutdown","params":{…}}
 *   out: {"type":"ready", …version info…}
 *   out: {"type":"event","sessionId":"…","event":{…H01 envelope…}}
 *   out: {"type":"response","requestId":"…","ok":true,"result":{…}}
 *      | {"type":"response","requestId":"…","ok":false,"error":{"code":"…","message":"…"}}
 *
 * Process lifetime: stdin stays open while the Python parent lives; a shutdown
 * op or stdin EOF ends the worker through the launcher's bounded exit.
 */

import { randomUUID } from 'node:crypto'
import { acceptBudgetResponse } from './official_transport.mjs'

const DRIVER_NAME = 'studypilot-m1z1-worker-driver'

export const name = DRIVER_NAME
export const inject = ['studyPilotControl', 'systemPrompt', 'tools', 'agents']

// Conservative headroom below the unchanged 48KB transport cap. Native message
// JSON includes source/identity framing, so this deliberately overestimates the
// wire history. The extra 16KB accommodates summary instructions and tool framing.
const COMPACTION_TRIGGER_BYTES = 32_000

export function registerCompactionBudgetPolicy(ctx) {
  ctx.on('agent/pre-step', async ({ agent, messages, signal }, next) => {
    signal.throwIfAborted()
    const header = agent.session.requestHeader()
    if (header !== undefined) {
      const bytes = Buffer.byteLength(JSON.stringify({
        header, messages: [...agent.session.deriveMessages(), ...messages],
      }), 'utf8')
      if (bytes >= COMPACTION_TRIGGER_BYTES) {
        const compaction = ctx.get('compaction')
        if (compaction === undefined) throw Error('native compaction unavailable at transport pressure')
        // This is local transport pressure, not a claimed provider rejection.
        // Reuse the native balanced overflow range and its durable transaction.
        await compaction.compactIfNeeded(agent, 'context-overflow', signal)
        signal.throwIfAborted()
      }
    }
    return next()
  })
}

export function registerRuntimeContext(ctx, config) {
  const { transport, provider, model } = config
  if (!((transport === 'official' || transport === 'fake-wire') && provider === 'deepseek-official' && model === 'deepseek-flash')
    && !(transport === 'offline-mock' && provider === 'mock' && model === 'mock-m1')) throw Error('invalid trusted runtime context')
  const detail = transport === 'fake-wire'
    ? '本次为 loopback Fake Wire 工程测试，不是真实模型响应，不能据此证明模型能力。'
    : transport === 'official' ? '本次装配固定官方接口 https://api.deepseek.com；装配配置不等于已经调用成功，实际请求状态由服务端核验。'
      : '本次为固定离线 Mock，不是真实模型响应。'

  const businessSource = config?.businessSource || process.env.STUDYPILOT_BUSINESS_SOURCE || 'synthetic-fixture'
  if (!['java-real', 'synthetic-fixture'].includes(businessSource)) {
    throw Error(`invalid or missing businessSource: ${businessSource}`)
  }

  const bizDetail = businessSource === 'java-real'
    ? '业务工具数据为真实 Java 后端只读数据（经由受限 RPC 访问 http://127.0.0.1:8081），与模型来源分别说明。'
    : '业务工具数据为合成只读数据，与模型来源分别说明。'
  ctx.systemPrompt.section({
    name: 'studypilot:runtime-source', order: 1100, interpolate: false,
    text: `可信运行配置：transport=${transport}，provider=${provider}，model=${model}。${detail}${bizDetail}`,
  })
}

function emit(obj) {
  process.stdout.write(`${JSON.stringify(obj)}\n`)
}

function errorPayload(error) {
  const code = typeof error?.code === 'string' && error.code.length > 0 ? error.code : 'UPSTREAM_FAILED'
  const message = error instanceof Error ? error.message : String(error)
  return { code, message: message.slice(0, 1000) }
}

/**
 * M2-Z2: Handles stdio business RPC to Python management plane.
 * Exposes studyPilotBusiness service to Cordis context.
 */
export function createBusinessRpcHandler(emitFn, { timeoutMs = 15_000, businessSource = 'java-real' } = {}) {
  const pending = new Map() // requestId -> { resolve, reject, timer }
  const MAX_PENDING = 64

  function acceptBusinessResponse(msg) {
    if (msg?.type !== 'business_response') return false
    const entry = pending.get(msg.requestId)
    if (entry) {
      pending.delete(msg.requestId)
      clearTimeout(entry.timer)
      if (msg.ok) {
        entry.resolve(msg.result)
      } else {
        const errObj = msg.error ?? {}
        const code = errObj.code || 'BUSINESS_FAILED'
        const message = errObj.message || 'business rpc failed'
        entry.reject(Object.assign(new Error(message), { code }))
      }
    }
    return true
  }

  function dispose() {
    for (const [, entry] of pending.entries()) {
      clearTimeout(entry.timer)
      entry.reject(Object.assign(new Error('business rpc disposed'), { code: 'DISPOSED' }))
    }
    pending.clear()
  }

  const service = {
    isRealBusiness: businessSource === 'java-real',
    businessSource,
    invoke(toolName, args = {}) {
      if (typeof toolName !== 'string' || !toolName) {
        return Promise.reject(Object.assign(new Error('toolName must be a non-empty string'), { code: 'INVALID_ARGUMENT' }))
      }
      if (typeof args !== 'object' || args === null || Array.isArray(args)) {
        return Promise.reject(Object.assign(new Error('arguments must be an object'), { code: 'INVALID_ARGUMENT' }))
      }
      if (pending.size >= MAX_PENDING) {
        return Promise.reject(Object.assign(new Error('too many pending business rpc requests'), { code: 'QUEUE_FULL' }))
      }

      return new Promise((resolve, reject) => {
        const requestId = `breq-${randomUUID()}`
        const timer = setTimeout(() => {
          if (pending.delete(requestId)) {
            reject(Object.assign(new Error(`business rpc for ${toolName} timed out after ${timeoutMs}ms`), { code: 'TIMEOUT' }))
          }
        }, timeoutMs)
        if (typeof timer?.unref === 'function') timer.unref()

        pending.set(requestId, { resolve, reject, timer })
        emitFn({
          type: 'business_request',
          requestId,
          toolName,
          arguments: args,
        })
      })
    },
  }

  return { service, acceptBusinessResponse, dispose }
}

/** Forward one op to the control service; never fabricates a success. */
async function runOp(control, op, params) {
  switch (op) {
    case 'create':
      return control.create({
        sessionId: params.sessionId,
        configVersion: params.configVersion,
        provider: params.provider,
        model: params.model,
        maxTokens: params.maxTokens,
        ...(params.clientContext === undefined ? {} : { clientContext: params.clientContext }),
      })
    case 'resume':
      return control.resume({
        sessionId: params.sessionId,
        configVersion: params.configVersion,
        provider: params.provider,
        model: params.model,
        maxTokens: params.maxTokens,
        ...(params.clientContext === undefined ? {} : { clientContext: params.clientContext }),
      })
    case 'prompt':
      return control.prompt({
        sessionId: params.sessionId,
        messageId: params.messageId,
        content: params.content,
        ...(params.clientContext === undefined ? {} : { clientContext: params.clientContext }),
      })
    case 'cancel':
      return control.cancel({ sessionId: params.sessionId })
    case 'steer':
      return control.steer({ sessionId: params.sessionId, content: params.content,
        ...(params.clientContext === undefined ? {} : { clientContext: params.clientContext }),
      })
    case 'respond':
      return control.respond(params)
    case 'close':
      return control.close({ sessionId: params.sessionId })
    case 'waitForTurn':
      return control.waitForTurn(params.sessionId, params.turnId)
    case 'ping':
      return { status: 'ACCEPTED', pong: true }
    default:
      throw Object.assign(new Error(`unknown worker op: ${op}`), { code: 'INVALID_REQUEST' })
  }
}

/**
 * Accumulating line buffer for chunked NDJSON input.
 * Handles split chunks across lines, multiple lines per chunk, trailing fragments,
 * empty lines, and enforces a bounded buffer size (maxBytes) to prevent OOM.
 */
export function createLineBuffer(onLine, { maxBytes = 1024 * 1024, onLog } = {}) {
  let buffer = ''
  return {
    push(chunk) {
      buffer += chunk
      if (buffer.length > maxBytes) {
        onLog?.({
          type: 'log',
          level: 'error',
          message: `stdin line exceeded maximum allowed length (${maxBytes} bytes); buffer dropped`,
        })
        buffer = ''
        return
      }
      let idx
      while ((idx = buffer.indexOf('\n')) !== -1) {
        const line = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 1)
        onLine(line)
      }
    },
    end() {
      const rest = buffer.trim()
      if (rest.length > 0) {
        onLine(rest)
      }
      buffer = ''
    },
    get bufferedLength() {
      return buffer.length
    },
  }
}

function registerTaskActionPreview(ctx, business) {
  ctx.tools.register({
    name: 'learning.task.update',
    description: '预览学习任务状态变更。用户必须在页面确认卡作出决定，聊天回复“好的”不会确认变更。预览结果不能当作任务已更新。',
    parameters: {
      type: 'object', additionalProperties: false,
      properties: {
        taskId: { type: 'string' },
        expectedVersion: { type: 'integer' },
        status: { type: 'string' },
        scheduledDate: { type: 'string' },
        reason: { type: 'string' },
        actualMinutes: { type: 'integer' },
      },
      required: ['taskId', 'expectedVersion', 'status'],
    },
    output: {
      schema: {},
      render: (_args, result) => [{ type: 'text', text: JSON.stringify(result) }],
    },
    async execute(args, exec) {
      if (!exec.agent || !ctx.agents.roots().includes(exec.agent)) {
        throw Error('任务操作只允许主会话预览')
      }
      const clean = {
        taskId: args.taskId,
        expectedVersion: args.expectedVersion,
        status: args.status,
      }
      if (typeof args.scheduledDate === 'string' && args.scheduledDate.length > 0) clean.scheduledDate = args.scheduledDate
      if (typeof args.reason === 'string' && args.reason.length > 0) clean.reason = args.reason
      if (Number.isInteger(args.actualMinutes)) clean.actualMinutes = args.actualMinutes
      return business.invoke('learning.task.update', clean)
    },
  })
}

async function main(ctx, config = {}) {
  const control = ctx.studyPilotControl
  if (control === undefined) {
    emit({ type: 'fatal', error: { code: 'UPSTREAM_FAILED', message: 'ctx.studyPilotControl is not available' } })
    ctx.get('appExit')?.(3)
    return
  }

  // M2-Z2: 提供 studyPilotBusiness 服务供领域插件调用，非阻塞转发业务 RPC
  const isReal = config.businessSource === 'java-real' || (config.businessSource !== 'synthetic-fixture' && (config.transport === 'official' || config.transport === 'fake-wire'))
  const businessSource = isReal ? 'java-real' : 'synthetic-fixture'
  const businessRpc = createBusinessRpcHandler(emit, { timeoutMs: 15_000, businessSource })
  if (ctx.reflect?.provide) {
    ctx.reflect.provide('studyPilotBusiness', businessRpc.service)
  } else {
    ctx.studyPilotBusiness = businessRpc.service
  }

  const fixturePreview = config.taskActionFixture === true && config.transport === 'offline-mock'
  const officialPreview = config.officialTaskPreview === true && ['official', 'fake-wire'].includes(config.transport)
  if (isReal && (fixturePreview || officialPreview)) {
    registerTaskActionPreview(ctx, businessRpc.service)
  }

  const listening = new Set()
  const ensureListen = (sessionId) => {
    if (listening.has(sessionId)) return
    listening.add(sessionId)
    control.listen(sessionId, (event) => {
      emit({ type: 'event', sessionId, event })
    })
  }

  const ready = ctx.get('appReady')
  let shuttingDown = false

  const onLine = (line) => {
    const text = line.trim()
    if (text.length === 0) return
    let req
    try {
      req = JSON.parse(text)
    } catch {
      emit({ type: 'log', level: 'warn', message: 'dropping non-JSON stdin line' })
      return
    }
    if (acceptBudgetResponse(req)) return
    if (businessRpc.acceptBusinessResponse(req)) return
    if (req.type !== 'op') return
    if (req.op === 'shutdown') {
      shuttingDown = true
      emit({ type: 'response', requestId: req.requestId, ok: true, result: { status: 'ACCEPTED' } })
      ctx.get('appExit')?.(0)
      return
    }
    void (async () => {
      try {
        const result = await runOp(control, req.op, req.params ?? {})
        if (req.op === 'create' || req.op === 'resume' || req.op === 'prompt') {
          ensureListen(req.params.sessionId)
        }
        // create/resume 之后回放已持久化 backlog：live listen 可能晚于投影早期事件
        // （如 SESSION_OPENED）；Python 端按 eventId 去重，重放不会产生重复。
        if (req.op === 'create' || req.op === 'resume') {
          try {
            for (const event of control.eventsSince(req.params.sessionId, 0)) {
              emit({ type: 'event', sessionId: req.params.sessionId, event })
            }
          } catch (backlogError) {
            emit({ type: 'log', level: 'warn', message: `backlog replay failed: ${String(backlogError)}` })
          }
        }
        emit({ type: 'response', requestId: req.requestId, ok: true, result })
      } catch (error) {
        emit({ type: 'response', requestId: req.requestId, ok: false, error: errorPayload(error) })
      }
    })()
  }

  const finish = () => {
    businessRpc.dispose()
    if (!shuttingDown) {
      shuttingDown = true
      ctx.get('appExit')?.(0)
    }
  }
  const lineBuffer = createLineBuffer(onLine, {
    maxBytes: 1024 * 1024,
    onLog: emit,
  })

  process.stdin.setEncoding('utf8')
  process.stdin.on('data', (chunk) => {
    lineBuffer.push(String(chunk))
  })
  process.stdin.on('end', () => {
    lineBuffer.end()
    finish()
  })
  process.stdin.on('error', finish)

  emit({
    type: 'ready',
    driver: DRIVER_NAME,
    harness: { commit: process.env.STUDYPILOT_HARNESS_COMMIT ?? 'unknown' },
    plugin: '@studypilot/m1-control',
    projectionDirectory: control.projectionDirectory,
  })
}

export function apply(ctx, config) {
  registerRuntimeContext(ctx, config)
  if (config.transport === 'official' || config.transport === 'fake-wire') {
    registerCompactionBudgetPolicy(ctx)
  }
  const ready = ctx.get('appReady')
  const start = () => {
    void main(ctx, config)
  }
  if (ready !== undefined) ready.onReady(start)
  else setTimeout(start, 0)
}
