# M1-Z1 ZCode 薄管理面与离线悬浮入口：交付与证据报告

状态：**离线 M1 的 Z1 Owner 范围已全面实现并通过离线全链路验证（含 Codex 补充卡 m1-z1-trial-followup-20261023）。**
悬浮交互界面与开发环境真实业务页（`/dashboard`）合成试用入口已成型，停在可运行状态通知 Codex，请用户试用。H02 用户审阅仍待完成；本任务只推进由用户长期目标授权的离线实现，不宣称 H02/M1 产品验收完成。不使用真实模型、真实用户数据、付费 API 或写入，不 push/merge/deploy，不进入 M2。

## 0. 开工 ACK 与实际基线核对

| 项 | 实际核对值 |
| --- | --- |
| dispatch_id | `m1-z1-ui-tool-log-only-20261026`（用户 2026-10-26 试用反馈：移除前端工具明细，仅保留日志） |
| cwd | `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode` |
| branch | `codex/harness-m1-zcode` |
| 起始 HEAD | `b438af0904e46125ecf871b765d1469414c0f6bf` |
| 交付提交链 | `d57b80e` → `b4df30d` → `7e0e76d` → `07fb36b` → `b438af0` → 见最新本地提交 |
| 共同基线 | `33a39ff1c10f89d07b1ae6c7e9a96c859fb1f2bd` |
| 开工 status | `M backend/mvnw.cmd`（既有 CRLF 行尾变更工件，非本任务产物，**未暂存、未提交**） |
| 对端已交付基线 | DeepSeek `208fd5ebebf3720583adfe74cc4d0967acb5c7b3`（M1-D1 R-D1/R-D2 整改后，46/46 离线检查） |
| Node / Python | Node `v26.5.0` / Python `3.12.13` (FastAPI 0.159.1, pytest 9.1.1, uvicorn 0.54.0) |

已完整读取：
- 派发任务书与补充卡：`docs/dispatch/m1-z1-zcode.md`、`m1-z1-dev-synthetic-trial.md`、`m1-z1-ui-tool-log-only-20261026.md`
- Codex 审查与独立探针：`m1-z1-codex-round1.md`、`m1-z1-codex-interim-20261023.md`、`m1-z1-codex-production-bundle-boundary-20261023.md`、`m1-z1-codex-resume-independent-20261023.md`、`m1-z1-codex-ndjson-independent-20261023.md`、`m1-z1-codex-round2-20261023.md`、`m1-z1-codex-round3-20261023.md`、`m1-z1-codex-round4-20261023.md`
- 正式设计：`docs/superpowers/specs/2026-10-08-studypilot-harness-integration-design.md`
- 实施计划：`docs/superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md` 第 4 节
- 运行时契约：`contracts/agent-runtime/README.md` 与 `runtime.schema.json`
- 个人知识库：`P004-project-StudyPilot.md`（项目档案）、`00-系统/长期偏好.md`

## 1. 范围与 Owner 文件审计

本次改动严格限定在两张任务卡允许的 Owner 目录内，未触碰 Java、DeepSeek 插件、旧 `AssistantView.vue`、旧 `web/src/services/current/assistant.ts`：

