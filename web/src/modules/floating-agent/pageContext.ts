/**
 * M3 页面最小定位上下文提取器（H09）。
 *
 * 仅输出 route / routeKey / entityType / entityId / selectedEntityId 五个最小定位字段，
 * 绝不携带 ownerId、userId、token、secret 或业务内容真值。
 *
 * 路由事实来源：web/src/app/router.ts（真实路由表）+ 既有单测使用的兼容路由提示。
 * 字段规则：逐字段 string / trim / 128 上限；query 只读白名单键，hash 一律不读、不转发。
 */

export interface PageContextPayload {
  route?: string
  routeKey?: string
  entityType?: string
  entityId?: string
  selectedEntityId?: string
}

/** 允许出现在 clientContext 中的字段白名单（其余键一律丢弃）。 */
export const PAGE_CONTEXT_KEYS = [
  'route',
  'routeKey',
  'entityType',
  'entityId',
  'selectedEntityId',
] as const

const MAX_FIELD_LEN = 128
const MAX_ROUTE_KEY_LEN = 64
const MAX_ENTITY_TYPE_LEN = 64

/** window 分支允许读取的 query 键白名单：不转发任意 query，也不转发 hash。 */
const WINDOW_QUERY_ALLOWLIST = [
  'nodeId',
  'taskId',
  'planId',
  'questionId',
  'stageId',
  'moduleId',
  'courseId',
  'materialId',
]

const CONTROL_CHARS = /[\u0000-\u001f\u007f]/g

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function cleanText(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined
  const cleaned = value.replace(CONTROL_CHARS, '').trim()
  return cleaned.length > 0 ? cleaned : undefined
}

function cap(value: string | undefined, max: number): string | undefined {
  if (value === undefined) return undefined
  return value.length > max ? value.slice(0, max) : value
}

/** route 必须是应用内绝对路径。 */
function sanitizeRoute(value: unknown): string | undefined {
  const text = cleanText(value)
  if (!text || !text.startsWith('/')) return undefined
  return cap(text, MAX_FIELD_LEN)
}

/** routeKey 只允许安全的短横线/下划线 token。 */
function sanitizeRouteKey(value: unknown): string | undefined {
  const text = cleanText(value)
  if (!text) return undefined
  const normalized = text.replace(/[^A-Za-z0-9_.-]/g, '_')
  if (!/[A-Za-z0-9]/.test(normalized)) return undefined
  return cap(normalized, MAX_ROUTE_KEY_LEN)
}

/** entityType 归一化为小写 snake token。 */
function sanitizeEntityType(value: unknown): string | undefined {
  const text = cleanText(value)
  if (!text) return undefined
  const normalized = text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
  if (!normalized) return undefined
  return cap(normalized, MAX_ENTITY_TYPE_LEN)
}

/** 实体 id：只做 string / trim / 控制字符清理 / 128 上限。 */
function sanitizeId(value: unknown): string | undefined {
  return cap(cleanText(value), MAX_FIELD_LEN)
}

interface EntitySpec {
  entityType: string
  /** 路径参数中承载实体 id 的键，按顺序取第一个命中的。 */
  idParams: string[]
  /** query 中承载实体 id 的键（路径没有 id 时兜底）。 */
  entityQueryKeys: string[]
  /** query 中承载“当前选中子实体”的键。 */
  selectionQueryKeys: string[]
}

const DEFAULT_ID_PARAMS = ['id', 'slug', 'lessonId']
const DEFAULT_SELECTION_QUERY_KEYS = ['nodeId']

function spec(
  entityType: string,
  idParams: string[] = [],
  entityQueryKeys: string[] = [],
  selectionQueryKeys: string[] = [],
): EntitySpec {
  return { entityType, idParams, entityQueryKeys, selectionQueryKeys }
}

/** 真实路由（web/src/app/router.ts）+ 既有单测兼容路由的实体语义表。 */
const ROUTE_ENTITY_SPECS: Record<string, EntitySpec> = {
  dashboard: spec('dashboard'),
  roadmap: spec('roadmap', [], [], ['nodeId']),
  'roadmap-stage': spec('roadmap_stage', ['id'], [], ['nodeId']),
  'roadmap-module': spec('roadmap_module', ['id'], [], ['nodeId']),
  'roadmap-node': spec('roadmap_node', ['id']),
  goals: spec('goal'),
  courses: spec('course'),
  'course-detail': spec('course', ['slug', 'id']),
  lesson: spec('lesson', ['lessonId']),
  plans: spec('plan'),
  'plan-detail': spec('plan', ['id']),
  today: spec('task', [], ['taskId'], ['taskId']),
  materials: spec('material'),
  'material-detail': spec('material', ['id']),
  quiz: spec('quiz', ['id']),
  attempt: spec('attempt', ['id']),
  'wrong-questions': spec('wrong_question', [], ['questionId'], ['questionId']),
  mastery: spec('mastery'),
  knowledge: spec('knowledge'),
  'agent-plan': spec('plan'),
  'agent-tasks': spec('task'),
  activity: spec('activity'),
  'assistant-health': spec('assistant_health'),
  notifications: spec('notification'),
  settings: spec('settings'),
  'workspace-artifacts': spec('workspace'),
  // 兼容既有单测路由提示
  home: spec('dashboard'),
  schedule: spec('schedule'),
  'task-detail': spec('task', ['id']),
}

