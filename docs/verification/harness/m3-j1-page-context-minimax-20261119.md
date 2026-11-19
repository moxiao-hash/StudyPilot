# M3-J1 页面上下文修复报告（MiniMax Code）

- 项目：StudyPilot｜task_id：`m3-j1-page-context-minimax-20261119`｜消息ID：`m3-j1-dispatch-20261119-01`
- Owner：MiniMax Code｜工作树：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j1-page-context`
- 分支：`codex/harness-m3-j1-page-context`｜基线 HEAD：`7d27ea76176be15e0b3b9d2b67207a391dbdf92e`
- 模型：MiniMax-M3.1-Flash
- 授权写入范围：`web/src/modules/floating-agent/pageContext.ts`、`web/tests/floating-agent/m3FloatingAgentFeatures.spec.ts`、本报告

## 1. RED 复现（修复前）

命令：`cd web && npm exec vitest run tests/floating-agent/m3FloatingAgentFeatures.spec.ts`

结果：`Test Files 1 failed (1)` / `Tests 5 failed | 1 passed (6)`，退出码 `1`。

失败根因（缺失导出，非逻辑错误）：

| 缺失导出 | 报错位置 |
| --- | --- |
| `extractPageContextFromRoute` | `FloatingAgentHost.vue:200`（`is not a function`），连带 3 个宿主用例失败 |
| `sanitizeClientPageContext` | `m3FloatingAgentFeatures.spec.ts:108` |
| `extractPageContextFromWindow` | `floatingAgentStore.ts:33` 具名导入（页面上下文降级分支不可用） |

## 2. 最小定位方案（改动后）

唯一生产改动文件：`web/src/modules/floating-agent/pageContext.ts`。

### 2.1 导出面

- `extractPageContextFromRoute(route)`：从 vue-router 路由对象提取五键最小定位。
- `extractPageContextFromWindow()`：window 降级分支，供 `floatingAgentStore.getEffectivePageContext()` 使用。
- `sanitizeClientPageContext(input)`：clientContext 逐字段清洗（只保留白名单五键）。
- 保留既有 `setPageContextOverride` / `resolveCurrentPageContext` / `PageContextPayload`，其中手工 override 现在入库即清洗。

### 2.2 字段与清洗规则

- 输出字段仅 `route / routeKey / entityType / entityId / selectedEntityId`，其余键（`ownerId`、`userId`、`apiKey`、`accessToken`、`businessSource` 等）一律丢弃。
- 逐字段：仅接受 string → 去控制字符 → trim → 长度上限 128（`routeKey` 64、`entityType` 64）。
- `route` 必须是以 `/` 开头的应用内绝对路径；`routeKey` 仅保留 `[A-Za-z0-9_.-]`；`entityType` 归一化为小写 snake。
- 数组/对象/数字型 query 值（如 vue-router 的 `?nodeId=a&nodeId=b`）一律不采用，避免歧义。

### 2.3 真实路由事实来源

路由表以 `web/src/app/router.ts` 为准（path/name 逐一对照），同时兼容既有单测路由提示（`/roadmaps/:id`、`/tasks/:id`、`/schedule`、`/courses/:id`）。

| 真实路由 | routeKey | entityType | entityId 来源 |
| --- | --- | --- | --- |
| `/dashboard` | `dashboard` | `dashboard` | — |
| `/roadmap` | `roadmap` | `roadmap` | query `nodeId` → selectedEntityId |
| `/roadmap/stages/:id` | `roadmap-stage` | `roadmap_stage` | path `id` |
| `/roadmap/modules/:id` | `roadmap-module` | `roadmap_module` | path `id` |
| `/roadmap/nodes/:id` | `roadmap-node` | `roadmap_node` | path `id` |
| `/courses` | `courses` | `course` | — |
| `/courses/:slug` | `course-detail` | `course` | path `slug`（兼容 `id`） |
| `/lessons/:lessonId` | `lesson` | `lesson` | path `lessonId` |
| `/plans` / `/plans/:id` | `plans` / `plan-detail` | `plan` | path `id` |
| `/today` | `today` | `task` | query `taskId` → entityId + selectedEntityId |
| `/materials` / `/materials/:id` | `materials` / `material-detail` | `material` | path `id` |
| `/quizzes/:id` / `/attempts/:id` | `quiz` / `attempt` | `quiz` / `attempt` | path `id` |
| `/wrong-questions` | `wrong-questions` | `wrong_question` | query `questionId` → entityId + selectedEntityId |
| `/mastery` `/knowledge` `/activity` `/assistant/health` `/notifications` `/settings` `/workspaces` | 同名 | `mastery`…`workspace` | — |

未登记 routeKey 走前缀兜底（`roadmap-/course-/lesson-/plan-/task-/wrong-/schedule-/goal-/material-/quiz-/attempt-/mastery-/knowledge-/dashboard-`），再退化为白名单 query 兜底（`taskId`→task、`planId`→plan、`nodeId`→selectedEntityId），不猜业务语义。

### 2.4 window 分支边界

- 读取 `window.location.pathname` + 白名单 query（`nodeId/taskId/planId/questionId/stageId/moduleId/courseId/materialId`）。
- 不转发任意 query，不读、不转发 hash；路径参数由真实路由表反推。
- 无 window（如 SSR/单测无 DOM）时返回空对象，不抛错。

### 2.5 能力边界

未新增任何工具白名单、未扩大任何字段集合；仅实现既有五键契约的提取与清洗。

## 3. 测试（`m3FloatingAgentFeatures.spec.ts`，本人可写）

新增 4 个用例（`M3 Page Context — 真实路由与最小定位边界`）：

1. 真实路由覆盖：`/roadmap/stages|modules|nodes/:id`、`/courses/:slug`、`/today?taskId=`。
2. 长度上限与非 string query 值丢弃（`entityId` 截断 128、数组型 `nodeId` 不产出）。
3. window 分支：只转发白名单 query，输出不含 `apiKey` 与 hash 片段。
4. 手工 override 清洗：`userId`/`apiKey` 被丢弃。

同时移除预置快照中未使用的 `BASE` 常量（使本文件 typecheck 干净）。

## 4. 验证命令与真实退出码

| 命令 | 退出码 | 结果 |
| --- | --- | --- |
| `npm exec vitest run tests/floating-agent/m3FloatingAgentFeatures.spec.ts`（修复前） | `1` | 6 例中 5 例失败（RED 已复现） |
| `npm exec vitest run tests/floating-agent/m3FloatingAgentFeatures.spec.ts`（修复后） | `1` | **10 例中 9 例通过**，1 例失败（原因见 §5） |
| `npm run typecheck`（`vue-tsc --noEmit`） | `2` | 本人两个文件 0 错误；剩余 2 处错误在预存冻结文件（见 §5） |

修复后逐例结果：`extracts route and entity hints…` ✅、`strips forged identity…` ✅、`renders AgentQuestionCard…` ❌（预存卡片缺陷）、`shows mid-turn Steer button…` ✅、`loads session history…` ✅、`projects page-context and compaction PROGRESS…` ✅、新增 4 例 ✅。

未安装依赖、未改锁文件、未启服务/模型/浏览器、未读 `.env`、未 push/merge/deploy。

## 5. 越界阻塞（未修，需 Codex 裁决）

预存冻结文件 `web/src/modules/floating-agent/AgentQuestionCard.vue` 存在两处与冻结测试期望不一致的缺陷，**不在本人写入范围，未修改**：

1. 卡片模板只渲染 `question.text`，未渲染 `payload.header`（用例期望 `card.text()` 含 `今日学习重心`）。
   证据：`AgentQuestionCard.vue:3` 仅 `<p class="question-title">{{ question.text }}</p>`，全文无 `header` 引用。
2. 选项按钮 testid 为 `agent-question-option`，用例期望 `question-option-btn`（`AgentQuestionCard.vue:9`）。

此外 typecheck 剩余 2 处错误同样位于预存冻结文件，非本人改动：

- `src/modules/floating-agent/FloatingAgentHost.vue(266,17)`：`Property 'parentElement' does not exist on type 'never'`。
- `src/modules/floating-agent/floatingAgentStore.ts(247,13)`：`options` 可能为 `undefined` 的赋值错误。

按任务书「若测试暴露其他文件缺陷，报告阻塞，不越界修」处理：如实上报，未扩写、未越界修改。

## 6. 交付清单

- `web/src/modules/floating-agent/pageContext.ts`（重写：新增三处导出、真实路由映射、逐字段清洗、window 白名单边界）
- `web/tests/floating-agent/m3FloatingAgentFeatures.spec.ts`（补真实路由用例、移除未使用 `BASE`）
- `docs/verification/harness/m3-j1-page-context-minimax-20261119.md`（本报告）

预存未提交文件（`FloatingAgentHost.vue`、`floatingAgentStore.ts`、`floatingAgentClient.ts`、`AgentQuestionCard.vue`、输入快照 json、`backend/mvnw.cmd`）均未编辑、未纳入本次提交。

## 7. 待 Codex 验收

请 Codex 复核：`pageContext.ts` 的五键契约与清洗边界、真实路由映射表、`AgentQuestionCard.vue` 两处缺陷的归属与修复分工，以及预存文件 2 处 typecheck 错误的处理方式。完成后本包停止，不合并 `main`、不进入下一 Task。