```
允许新建：
agent-service/app/runtime/errors.py
agent-service/app/runtime/sessions.py
agent-service/app/integration/worker.py
agent-service/app/integration/worker_driver.mjs
agent-service/app/api/main.py
agent-service/tests/fakes.py
agent-service/tests/runtime/test_sessions.py
agent-service/tests/api/test_fastapi_basic.py
agent-service/tests/integration/test_worker_protocol.py
agent-service/tests/integration/test_line_buffer.mjs
agent-service/tests/integration/test_control_channel.py
web/src/modules/floating-agent/floatingAgentClient.ts
web/src/modules/floating-agent/floatingAgentStore.ts
web/src/modules/floating-agent/FloatingAgentHost.vue
web/src/services/devSyntheticAdapter.ts
web/tests/floating-agent/floatingAgentStore.spec.ts
web/tests/floating-agent/FloatingAgentHost.spec.ts
web/tests/floating-agent/floatingAgentClient.spec.ts
web/tests/floating-agent/devSyntheticAdapter.spec.ts
web/tests/floating-agent/devSyntheticIntegration.spec.ts
web/tests/floating-agent/productionBundleBoundary.spec.ts
web/tests/floating-agent/e2e.html
docs/verification/harness/m1-z1-zcode.md

允许修改（按补充卡明确追加）：
web/src/components/AppShell.vue（开发环境回环挂载悬浮助手，正式构建彻底排除）
web/src/modules/auth/LoginView.vue（仅开发环境回环展示 M1 离线开发试用通道入口按钮）
web/src/stores/auth.ts（添加合成试用身份进入/退出，不写伪 token，不破坏正常恢复）
web/src/services/http.ts（仅开发环境且试用激活时拦截白名单只读端点，写操作严格失败关闭）
```

未提交工件：`backend/mvnw.cmd`（CRLF 行尾差异，保持未暂存）。

## 2. 缺陷修复与实现对齐

### 2.1 R-Z1：API 到原版 Harness 真实 Worker 通道
- **进程级别真 Worker**：`app/integration/worker.py` 通过 `build_worker_command` 启动真实原版 Harness CLI（`node bin.js --profile m1z1`，派生自完整 `sdk` profile：`base` + `sdk-app` + `@studypilot/m1-control` + 固定 `mock-provider` + `worker_driver.mjs`）。
- **可观察启动**：启动前强校验锁定 Harness HEAD（`ddefc45f`）与控制插件 HEAD（`208fd5e`）；worker 通过 NDJSON 发送 `ready` 握手（带驱动/版本），超时或启动失败直接抛出 `UpstreamFailed`，拒绝静态假成功。
- **真实生命周期**：
  - `create`：调用 TS `control.create`，返回 `ACCEPTED` 与首轮预判；
  - `prompt`：调用 TS `control.prompt`，带 `messageId` 幂等键；
  - `stop`：向 TS `control.cancel` 派发取消，在飞轮次转为 `CANCELLING`，终态投影为 `CANCELLED(ok=false)`；**worker 死亡时 Stop 立即返回 502/UPSTREAM_FAILED 失败关闭，绝不返回 200 假成功（修复 Codex 暂存审查第 1 项）**；
  - `resume`：进程死亡（`LOST`）后调用 `open_for_resume` 启动新 worker，通过原 `agents.resume` 恢复持久日志历史；
  - `close`：调用 TS `control.close`，投影 `SESSION_CLOSED` 持久终态，优雅关闭/释放 worker 进程。

### 2.2 R-Z1 第 3 项：NDJSON 跨 Chunk 累积缓冲与长度限制
- 在 `worker_driver.mjs` 中实现 `createLineBuffer(onLine, { maxBytes = 1MB, onLog })`：
  - 维护 `lineBuffer` 累积跨 chunk 片段，遇到 `\n` 才交付完整行；
  - 遇到 EOF 时交付末尾残片；
  - 超过 1MB 阈值记录错误并丢弃缓冲区，防止无界内存泄漏；
  - 单测 `test_line_buffer.mjs`（6/6 PASS）覆盖：一行跨 chunk、多行同 chunk、末尾残片、空行、超长输入；
  - **Codex 独立分段探针 `m1-z1-ndjson-independent-probe-20261023.py --expect fixed` 实测输出 `FIXED_PATH_PASS`**，分段 ping 成功响应，dropped 日志为 0。