/** 未登记 routeKey 时的前缀兜底（只补最小定位，不猜业务语义）。 */
const ROUTE_ENTITY_PREFIXES: Array<[string, string]> = [
  ['roadmap', 'roadmap'],
  ['course', 'course'],
  ['lesson', 'lesson'],
  ['plan', 'plan'],
  ['task', 'task'],
  ['wrong', 'wrong_question'],
  ['schedule', 'schedule'],
  ['goal', 'goal'],
  ['material', 'material'],
  ['quiz', 'quiz'],
  ['attempt', 'attempt'],
  ['mastery', 'mastery'],
  ['knowledge', 'knowledge'],
  ['dashboard', 'dashboard'],
]

function resolveEntitySpec(routeKey: string | undefined): EntitySpec | undefined {
  if (!routeKey) return undefined
  const exact = ROUTE_ENTITY_SPECS[routeKey]
  if (exact) return exact
  for (const [prefix, entityType] of ROUTE_ENTITY_PREFIXES) {
    if (routeKey === prefix || routeKey.startsWith(`${prefix}-`)) {
      return spec(
        entityType,
        DEFAULT_ID_PARAMS,
        [],
        DEFAULT_SELECTION_QUERY_KEYS,
      )
    }
  }
  return undefined
}

/** 路径 -> 真实路由名（含参数段匹配），用于 window 分支。 */
const PATH_ROUTE_PATTERNS: Array<{ pattern: string; key: string }> = [
  { pattern: '/', key: 'dashboard' },
  { pattern: '/dashboard', key: 'dashboard' },
  { pattern: '/roadmap', key: 'roadmap' },
  { pattern: '/roadmap/stages/:id', key: 'roadmap-stage' },
  { pattern: '/roadmap/modules/:id', key: 'roadmap-module' },
  { pattern: '/roadmap/nodes/:id', key: 'roadmap-node' },
  { pattern: '/goals', key: 'goals' },
  { pattern: '/courses', key: 'courses' },
  { pattern: '/courses/:slug', key: 'course-detail' },
  { pattern: '/courses/:id', key: 'course-detail' },
  { pattern: '/lessons/:lessonId', key: 'lesson' },
  { pattern: '/plans', key: 'plans' },
  { pattern: '/plans/:id', key: 'plan-detail' },
  { pattern: '/today', key: 'today' },
  { pattern: '/materials', key: 'materials' },
  { pattern: '/materials/:id', key: 'material-detail' },
  { pattern: '/quizzes/:id', key: 'quiz' },
  { pattern: '/attempts/:id', key: 'attempt' },
  { pattern: '/wrong-questions', key: 'wrong-questions' },
  { pattern: '/mastery', key: 'mastery' },
  { pattern: '/knowledge', key: 'knowledge' },
  { pattern: '/agent/plan', key: 'agent-plan' },
  { pattern: '/agent/tasks', key: 'agent-tasks' },
  { pattern: '/activity', key: 'activity' },
  { pattern: '/assistant/health', key: 'assistant-health' },
  { pattern: '/notifications', key: 'notifications' },
  { pattern: '/settings', key: 'settings' },
  { pattern: '/workspaces', key: 'workspace-artifacts' },
  // 兼容既有单测路由提示
  { pattern: '/roadmaps/:id', key: 'roadmap-detail' },
  { pattern: '/tasks/:id', key: 'task-detail' },
  { pattern: '/schedule', key: 'schedule' },
]

function decodeSegment(segment: string): string {
  try {
    return decodeURIComponent(segment)
  } catch {
    return segment
  }
}

function matchPathPattern(
  path: string,
): { key: string; params: Record<string, string> } | undefined {
  const segments = path.split('/').filter((segment) => segment.length > 0)
  for (const { pattern, key } of PATH_ROUTE_PATTERNS) {
    const patternSegments = pattern.split('/').filter((segment) => segment.length > 0)
    if (patternSegments.length !== segments.length) continue
    const params: Record<string, string> = {}
    let matched = true
    for (let index = 0; index < patternSegments.length; index += 1) {
      const expected = patternSegments[index]!
      const actual = segments[index]!
      if (expected.startsWith(':')) {
        params[expected.slice(1)] = decodeSegment(actual)
      } else if (expected !== actual) {
        matched = false
        break
      }
    }
    if (matched) return { key, params }
  }
  return undefined
}

