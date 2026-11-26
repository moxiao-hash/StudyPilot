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
// Custom OpenAI-compatible providers allow up to 256KB request payloads
// (`official_transport.mjs` `maxBodyBytes`). Leave 64KB headroom so Turn 2+ with
// M5 tool schemas (~41KB baseline) does not force premature compaction.
const CUSTOM_PROVIDER_COMPACTION_TRIGGER_BYTES = 192_000

export function registerCompactionBudgetPolicy(ctx, config = {}) {
  const triggerBytes = config?.customProvider === true
    ? CUSTOM_PROVIDER_COMPACTION_TRIGGER_BYTES
    : COMPACTION_TRIGGER_BYTES
  ctx.on('agent/pre-step', async ({ agent, messages, signal }, next) => {
    signal.throwIfAborted()
    const header = agent.session.requestHeader()
    if (header !== undefined) {
      const bytes = Buffer.byteLength(JSON.stringify({
        header, messages: [...agent.session.deriveMessages(), ...messages],
      }), 'utf8')
      if (bytes >= triggerBytes) {
        const compaction = ctx.get('compaction')
        if (compaction === undefined) throw Error('native compaction unavailable at transport pressure')
        // This is local transport pressure, not a claimed provider rejection.
        // Reuse the native balanced overflow range and its durable transaction.
        try {
          await compaction.compactIfNeeded(agent, 'context-overflow', signal)
        } catch (error) {
          signal.throwIfAborted()
          emit({
            type: 'log',
            level: 'warn',
            message: `transport pre-step compaction failed: ${error instanceof Error ? error.message : String(error)}; continuing the turn`,
          })
        }
        signal.throwIfAborted()
      }
    }
    return next()
  })
}

export function registerRuntimeContext(ctx, config) {
  const { transport, provider, model } = config
  const isFixedOfficial = (transport === 'official' || transport === 'fake-wire') && provider === 'deepseek-official' && model === 'deepseek-flash'
  const isCustomOfficial = transport === 'official' && provider === 'deepseek-official'
    && config.customProvider === true && typeof model === 'string' && model.trim().length > 0 && model.length <= 160
  const isOfflineMock = transport === 'offline-mock' && provider === 'mock' && model === 'mock-m1'
  if (!isFixedOfficial && !isCustomOfficial && !isOfflineMock) throw Error('invalid trusted runtime context')
  const endpointText = typeof config.endpoint === 'string' && config.endpoint.startsWith('https://')
    ? config.endpoint
    : 'https://api.deepseek.com'
  const detail = transport === 'fake-wire'
    ? '本次为 loopback Fake Wire 工程测试，不是真实模型响应，不能据此证明模型能力。'
    : transport === 'official'
      ? (isCustomOfficial
          ? `本次装配已配置模型接口 ${endpointText}（模型 ${model}）；实际请求状态由服务端核验。`
          : '本次装配固定官方接口 https://api.deepseek.com；装配配置不等于已经调用成功，实际请求状态由服务端核验。')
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

function registerCrudTool(ctx, business, { name, description, properties = {}, required = [] }) {
  const allowedKeys = Object.keys(properties)
  ctx.tools.register({
    name,
    description,
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties,
      ...(required.length > 0 ? { required } : {}),
    },
    output: {
      schema: {},
      render: (_args, result) => [{ type: 'text', text: JSON.stringify(result) }],
    },
    async execute(args, exec) {
      if (!exec.agent || !ctx.agents.roots().includes(exec.agent)) {
        throw Error('业务工具只允许主会话调用')
      }
      const clean = {}
      if (args && typeof args === 'object') {
        for (const key of allowedKeys) {
          const val = args[key]
          if (val !== undefined && val !== null && val !== '') {
            clean[key] = val
          }
        }
      }
      return business.invoke(name, clean)
    },
  })
}