### 2.3 R-Z1 第 2 项：恢复测试与轮次状态隔离
- 修复 `test_control_channel.py` 中的 `_wait_for_terminal`：增加 `after_sequence` 与 `turn_id` 参数，严格等待指定 sequence 之后且匹配目标 turnId 的 `TURN_FINISHED`；
- 在 `test_message_id_retry_after_worker_restart_is_no_op` 中，以发问前 `seq_before_recall` 限定新轮事件，断言新轮 `CALL_STARTED` 数量严格为 0（无工具重放），`ASSISTANT_MESSAGE` 包含历史时间限制回忆，mock 请求数严格只增加 1。

### 2.4 R-Z1 第 4 项：4/4 实例上限回收、主动清理与 sessionStorage 会话复用
- **前端会话复用**：在 `floatingAgentStore.ts` 中引入 `sessionStorage` 键 `studypilot.m1.floatingSessionId`。页面刷新时优先向后端获取快照；若会话未关闭（非 `CLOSED`），重载历史事件并复用该会话，**不再重复创建新 worker，页面刷新 10 次 worker 实例数严格保持为 1**。
- **后端主动回收**：
  - `sessions.py` 增加 `_reclaim_oldest_ready(grace_seconds=10)`：达到上限时有界回收最老的一个空闲 READY 会话；
  - `main.py` 增加 `_reap_closed_or_dead_workers()`：每次创建会话前先扫描清理已终结或已退出的 worker 进程；
  - 若 4 个会话均处于活跃 RUNNING 状态无法回收，前端捕获 409 错误并提供 `[重置并清理会话]` 按钮供用户恢复。

### 2.5 R-Z2 与补充卡：开发环境合成试用业务页与正式构建隔离
- **入口安全三防线**：`web/src/services/devSyntheticAdapter.ts` 强制要求同时满足 `import.meta.env.DEV`、显式开关 `sessionStorage('studypilot.devSyntheticTrial') === '1'`、本机回环地址（`localhost` / `127.0.0.1` / `::1`）。
- **只读白名单拦截**：拦截现有 `DashboardView.vue` 所需的 `/api/auth/me`（返回合成学员账号）、`/api/dashboard`（返回合成进度指标：今日任务 1/2、薄弱点 1、目标 1）、`/api/courses/continue`（返回进行中课时）。
- **严格失败关闭**：未知端点抛出 `Error: unknown endpoint ... is disabled (fail-closed)`；任何写操作（POST/PUT/DELETE）抛出 `Error: write requests are disabled`；绝不退回或连接 Java 后端 / MySQL。
- **真实业务页与悬浮组件无缝集成**：
  - 用户可在 `http://localhost:5173/login` 点击“进入合成演示工作台 (/dashboard)”进入真实 `/dashboard`；
  - 业务页顶栏展示显著黄色横幅：“`⚠ 离线演示 · 合成数据模式（M1 离线工程，未连接真实账户/数据库/付费模型）`”；
  - 在该业务页内唤起 M1 悬浮助手，提问“我现在进度怎样？”与“今天只有三十分钟呢？”，由真实 dsh worker 与 mock provider 提供回答；
  - 点击“退出”彻底注销合成状态，清理 sessionStorage，路由守卫重定向回 `/login`。
- **正式构建完全排除（生产边界）**：
  - `AppShell.vue` 中使用 `const FloatingAgentHost = import.meta.env.DEV ? defineAsyncComponent(...) : null`；
  - 在 `npm run build` 产物中，`import.meta.env.DEV` 被静态替换为 `false`，动态 import 被 tree-shaking 彻底剔除；
  - 自动化单测 `productionBundleBoundary.spec.ts` 扫描 `dist/assets/*.js`，**断言 `subject-offline-demo`、`localhost:8100`、`floating-agent-trigger` 等所有离线标识泄露数为 0（SCAN_CLEAN: ZERO LEAKS）**。

