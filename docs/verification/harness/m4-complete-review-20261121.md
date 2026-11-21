# StudyPilot M4 受治理写入补齐与全链验收报告（2026-11-21）

- **项目内隔离工作树**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m4-integration`
- **分支与候选 SHA**：`codex/harness-m4-complete`（基线 `dde183559976891c56d901edcae6c9ce6edc41e0`，代码候选 `d4b47f06bbda52e769769e794cb1483af4e086a0`）
- **固定上游**：原 Harness `ddefc45fbc7f8e46dd73185e68295696d1297887`，控制插件 `edc94ffa3f1d6a4b3357d25f764320a956dfe11f`
- **浏览器 E2E 证据目录**：`.worktrees/m4-integration/.studypilot-runtime/m4-evidence-complete-02/`

## 一、相对前序 M4 实现的补齐与质量提升

1. **工作树规范归位**：将 M4 隔离工作树统一迁入项目内 `.worktrees/m4-integration`（不再依赖项目外 `.t3/worktrees/` 目录），并排除 `backend/mvnw.cmd` 行尾噪声。
2. **修复正式构建边界泄漏（`LoginView.vue`）**：前序 `79ae4f3` 提交中的嵌套三元表达式仍会导致 `DevTrialBox-*.js` 被打包进 `dist/assets/`；已修正为与 `AppShell.vue` 一致的顶层 `import.meta.env.DEV` 分支 + 模板 `v-if="DevTrialBox && isLoopback"`，`npm run build`（`vue-tsc --noEmit && vite build`）及 `productionBundleBoundary.spec.ts` 全部通过。
3. **保留 Java 权威结果与失败原因（`task_actions.py` / `AgentTaskActionCard.vue` / `floatingAgentStore.ts`）**：
   - `FixtureTaskActions._view` 不再丢弃 Java `AgentToolActionResponse` 中的 `result`（已提交的任务状态、版本号等权威字段）、`error`（版本冲突/失败原因）及可选参数（`scheduledDate`、`reason`、`actualMinutes`）。
   - `AgentTaskActionCard.vue` 新增 `SUCCEEDED` 权威生效结果提示（`task-action-result-note`）与 `FAILED` 失败原因及重预览引导（`task-action-error-note`）。
   - `floatingAgentStore.ts` 对 `WAITING_CONFIRMATION` 与 `WAITING_AUTHORIZATION` 统一执行过期态判定。
4. **修复“提交后回执前崩溃”场景的事件流自愈（`main.py`）**：
   - `GET /agent/v1/sessions/{sid}/task-actions/{action_id}` 回读 Java 权威状态后，若状态已脱离 `WAITING_CONFIRMATION`（如 `SUCCEEDED`/`FAILED`/`REJECTED`/`EXPIRED`），同步落盘 `m4-status:{action_id}:{status}` 到会话持久事件流，确保整页刷新或历史切换后不会回退到旧预览态。
5. **补齐 M4 全链路交互与官方模式显式开关**：
   - `worker_driver.mjs` 完整声明并清洗 `learning.task.update` 的全部参数（拒绝注入 `ownerId`/令牌），支持 `official_task_preview` 显式开关。
   - `official_transport.mjs` 默认保持只读白名单，仅在显式启用 `allowTaskPreview` 时双向映射 `learning.task.update` ↔ `learning_task_update`。
   - 补齐浏览器全链中的**聊天“好的”不确认**与**拒绝后/确认后核对 Java 事实继续推理**验证。

## 二、独立验证结果

| 验证层 | 命令 / 范围 | 结果 |
| :--- | :--- | :--- |
| **Java 治理与写入合同** | `./mvnw -q -o -Dtest=GovernedAgentToolWorkflowTest test` | **全部通过**（覆盖预览不动版本、同键幂等、同键异参 409、伪造 owner 400、跨用户 404、重复确认幂等返回 `result.version=2`/`result.status=COMPLETED`、陈旧版本 `FAILED` 返回非空 `error`、拒绝后确认 409） |
| **Python 业务会话与 5 态恢复矩阵** | `.venv/bin/pytest -q tests/integration/test_business_session_api.py` | **9/9 通过**（覆盖同预览确定性幂等键、`WAITING_CONFIRMATION`/`SUCCEEDED`(+result)/`FAILED`(+error)/`REJECTED`/`EXPIRED` 五态恢复与持久事件流自愈、断线回读不重发 POST、跨用户/跨会话拒绝） |
| **Node 官方传输白名单门禁** | `node --test tests/integration/test_official_transport.mjs` | **7/7 通过**（含关闭拒绝与显式启用 `learning_task_update` 映射） |
| **Python 官方 Wire 真实 Harness 预览** | `.venv/bin/pytest -q tests/integration/test_official_wire.py -k test_governed_online_preview_uses_harness_tool_and_requires_java_decision` | **1/1 通过** |
| **Vue 类型检查、正式构建与卡片单测** | `npm run build` + `npx vitest run tests/floating-agent/productionBundleBoundary.spec.ts tests/floating-agent/m4TaskActionCard.spec.ts` | **14/14 通过**（`dist/assets/` 零开发组件泄漏） |
| **真实 Chrome + 原 Harness + Python + 隔离 Java H2 全链 E2E** | `run_m4_browser_parent.py d4b47f06bbda52e769769e794cb1483af4e086a0 ...` | **67/67 通过**（耗时 19.88s，含 M3 全部 60 项 + M4 7 项：预览等待、聊天“好的”不确认、拒绝、拒绝后查 Java 继续推理、重预览确认并展示 `COMPLETED` 结果、确认后查 Java 继续推理、整页刷新保留两条终态卡且零重复；Java 复查 H2 任务 `COMPLETED` 且 `version` 精确 +1） |

## 三、待用户审阅与下一阶段门禁

- 本轮全部验证均在隔离 H2 + 离线 Mock / Fake Wire 环境下完成，未触碰生产数据库、真实用户账号、常驻端口或付费官方 API。
- 请审阅 M4 最终候选（`codex/harness-m4-complete` @ `d4b47f0`）；确认后即可按计划书进入 **M5（真实模型成对评测、旧消费者配置迁移与旧入口退役）**。