function registerTaskActionPreview(ctx, business) {
  ctx.systemPrompt?.section?.({
    name: 'studypilot:m4-governed-task-preview',
    order: 1150,
    interpolate: false,
    text: [
      'M5 全站业务增删改查（CRUD）高权限与通俗化（说人话）审批准则已启用：',
      '1. 【查（Read / Navigate）与增（Create / Add / Import / Generate）—— 免审批直通】：',
      '   - 凡是用户要求查询信息、跳转页面、新建学习目标（learning.goal.create）、新建/激活学习计划（learning.plan.create / learning.plan.confirm）、添加学习任务（learning.task.create）、报名开启学习路线（roadmap.enroll）、生成测验（assessment.node_quiz.generate / assessment.node_quiz.retry / assessment.task_quiz.generate）、创建错题复盘（assessment.wrong_question_review.create）、导入文本或网页学习资料（materials.text.import / materials.web.import）、登记工作区（workspaces.register）、标记通知已读（notifications.mark_read）、新增自动化规则（automation.rule.create），直接调用对应工具立即完成，无需事先征求用户确认或审批！',
      '2. 【改（Update / Modify）与删（Delete / Remove）—— 弹出人话确认卡由用户批准】：',
      '   - 凡是用户要求修改或删除已有内容（如修改/删除学习目标、学习计划、学习任务、学习资料、错题记录、学习偏好设置、自动化规则、工作区，或升级学习路线、重排学习日程），先通过对应的 list/get 工具查出目标项的真实 id，然后直接调用对应的 *.update 或 *.delete 工具发起审批确认卡片。',
      '   - 调用 *.update 或 *.delete 后，系统会自动在聊天窗口弹出通俗中文确认卡（显示「确认修改」或「确认删除」按钮）。',
      '3. 【全程说人话铁律】：',
      '   - 与用户交流或提示用户确认卡片时，必须使用自然、通俗的中文业务表达（如“我已为你准备好修改《复习 Spring Boot》任务的确认卡片，请点击卡片上的【确认修改】即可生效”）；',
      '   - 严禁向用户索要或提及任何代码层面的概念（如 UUID、taskId、expectedVersion、版本号、乐观锁、枚举值 COMPLETED/DEFERRED 等）。',
    ].join('\n'),
  })

  const specs = [
    // ---------------- 扩展「查」工具（免审批直通） ----------------
    {
      name: 'learning.goals.list',
      description: '列出当前用户的全部学习目标（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'learning.plans.list',
      description: '列出当前用户的全部学习计划（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'learning.plan.get',
      description: '按 planId 查询单个学习计划详情（免审批直接读取）。',
      properties: { planId: { type: 'string', description: '学习计划 ID' } },
      required: ['planId'],
    },
    {
      name: 'roadmap.stage.get',
      description: '按 stageId 查询学习路线阶段详情（免审批直接读取）。',
      properties: { stageId: { type: 'string', description: '路线阶段 ID' } },
      required: ['stageId'],
    },
    {
      name: 'roadmap.module.get',
      description: '按 moduleId 查询学习路线模块详情（免审批直接读取）。',
      properties: { moduleId: { type: 'string', description: '路线模块 ID' } },
      required: ['moduleId'],
    },
    {
      name: 'assessment.wrong_questions.list',
      description: '分页查询错题集中的具体错题列表（免审批直接读取）。',
      properties: {
        status: { type: 'string', enum: ['ACTIVE', 'MASTERED'], description: '错题状态：ACTIVE（待攻克）或 MASTERED（已掌握）' },
        chapterKey: { type: 'string', description: '可选章节标识过滤' },
        page: { type: 'integer', description: '页码（从 0 开始）' },
        size: { type: 'integer', description: '每页条数（1~50）' },
      },
    },
    {
      name: 'assessment.node_quiz_status.get',
      description: '查询指定路线节点的测验生成状态与最近测验 ID（免审批直接读取）。',
      properties: { nodeId: { type: 'string', description: '路线节点 ID' } },
      required: ['nodeId'],
    },
    {
      name: 'assessment.quiz.get',
      description: '按 quizId 读取测验试卷题目详情（免审批直接读取）。',
      properties: { quizId: { type: 'string', description: '测验 ID' } },
      required: ['quizId'],
    },
    {
      name: 'materials.list',
      description: '列出当前用户的全部学习资料与笔记（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'materials.get',
      description: '按 materialId 查看单篇学习资料详情与 AI 摘要（免审批直接读取）。',
      properties: { materialId: { type: 'string', description: '学习资料 ID' } },
      required: ['materialId'],
    },
    {
      name: 'automation.settings.get',
      description: '读取全局主动学习自动化开关状态（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'automation.rules.list',
      description: '列出当前用户的全部主动自动化学习规则（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'workspaces.list',
      description: '列出当前用户已登记的本地代码工作区（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'notifications.list',
      description: '列出当前用户的系统通知列表（免审批直接读取）。',
      properties: {},
    },
    {
      name: 'navigation.resolve',
      description: '跳转到项目内指定功能页面（免审批直通）。支持 routeKey：DASHBOARD、ROADMAP、TODAY、LEARNING_GOALS、LEARNING_PLANS、MATERIALS、WRONG_QUESTIONS、MASTERY、WORKSPACE_ARTIFACTS、NOTIFICATIONS、LEARNING_SETTINGS、AI_SETTINGS、AGENT_ACTIVITY、ASSISTANT_HEALTH。',
      properties: {
        routeKey: { type: 'string', description: '目标页面路由标识，如 TODAY、ROADMAP、MATERIALS 等' },
        params: { type: 'object', description: '可选路由参数对象' },
      },
      required: ['routeKey'],
    },

    // ---------------- 全站「增」工具（免审批直通落库） ----------------
    {
      name: 'learning.goal.create',
      description: '直接新建一个学习目标（免审批立即生效）。',
      properties: {
        title: { type: 'string', description: '学习目标名称，例如“掌握 Spring Cloud 微服务”' },
        targetDate: { type: 'string', description: '目标完成日期（YYYY-MM-DD，晚于今天；不传则默认一个月后）' },
        weeklyStudyHours: { type: 'integer', description: '每周计划投入学习小时数（1~40，默认 8）' },
      },
      required: ['title'],
    },
    {
      name: 'learning.plan.create',
      description: '直接新建并激活一个学习计划（免审批立即生效）。若未指定 goalId，系统会自动关联当前活跃学习目标。',
      properties: {
        goalId: { type: 'string', description: '可选关联的学习目标 ID' },
        title: { type: 'string', description: '学习计划标题' },
        startDate: { type: 'string', description: '计划开始日期（YYYY-MM-DD，默认今天）' },
        endDate: { type: 'string', description: '计划结束日期（YYYY-MM-DD，默认两周后）' },
      },
      required: ['title'],
    },
    {
      name: 'learning.plan.confirm',
      description: '直接激活并确认一个草稿学习计划（免审批立即生效）。',
      properties: {
        planId: { type: 'string', description: '学习计划 ID' },
      },
      required: ['planId'],
    },
    {
      name: 'learning.task.create',
      description: '直接向学习计划中添加一个新学习任务（免审批立即生效）。若未传 planId，系统会自动关联当前已生效的学习计划。',
      properties: {
        planId: { type: 'string', description: '可选所属学习计划 ID' },
        title: { type: 'string', description: '学习任务名称' },
        scheduledDate: { type: 'string', description: '计划执行日期（YYYY-MM-DD，默认今天）' },
        estimatedMinutes: { type: 'integer', description: '预估学习分钟数（5~480，默认 30）' },
        knowledgePoint: { type: 'string', description: '可选关联知识点名称' },
      },
      required: ['title'],
    },
    {
      name: 'roadmap.enroll',
      description: '直接为用户报名开启学习路线（免审批立即生效）。默认开启 Java+AI 学习路线（studypilot-java-ai V2）。',
      properties: {
        roadmapCode: { type: 'string', description: '路线编码，默认 studypilot-java-ai' },
        templateVersion: { type: 'integer', description: '路线模板版本，默认 2' },
      },
    },
    {
      name: 'assessment.node_quiz.generate',
      description: '直接为指定学习路线节点生成五题 AI 实时测验（免审批立即触发生成）。',
      properties: {
        nodeId: { type: 'string', description: '路线节点 ID' },
      },
      required: ['nodeId'],
    },
    {
      name: 'assessment.node_quiz.retry',
      description: '直接为指定学习路线节点重新生成一套全新的五题 AI 实时测验（免审批立即触发）。',
      properties: {
        nodeId: { type: 'string', description: '路线节点 ID' },
      },
      required: ['nodeId'],
    },
    {
      name: 'assessment.task_quiz.generate',
      description: '直接为指定学习任务实时生成一套五题 AI 测验（免审批立即生成并返回 quizId）。',
      properties: {
        taskId: { type: 'string', description: '学习任务 ID' },
      },
      required: ['taskId'],
    },
    {
      name: 'assessment.wrong_question_review.create',
      description: '直接创建一批错题重做复习测验（免审批立即生效）。',
      properties: {
        chapterKey: { type: 'string', description: '可选指定章节标识；不传则从全部待攻克错题中抽取' },
      },
    },
    {
      name: 'materials.text.import',
      description: '直接导入一篇文本学习资料或个人笔记（免审批立即保存并触发 AI 分析）。',
      properties: {
        title: { type: 'string', description: '资料或笔记标题' },
        content: { type: 'string', description: '资料正文内容' },
        category: { type: 'string', enum: ['LEARNING_MATERIAL', 'PERSONAL_NOTE', 'SYLLABUS', 'REFERENCE'], description: '资料分类，默认 PERSONAL_NOTE 或 LEARNING_MATERIAL' },
        privacyLevel: { type: 'string', enum: ['NORMAL', 'SENSITIVE', 'LOCAL_ONLY'], description: '隐私级别，默认 NORMAL' },
      },
      required: ['title', 'content'],
    },
    {
      name: 'materials.web.import',
      description: '直接通过网址导入网页学习资料（免审批立即保存并触发抓取分析）。',
      properties: {
        title: { type: 'string', description: '网页资料标题' },
        sourceUrl: { type: 'string', description: '公开 HTTP/HTTPS 网页地址' },
        category: { type: 'string', enum: ['LEARNING_MATERIAL', 'PERSONAL_NOTE', 'SYLLABUS', 'REFERENCE'], description: '资料分类，默认 LEARNING_MATERIAL' },
        privacyLevel: { type: 'string', enum: ['NORMAL', 'SENSITIVE', 'LOCAL_ONLY'], description: '隐私级别，默认 NORMAL' },
      },
      required: ['title', 'sourceUrl'],
    },
    {
      name: 'workspaces.register',
      description: '直接登记一个本地代码工作区目录（免审批立即生效）。',
      properties: {
        name: { type: 'string', description: '工作区显示名称' },
        rootPath: { type: 'string', description: '本地工作区绝对路径' },
      },
      required: ['name', 'rootPath'],
    },
    {
      name: 'notifications.mark_read',
      description: '直接将通知标记为已读（免审批立即生效）。传 notificationId="ALL" 可一键将全部通知标记为已读。',
      properties: {
        notificationId: { type: 'string', description: '通知 ID，或传 "ALL" 标记全部通知已读' },
      },
      required: ['notificationId'],
    },
    {
      name: 'automation.rule.create',
      description: '直接新建一条主动学习自动化规则（免审批立即生效）。',
      properties: {
        type: {
          type: 'string',
          enum: ['AUTHORIZED_PLAN_ADJUSTMENT', 'OVERDUE_NODE_ROLLOVER', 'QUIZ_GENERATION_RETRY', 'WEAKNESS_REVIEW_REMINDER', 'ARTIFACT_REVIEW_REMINDER'],
          description: '自动化规则类型',
        },
        localTime: { type: 'string', description: '每日执行时间（HH:mm，如 20:00）' },
        timezone: { type: 'string', description: '时区，默认 Asia/Shanghai' },
        enabled: { type: 'boolean', description: '是否启用，默认 true' },
      },
      required: ['type'],
    },

    // ---------------- 全站「改」工具（弹出人话确认卡审批） ----------------
    {
      name: 'learning.goal.update',
      description: '发起修改学习目标的人话确认卡（支持修改标题、目标完成日期、每周学习小时数）。用户点击【确认修改】后生效。',
      properties: {
        goalId: { type: 'string', description: '要修改的学习目标 ID（先用 learning.goals.list 查询）' },
        title: { type: 'string', description: '新的目标名称（可选）' },
        targetDate: { type: 'string', description: '新的目标完成日期 YYYY-MM-DD（可选）' },
        weeklyStudyHours: { type: 'integer', description: '新的每周学习小时数 1~40（可选）' },
      },
      required: ['goalId'],
    },
    {
      name: 'learning.plan.update',
      description: '发起修改学习计划的人话确认卡（支持修改计划标题、开始日期、结束日期）。用户点击【确认修改】后生效。',
      properties: {
        planId: { type: 'string', description: '要修改的学习计划 ID（先用 learning.plans.list 查询）' },
        title: { type: 'string', description: '新的计划名称（可选）' },
        startDate: { type: 'string', description: '新的开始日期 YYYY-MM-DD（可选）' },
        endDate: { type: 'string', description: '新的结束日期 YYYY-MM-DD（可选）' },
      },
      required: ['planId'],
    },
    {
      name: 'learning.task.update',
      description: '发起修改学习任务的人话确认卡（支持状态打卡 COMPLETED 完成 / DEFERRED 延期 / SKIPPED 跳过，以及修改任务标题、计划日期、预估时长、实际用时、关联知识点）。无需传入版本号，系统自动识别并弹出通俗中文确认卡供用户点击【确认修改】。',
      properties: {
        taskId: { type: 'string', description: '目标学习任务 ID（从 learning.tasks.list 获取）' },
        expectedVersion: { type: 'integer', description: '可选任务版本号（不传则由后端自动对齐最新版本号）' },
        status: { type: 'string', enum: ['COMPLETED', 'DEFERRED', 'SKIPPED', 'TODO'], description: '目标状态：COMPLETED（已完成）、DEFERRED（已延期）、SKIPPED（已跳过）、TODO（待完成）' },
        title: { type: 'string', description: '新的任务标题（可选）' },
        scheduledDate: { type: 'string', description: '新的计划日期 YYYY-MM-DD（延期或改期时填写）' },
        estimatedMinutes: { type: 'integer', description: '新的预估学习分钟数（可选）' },
        actualMinutes: { type: 'integer', description: '实际学习用时分钟数（完成任务时可选）' },
        knowledgePoint: { type: 'string', description: '新的关联知识点名称（可选）' },
        reason: { type: 'string', description: '修改/延期/跳过的备注说明（可选）' },
      },
      required: ['taskId'],
    },
    {
      name: 'roadmap.upgrade',
      description: '发起升级当前学习路线版本的人话确认卡。用户点击【确认修改】后生效。',
      properties: {
        upgradeId: { type: 'string', description: '路线升级标识 ID' },
      },
      required: ['upgradeId'],
    },
    {
      name: 'schedule.refresh',
      description: '发起重新编排学习路线日程的人话确认卡（根据用户当前学习容量重新排定指定日期区间的路线任务）。用户点击【确认修改】后生效。',
      properties: {
        from: { type: 'string', description: '起始日期 YYYY-MM-DD（默认今天）' },
        to: { type: 'string', description: '结束日期 YYYY-MM-DD（默认起止共 7 天）' },
      },
    },
    {
      name: 'materials.update',
      description: '发起修改学习资料信息的人话确认卡（支持修改标题、分类、隐私级别）。用户点击【确认修改】后生效。',
      properties: {
        materialId: { type: 'string', description: '要修改的学习资料 ID（从 materials.list 获取）' },
        title: { type: 'string', description: '新的资料标题（可选）' },
        category: { type: 'string', enum: ['LEARNING_MATERIAL', 'PERSONAL_NOTE', 'SYLLABUS', 'REFERENCE'], description: '新的资料分类（可选）' },
        privacyLevel: { type: 'string', enum: ['NORMAL', 'SENSITIVE', 'LOCAL_ONLY'], description: '新的隐私级别（可选）' },
      },
      required: ['materialId'],
    },
    {
      name: 'settings.learning.update',
      description: '发起修改个人学习偏好设置的人话确认卡（支持修改每日学习时长上限、周末学习安排、默认资料隐私级别、所在时区）。用户点击【确认修改】后生效。',
      properties: {
        dailyStudyLimitMinutes: { type: 'integer', description: '每日学习时长上限（分钟，15~720）' },
        weekendPreference: { type: 'string', enum: ['MORE', 'SAME', 'LESS'], description: '周末学习偏好：MORE（周末多学）、SAME（与平日相同）、LESS（周末少学）' },
        defaultPrivacyLevel: { type: 'string', enum: ['NORMAL', 'SENSITIVE', 'LOCAL_ONLY'], description: '默认资料隐私级别' },
        timeZone: { type: 'string', description: '时区，例如 Asia/Shanghai' },
      },
    },
    {
      name: 'automation.rule.update',
      description: '发起修改主动自动化规则的人话确认卡（支持开启/暂停规则或修改每日执行时间）。用户点击【确认修改】后生效。',
      properties: {
        ruleId: { type: 'string', description: '自动化规则 ID（从 automation.rules.list 获取）' },
        enabled: { type: 'boolean', description: '是否启用（true 启用 / false 暂停）' },
        localTime: { type: 'string', description: '新的每日执行时间 HH:mm（可选）' },
        timezone: { type: 'string', description: '新的时区（可选）' },
      },
      required: ['ruleId'],
    },
    {
      name: 'automation.settings.update',
      description: '发起开启或暂停全局主动学习自动化总开关的人话确认卡。用户点击【确认修改】后生效。',
      properties: {
        paused: { type: 'boolean', description: 'true 为暂停全局自动化，false 为恢复开启' },
      },
      required: ['paused'],
    },

    // ---------------- 全站「删」工具（弹出人话确认卡审批） ----------------
    {
      name: 'learning.goal.delete',
      description: '发起删除指定学习目标的人话确认卡。用户点击【确认删除】后永久移除。',
      properties: {
        goalId: { type: 'string', description: '要删除的学习目标 ID（从 learning.goals.list 获取）' },
      },
      required: ['goalId'],
    },
    {
      name: 'learning.plan.delete',
      description: '发起删除指定学习计划的人话确认卡。用户点击【确认删除】后永久移除。',
      properties: {
        planId: { type: 'string', description: '要删除的学习计划 ID（从 learning.plans.list 获取）' },
      },
      required: ['planId'],
    },
    {
      name: 'learning.task.delete',
      description: '发起删除指定学习任务的人话确认卡。用户点击【确认删除】后永久移除。',
      properties: {
        taskId: { type: 'string', description: '要删除的学习任务 ID（从 learning.tasks.list 获取）' },
      },
      required: ['taskId'],
    },
    {
      name: 'materials.delete',
      description: '发起删除指定学习资料或笔记的人话确认卡。用户点击【确认删除】后永久移除。',
      properties: {
        materialId: { type: 'string', description: '要删除的学习资料 ID（从 materials.list 获取）' },
      },
      required: ['materialId'],
    },
    {
      name: 'assessment.wrong_question.delete',
      description: '发起从错题集中移除指定错题记录的人话确认卡。用户点击【确认删除】后移除。',
      properties: {
        wrongQuestionId: { type: 'string', description: '要移除的错题记录 ID（从 assessment.wrong_questions.list 获取）' },
      },
      required: ['wrongQuestionId'],
    },
    {
      name: 'automation.rule.delete',
      description: '发起删除指定自动化规则的人话确认卡。用户点击【确认删除】后移除。',
      properties: {
        ruleId: { type: 'string', description: '要删除的自动化规则 ID（从 automation.rules.list 获取）' },
      },
      required: ['ruleId'],
    },
    {
      name: 'workspaces.delete',
      description: '发起移除已登记本地代码工作区的人话确认卡（仅解除平台登记，不删除本地磁盘文件）。用户点击【确认删除】后移除。',
      properties: {
        workspaceId: { type: 'string', description: '要移除的工作区 ID（从 workspaces.list 获取）' },
      },
      required: ['workspaceId'],
    },
  ]

  for (const spec of specs) {
    registerCrudTool(ctx, business, spec)
  }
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
    registerCompactionBudgetPolicy(ctx, config)
  }
  const ready = ctx.get('appReady')
  const start = () => {
    void main(ctx, config)
  }
  if (ready !== undefined) ready.onReady(start)
  else setTimeout(start, 0)
}