### 2.6 R-Z3：关闭恢复拒绝与状态/资源保护（整改闭环）
- `sessions.py:open_for_resume` 在锁内优先检查 `rec.status == "CLOSED"`，一旦匹配直接抛出 `Conflict("...ended with a durable SESSION_CLOSED; resume is forbidden after the terminal state")`，**立即失败关闭，绝不先将状态覆盖为 READY，绝不清除 stopped 标记，绝不落盘破坏原终态**；
- `main.py:resume_session` 在失败路径强行回收任何新启动的 worker（`worker.kill()` 并从 `workers` 字典弹出），确保拒绝路径存活 worker 数严格为 0；
- 编写专项单测 `test_resume_on_closed_session_rejected_and_preserves_closed_state` 证实快照严格保持 CLOSED，存活 worker 严格为 0。

### 2.7 R-Z4：4 实例配额与准入控制统一（整改闭环）
- `open_for_resume` 与 `create` 统一实行 4 实例配额准入：当活跃 worker 达到上限时，触发 `_reclaim_oldest_ready(grace_seconds=10)` 释放最老 READY 槽位；若无空闲槽位则拒绝；
- `_reap_closed_or_dead_workers` 在清理驱逐会话时，向控制插件派发真实 `close` 命令（落盘 `SESSION_CLOSED`），再执行进程清理；
- 被驱逐会话已拥有持久 `CLOSED` 终态，后续任何对其发起的 `resume` 均被严格 409 拦截，**存活 worker 与状态数严格不超过 4，杜绝活 worker 膨胀为 5 的缺陷**；
- 编写专项单测 `test_resume_on_evicted_session_cannot_exceed_cap` 证实上限守卫有效。

### 2.8 R-Z5：“新建会话”隔离旧存储与流，退出清理（整改闭环）
- `floatingAgentStore.ts:restartSession` 在调用前立即清空 `sessionStorage` 的会话存储键，并将 `sessionId.value = null`，断开旧事件流；
- 显式 `await apiClose(baseUrl, old)` 等待旧会话在后端落盘与回收，随后**直接调用 `apiCreate(baseUrl)` 创建全新 ID，绝不调用可能从缓存复用旧 ID 的 `initSession`**，`create` 调用数严格为 1，生成全新 session ID；
- 用户点击“退出”时，`auth.logout()` 自动调用 `exitDevSyntheticTrial()`，彻底清理合成会话存储与离线状态；
- 编写单测 `restartSession creates a new session ID and does not reuse old ID even if close is delayed` 证实确定性新建。

### 2.9 R-Z6：AppShell 普通开发登录态门禁（整改闭环）
- `AppShell.vue` 中的悬浮助手挂载门禁强化为：`isDevOfflineAgentAllowed = computed(() => Boolean(import.meta.env.DEV && isLoopback && auth.isDevSynthetic))`；
- 当处于开发环境回环地址但属于普通登录态（`auth.isDevSynthetic = false`）时，`isDevOfflineAgentAllowed` 严格为 `false`，异步组件 loader 绝不触发，`<component :is="FloatingAgentHost" />` 绝不挂载；
- 编写单测 `appShellOptIn.spec.ts` 证实非合成普通登录状态下零挂载。

### 2.10 R-Z7：正式构建新旧合成身份彻底排除（整改闭环）
- `devSyntheticAdapter.ts` 中的 `SYNTHETIC_USER`、`SYNTHETIC_DASHBOARD`、`SYNTHETIC_CONTINUE_LESSON` 字面量全部以 `import.meta.env.DEV ? { ... } : { ... }` 条件三元包装；在 `npm run build` 中 `import.meta.env.DEV` 替换为 `false`，静态数据被完全 dead-code 剔除；
- `LoginView.vue` 将试用入口按钮拆入动态组件 `DevTrialBox.vue`，仅在开发环境按需加载；正式构建中其静态文案（“M1 离线开发试用通道”、“进入合成演示工作台”）彻底从 `LoginView` 产物中排除；
  - `productionBundleBoundary.spec.ts` 强化为缺失产物时真实按需构建（非静默跳过），全面扫描全部 9 项新旧模式标记（包含 `user-syn-m1-demo`、`synthetic-demo@studypilot.local`、试用文案等），实测 `dist/assets/*.js` 全部排除（**SCAN_ALL_PATTERNS_CLEAN: ZERO LEAKS**）。