function deriveRouteKeyFromPath(path: string): string | undefined {
  const matched = matchPathPattern(path)
  if (matched) return matched.key
  const segments = path.split('/').filter((segment) => segment.length > 0)
  if (segments.length === 0) return 'dashboard'
  const derived = segments.join('_').toUpperCase().replace(/[^A-Z0-9_]/g, '_')
  return cap(derived, MAX_ROUTE_KEY_LEN)
}

function resolveRouteKey(nameValue: unknown, path: string): string | undefined {
  const name = sanitizeRouteKey(nameValue)
  if (name) return name
  return deriveRouteKeyFromPath(path)
}

function readStringField(source: Record<string, unknown>, key: string): string | undefined {
  const value = source[key]
  return typeof value === 'string' ? value : undefined
}

function pickAllowedQuery(search: string | undefined): Record<string, string> {
  const out: Record<string, string> = {}
  if (!search) return out
  let params: URLSearchParams
  try {
    params = new URLSearchParams(search)
  } catch {
    return out
  }
  for (const key of WINDOW_QUERY_ALLOWLIST) {
    const value = params.get(key)
    if (typeof value === 'string') out[key] = value
  }
  return out
}

function buildPageContext(
  pathValue: unknown,
  nameValue: unknown,
  paramsValue: unknown,
  queryValue: unknown,
): PageContextPayload {
  const path = typeof pathValue === 'string' ? pathValue.trim() : ''
  const routeKey = resolveRouteKey(nameValue, path)
  const params = isRecord(paramsValue) ? paramsValue : {}
  const query = isRecord(queryValue) ? queryValue : {}
  const entitySpec = resolveEntitySpec(routeKey)
  const out: PageContextPayload = {}

  const route = sanitizeRoute(path)
  if (route) out.route = route
  if (routeKey) out.routeKey = routeKey

  if (entitySpec) {
    out.entityType = entitySpec.entityType
    let entityId: string | undefined
    for (const key of entitySpec.idParams) {
      entityId = sanitizeId(readStringField(params, key))
      if (entityId) break
    }
    if (!entityId) {
      for (const key of entitySpec.entityQueryKeys) {
        entityId = sanitizeId(readStringField(query, key))
        if (entityId) break
      }
    }
    if (entityId) out.entityId = entityId
    for (const key of entitySpec.selectionQueryKeys) {
      const selected = sanitizeId(readStringField(query, key))
      if (selected) {
        out.selectedEntityId = selected
        break
      }
    }
    return out
  }

  // 未登记路由：只按白名单 query 兜底最小定位，不猜业务语义。
  const taskId = sanitizeId(readStringField(query, 'taskId'))
  if (taskId) {
    out.entityType = 'task'
    out.entityId = taskId
    out.selectedEntityId = taskId
    return out
  }
  const planId = sanitizeId(readStringField(query, 'planId'))
  if (planId) {
    out.entityType = 'plan'
    out.entityId = planId
    out.selectedEntityId = planId
    return out
  }
  const nodeId = sanitizeId(readStringField(query, 'nodeId'))
  if (nodeId) {
    out.selectedEntityId = nodeId
  }
  return out
}

/**
 * 从路由对象提取最小定位上下文（只读五键，不含业务/身份/密钥）。
 */
export function extractPageContextFromRoute(route: unknown): PageContextPayload {
  if (!isRecord(route)) return {}
  return buildPageContext(route.path, route.name, route.params, route.query)
}

/**
 * 从 window.location 提取最小定位上下文：不转发任意 query，不转发 hash。
 */
export function extractPageContextFromWindow(): PageContextPayload {
  if (typeof window === 'undefined' || !window.location) return {}
  const path = window.location.pathname || '/'
  const matched = matchPathPattern(path)
  const query = pickAllowedQuery(window.location.search)
  return buildPageContext(path, matched?.key, matched?.params ?? {}, query)
}

/**
 * 清洗 clientContext：只保留白名单五键，逐字段 string / trim / 长度上限。
 */
export function sanitizeClientPageContext(input: unknown): PageContextPayload {
  if (!isRecord(input)) return {}
  const sanitizers: Record<(typeof PAGE_CONTEXT_KEYS)[number], (value: unknown) => string | undefined> = {
    route: sanitizeRoute,
    routeKey: sanitizeRouteKey,
    entityType: sanitizeEntityType,
    entityId: sanitizeId,
    selectedEntityId: sanitizeId,
  }
  const out: PageContextPayload = {}
  for (const key of PAGE_CONTEXT_KEYS) {
    const value = sanitizers[key](input[key])
    if (value) out[key] = value
  }
  return out
}

let manualContextOverride: PageContextPayload | null = null

/** 手工 override 同样必须清洗，避免伪造身份/密钥进入 clientContext。 */
export function setPageContextOverride(ctx: PageContextPayload | null): void {
  manualContextOverride = ctx ? sanitizeClientPageContext(ctx) : null
}

export function resolveCurrentPageContext(): PageContextPayload | undefined {
  if (manualContextOverride) return { ...manualContextOverride }
  if (typeof window === 'undefined' || !window.location) return undefined
  return extractPageContextFromWindow()
}