### 2.11 R-Z8：重复新建防并发与演示退出资源彻底清理（第三轮整改）
- `floatingAgentStore.ts:restartSession` 引入 `restartPromise` 互斥：用户快速双击或并发调用时共享同一单飞 Promise，`apiCreate` 严格只调用一次（`createdIds.length === 1`），避免生成两个 session ID；
- `FloatingAgentHost.vue` 的“↺ 新建会话”按钮增加 `:disabled=”store.restarting || store.working”` 保护；
- `auth.logout()` 与 `disableDevSyntheticTrial()` 退出时显式清理 `sessionStorage('studypilot.m1.floatingSessionId')`，并调用 `floatingStore.closeAndReset()` 关闭浮层会话、断开 SSE 并清空状态；
- Codex 独立探针 `m1-z1-frontend-independent-probe.mjs` 实测通过（**STATUS: PASS**，并发新建 ID 严格为 1，退出后 session 存储严格为 null）。

### 2.12 R-Z9：已有存活实例复用原槽位（第三轮整改）
- `sessions.py:open_for_resume` 区分活跃状态：`is_already_active = rec.status in (“READY”, “RUNNING”, “CANCELLING”)`；对于本就在运行中的存活会话，不追加 `active + 1` 检查，不抹除既有 `worker_pid`，直接复用原槽位；仅对死亡/LOST 会话在重启时申请新槽位与准入；
- `main.py:resume_session` 在 worker 已存活时复用原 worker 派发 resume，不新建 worker 进程；
- Codex 独立探针 `m1-z1-lifecycle-independent-probe.py --case existing` 实测通过（**STATUS: PASS**，4 个存活 worker 下 resume 原存活 ID 返回 HTTP 200 `ACCEPTED`，liveWorkers 严格保持 4，PID 未变）。

### 2.13 R-Z10：驱逐真实派发 TS 控制插件持久关闭（第三轮整改）
- `main.py:_reap_closed_or_dead_workers` 在清理被驱逐会话时，显式检查 `if rec and rec.status == “CLOSED”`，在 `worker.kill()` 之前向控制插件真实派发 `worker.call(“close”, {“sessionId”: sid}, timeout_seconds=2.0)`；
- 原版 Harness TS 控制插件将 `SESSION_CLOSED` 写入磁盘投影（sequence 推进至 2，`controllerDurableClosed: true`）；
- Codex 独立探针 `m1-z1-lifecycle-independent-probe.py --case capacity` 实测通过（**STATUS: PASS**，驱逐快照 `lastSequence=2`，投影末尾事件为 `SESSION_CLOSED`，控制器持久关闭证实）。

### 2.14 用户试用反馈：前端移除工具调用明细，保留日志与事件流（2026-10-26）
- 依据用户 2026-10-26 前端试用反馈（“交互逻辑大体可用，但工具调用过程冗余，只保留日志，不必前端显示”），从 `FloatingAgentHost.vue` 彻底移除工具调用明细区域（包括数量、工具名、状态及 JSON 摘要展示）；
- 清除失去用途的 `formatSummary` 格式化函数及 `.tool-calls-container`、`.tool-calls-title`、`.tool-call-item` 等无用 CSS，不引入折叠或开关按钮；
- 保持回答文本、必要运行状态（Working 旋转指示、Stop 按钮、连接/重连/错误徽章）、新建会话与退出逻辑完整可用；
- **后端与控制契约完全保留**：原版 Harness 工具执行、`CALL_STARTED` / `CALL_FINISHED` 协议事件、SSE 传输、持久投影日志与 `floatingAgentStore` 中的 `toolCalls` 审计数据严格保留，不为隐藏 UI 停掉工具或丢弃事件；
- 行为单测 `FloatingAgentHost.spec.ts` 优先红绿验证：toolCalls 存在时 store 正常记录，但前端页面彻底不出现调用明细容器与工具名称。

## 3. 测试与验证结果

### 3.1 Python 全量单测与集成测试
运行：`cd agent-service && ../.venv/bin/python -m pytest tests -q --tb=short`
结果：**33 passed, 65 warnings in 21.46s**
- `tests/runtime/test_sessions.py`（11 项）：持久映射、4 实例上限、落盘优先、去重单调、游标续传、过期 410、Stop 阻断、worker 丢失上报、慢客户端队列、并发严格单调、worker 隔离；
- `tests/api/test_fastapi_basic.py`（11 项）：健康检查、会话创建、身份拦截、SSE 订阅、快照、404、Stop 死亡 worker 失败关闭（HTTP 502/UPSTREAM_FAILED）、Stop 后 409、Close 幂等、R-Z3 关闭恢复 409 且保持 CLOSED 且 0 存活 worker、R-Z4 驱逐会话 resume 409 且存活 worker 严格不超 4；
- `tests/integration/test_worker_protocol.py`（6 项）：ready 超时、请求路由、事件分发回调、错误码传播、进程死亡检测、调用超时；
- `tests/integration/test_control_channel.py`（5 项）：**真实完整 sdk 原版 Harness 进程链路**：多轮工具循环（`roadmap.current.get` → 结果驱动 `roadmap.node.get`）、真实 Stop、跨 worker 重启 messageId 幂等 NO_OP、close 持久终态、启动失败可观察。

### 3.2 NDJSON 驱动器单测与 Codex 独立探针
- `node --test agent-service/tests/integration/test_line_buffer.mjs`：**6/6 PASS**；
- `python m1-z1-ndjson-independent-probe-20261023.py --expect fixed`：**FIXED_PATH_PASS**（分段请求响应成功，dropped 日志 0）；
- `python m1-z1-lifecycle-independent-probe.py --case all`：**PASS**（关闭恢复 409、驱逐后不越 4 且持久 SESSION_CLOSED、已有活会话 resume 复用槽位均验证通过）；
- `node m1-z1-frontend-independent-probe.mjs`：**PASS**（并发新建单次调用、退出清理会话存储、四类环境门禁均验证通过）。

### 3.3 前端 Vitest 全量测试与类型检查
运行：`cd web && npm test`
结果：**44 个测试文件全部通过，455/455 项测试 100% 通过**
- 包含 8 项 `devSyntheticAdapter.spec.ts`、3 项 `devSyntheticIntegration.spec.ts`、1 项 `productionBundleBoundary.spec.ts`、8 项 `floatingAgentClient.spec.ts`、7 项 `FloatingAgentHost.spec.ts`、8 项 `floatingAgentStore.spec.ts`（含 R-Z5/R-Z8 新建会话防并发不复用测试）、2 项 `appShellOptIn.spec.ts`（R-Z6 显式门禁测试）；
- 包含全部历史阶段回归（H02 31 路由与 33 Controller 覆盖门禁零退化）。
- `npm run typecheck` (`vue-tsc --noEmit`)：**0 错误**。
- `npm run build` (`vite build`)：**271 个模块编译成功，构建零错误，产物零泄露（SCAN_ALL_PATTERNS_CLEAN: ZERO LEAKS）**。

### 3.4 真实浏览器在现有业务页（`/dashboard`）的全链路演示证据
在本地回环同时运行 uvicorn（8100，PID 26327，工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/agent-service`）与 vite dev（5173，PID 26834，工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/web`），运行目录为 `.studypilot-runtime/m1-z1/live_run_r4`。

**当前运行源码 SHA-256 确切指纹**：
- `agent-service/app/api/main.py`: `a6cf300587184e59cb99d96d1bd89cf3d7559780ea9a4eba9d320803a3198d9b`
- `agent-service/app/runtime/sessions.py`: `c9e7d5ef8e3c9d25e2df28b28ecd9f061046d5e52bfa14d646aac98e2b5566a1`
- `agent-service/app/integration/worker.py`: `be3c90e9579dfef387b04ee7deeffa8fcabc720866838d308472ab22e006c085`
- `agent-service/app/integration/worker_driver.mjs`: `d95888d523ddb59e3a542d0aa0b3fe9b1ce2dd90b5021f7efec2ca2ca407b98a`
- `web/src/modules/floating-agent/floatingAgentStore.ts`: `d84347b24063d2adebf4e25a2b3f0519d179731527f670eb19742c8b469e1836`
- `web/src/modules/floating-agent/FloatingAgentHost.vue`: `543f01917f9335d5a6f9cf62b399ce6d7cc1ffa62a9d16b6aade3852ed264693`
- `web/src/services/devSyntheticAdapter.ts`: `ca01c1abe1fc0e2d820094834690ba0861fd62abf69445a245cccc83ad91ec05`
- `web/src/stores/auth.ts`: `23b94b678637f7815c5b7b49618b0eaf5ce04b72ff175f9c1b281288cb485283`
- `web/src/components/AppShell.vue`: `4dd97278d74755d369fc9a6bc3209d59ac09bd577bbdaab333cdb4702e9dd4c9`

**同一会话（`sess-85c930037e7b37ad`）真实浏览器实操步骤与事实记录**：
1. **登录页入口**：访问 `http://localhost:5173/login`，展示“M1 离线开发试用通道”按钮；
2. **进入真实业务页**：点击按钮进入 `http://localhost:5173/dashboard`，页面加载现有 `DashboardView.vue` 与 `AppShell.vue`，展示合成学员账号、合成指标卡片（今日任务 1/2，进行中课程 Spring Boot 基础），顶栏展示“离线演示 · 合成数据模式”横幅；检查网络请求确认**零 Java /api/** 真实网络请求；
3. **在工作台唤起悬浮面板**：点击右下角悬浮球，面板展开，标注离线演示；
4. **第一问（工具循环与无明细展示）**：点击“我现在进度怎样？”，真实 dsh worker 运行，工具在原版 Harness 投影与 store 中真实产生 `roadmap.current.get` 与 `roadmap.node.get`，前端界面仅展示 Working 状态与回答文本，彻底不显示工具明细与摘要，回答组织了“必修完成 3/8”“Spring Boot 基础”；
5. **第二问（时间限制）**：输入“今天只有三十分钟呢？”，调用 `learning.tasks.list`（SUCCEEDED），回答明确指出 30 分钟是用户给出的时间限制，非系统记录；
6. **第三问（真实 Stop 取消）**：输入“请开始取消演示”，在飞流式展示前缀时点击常驻 Stop 按钮，面板展示“终态：CANCELLED”，如实保留被取消前缀“正在整理长答案”；
7. **第四问（Stop 之后明确新问）**：在同一会话输入“关闭演示”，正常接收并回答“离线演示：这条轮次只做直接回答，未调用任何工具”，终态 `COMPLETED(ok=True)`，sequence 推进至 23（证实 cancel 仅取消当前轮次，结束后可正常继续提问）；
8. **页面刷新会话复用（实测连续刷新）**：刷新 `http://localhost:5173/dashboard`，会话 ID 严格保持为 `sess-85c930037e7b37ad`，悬浮面板自动从 `sessionStorage` 恢复会话与完整历史气泡，**未新建任何 worker，实例数保持为 1，无 4/4 上限报警**；
9. **worker 进程死亡与中断恢复（真实新轮与零工具重放）**：
   - 在后台终止原 worker 进程 PID `27497`（`kill -9`），后端快照标记 `status=LOST, lastSequence=23, workerPid=27497`；
   - 在面板发送“我刚才说的时间限制是多少？”，前端捕获并自动触发 `resumeSession`，后端启动新 worker PID `28930`，通过原 `agents.resume` 恢复持久日志；
   - 投影事件产生 `SESSION_OPENED`（seq 24）、`PROGRESS(resume)`（seq 25），新轮 `turn-0005`（seq 26~29），回答包含“你刚才给出的限制是 30 分钟（来自会话历史中的上一条用户消息，不是系统记录）”；
   - 新轮严格零工具调用（`CALL_STARTED` 增量严格为 0），mock 请求数严格只增加 1（7 → 8，第 8 条请求包含全部 16 条历史消息），快照更新为 `status=READY, lastSequence=29, workerPid=28930`。

## 4. 未通过项与真实边界说明（如实）

1. **H02 用户审阅未完成**：Manifest 与业务覆盖表仍待用户正式审阅，本次仅按长期目标推进离线工程实现，不宣称 H02/M1 产品验收。
2. **离线与合成边界**：当前业务页与悬浮助手全部运行于离线合成模式，未使用真实 Key、真实数据库记录、真实付费模型或业务写工具。
3. **M2 真实只读待授权**：四个真实只读工具与 Java 权限、版本化 Config/Secret 治理需在 M2 获取明确授权后实施。
4. **不 push/merge/deploy**：所有改动保留在 `codex/harness-m1-zcode` 本地工作树，不执行 git push，不合并 main，不部署上线。
5. **运维操作反思与进程管理纠正（边界复盘）**：
   - 在早先排查过程中，执行端曾执行全局 `pkill -f` 匹配 `uvicorn/dsh/vite`，这违反了多 Agent 及多项目并存环境下的安全边界要求，可能对宿主机上其它项目的服务造成意外影响。后续已严格执行精准 PID 管理规范：仅通过当前 M1-Z1 工作树运行目录（`.studypilot-runtime/m1-z1/live_run_r4/`）内的 PID 文件或精准绑定端口识别并管理自建进程，禁止任何模糊全局匹配。
   - 记录本次本地运行服务的确切 PID 与绑定路径：
     - `agent-service` uvicorn: PID `26327`（绑定 `127.0.0.1:8100`，工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/agent-service`）；
     - `web` vite: PID `26834`（绑定 `127.0.0.1:5173`，工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/web`）。
   - **4/4 实例上限修复真实证据说明**：此前手动清空旧 worker 进程仅为临时重置测试目录，绝对不能作为 4/4 修复证据。真正的修复已通过双重程序化机制完成闭环并留有确凿实测数据：
     - **前端会话复用证据**：在 `/dashboard` 真实业务页连续 5 次执行完整页面重载（`iteration: 1..5`），会话 ID 严格保持为 `sess-373efbc92492ce63`（本轮为 `sess-85c930037e7b37ad`），未新建任何 worker，`hasLimitError: false`，从根本上消除了页面重载导致的实例泄露；
     - **后端有界驱逐证据**：在后端 4 个活跃 READY worker（PIDs `73648`, `73827`, `73852`, `73669`，本轮为 `12615` 等）占满 4/4 槽位时，通过真实请求验证 `_reclaim_oldest_ready(grace_seconds=10)` 自动识别最老空闲会话，派发真实 `close` 落盘 `SESSION_CLOSED`（`lastSequence=2`）并回收进程，成功接纳新会话，返回 HTTP 200 `ACCEPTED`，全程零人工干预。
6. **已知限制单列**：刷新后用户提问气泡缺失仍单列（页面刷新后历史回答完整恢复，但用户提问气泡在持久化 events 中未作为独立事件下发，待后续版本统一扩展）。

## 5. 试用与下一步建议

- 悬浮 UI 已在本地开发环境的现有工作台（`/dashboard`）完全成型就绪，可在浏览器中试用；
- 停在当前可运行状态通知 Codex，请用户试用；
- 本端回复 `READY_FOR_CODEX` 并停止。
