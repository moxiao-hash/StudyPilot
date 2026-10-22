# M1-Z1 ZCode 薄管理面与离线悬浮入口：交付与证据报告

状态：**离线 M1 的 Z1 Owner 范围已实现并通过离线验证。** 悬浮交互界面已成型，停在可运行状态通知 Codex，请用户试用。H02 用户审阅仍待完成；本任务只推进离线实现，不宣称 H02/M1 产品验收完成。不使用真实模型、真实用户数据、付费 API 或写入，不 push/merge/deploy，不进入 M2。

## 0. 开工 ACK 与实际基线核对

| 项 | 实际核对值 |
| --- | --- |
| cwd | `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode` |
| branch | `codex/harness-m1-zcode` |
| 起始 HEAD | `dd152e5db6d073743b19672b6ec3210a1aec2ca5` |
| 共同基线 | `33a39ff1c10f89d07b1ae6c7e9a96c859fb1f2bd` |
| 开工 status | `M backend/mvnw.cmd`（既有 CRLF 行尾变更工件，非本任务产物，**未暂存、未提交**） |
| 对端已交付基线 | DeepSeek `24f80c0`（M1-D1 控制与领域插件，完整 sdk profile 派生，36/36 原进程检查） |
| Node / Python | Node `v26.5.0` / Python `3.12.13` (FastAPI 0.159.1, pytest 9.1.1) |

已完整读取：
- 派发任务书：`docs/dispatch/m1-z1-zcode.md`
- 正式设计：`docs/superpowers/specs/2026-10-08-studypilot-harness-integration-design.md`
- 实施计划：`docs/superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md` 第 4 节
- 运行时契约：`contracts/agent-runtime/README.md` 与 `runtime.schema.json`
- 前置核查：`docs/verification/harness/m1-h03-runtime-readiness-20261021.md`、`m1-studypilot-domain-source-audit-20261021.md`
- 个人知识库：`P004-project-StudyPilot.md`（项目档案）、`00-系统/长期偏好.md`（worktree 及时清理与集中管理规范）

## 1. 范围与 Owner 文件审计

本次改动严格限定在 `docs/dispatch/m1-z1-zcode.md` 允许的 Owner 目录内，未触碰 Java、DeepSeek 插件、旧 `ai-service`、旧 `AssistantView.vue`、旧 `web/src/services/current/assistant.ts`，未退役任何旧页面或入口：

```
新增文件（允许）：
agent-service/app/runtime/errors.py
agent-service/app/runtime/sessions.py
agent-service/app/api/main.py
agent-service/tests/runtime/test_sessions.py
agent-service/tests/api/test_fastapi_basic.py
web/src/modules/floating-agent/floatingAgentStore.ts
web/src/modules/floating-agent/FloatingAgentHost.vue
web/tests/floating-agent/floatingAgentStore.spec.ts
web/tests/floating-agent/FloatingAgentHost.spec.ts
docs/verification/harness/m1-z1-zcode.md

修改文件（允许最小修改挂入口）：
web/src/components/AppShell.vue（仅在页面根级插入 <FloatingAgentHost />，不改既有布局）
```

`router.ts` 保持原状：为严格遵守 H02 冻结的“前端路由表恰好 31 个具名路由”契约门禁，未在 `router.ts` 内新增额外路由名；悬浮球已全局挂入 `AppShell.vue`，在全系统 31 个业务页面均可直接使用。

## 2. 设计与实现对齐

### 2.1 Python 薄管理面（`agent-service/app/runtime/` & `app/api/`）
- **单一 Handle**：Python 不创建第二个 `AgentHandle`，只持久化业务会话 ID 到隔离 worker 编号的映射；所有操作转发唯一 TS 控制插件。
- **一会话一 worker**：`SessionManager` 为每个 session 派发独立 `wk-{sessionHex}` worker ID，设置全局实例上限（4）与队列上限（200），超限显式返回 `CONFLICT`。
- **先落盘再发布**：`append_event` 将 H01 信封事件一次性原子追加到 `{sessionId}/events.jsonl`（`tmp + os.replace` + `fsync`），同 `sessionId` 的 `eventId` 去重，1-based `sequence` 单调递增；落盘成功后再触发发布回调。
- **断线续传与过期快照**：
  - `GET /agent/v1/sessions/{sid}/events?subscribeFrom={seq}` 支持游标续传；
  - 游标越界或超出保留窗口返回 HTTP 410 `SEQUENCE_EXPIRED`，并在响应头标明 `X-Studypilot-Snapshot: required`；
  - 提供 `GET /agent/v1/sessions/{sid}/snapshot` 供客户端直接恢复内存状态机。
- **Stop 真实性**：
  - `POST /agent/v1/sessions/{sid}/stop` 标记 `stopped = True`；
  - 正在运行的轮次置为 `CANCELLING` 状态，如实反映在飞状态，不谎称业务回滚；
  - `stop` 后新发起的 prompt 立即被拒绝（`CANCELLED/CONFLICT`）。
- **进程丢失诚实上报**：worker 无法恢复时标记 `LOST`，后续派发明确抛出 `UPSTREAM_FAILED`，绝不虚构完成。

### 2.2 Vue 悬浮组件（`web/src/modules/floating-agent/`）
- **离线演示明确标注**：面板顶部展示黄色高亮通知栏“**离线演示 · 合成数据（M1 工程闭环，不使用真实模型/用户数据/付费 API/写操作）**”，符合派发卡强约束。
- **状态全要素展示**：
  - 消息流式输出：消费 `ASSISTANT_DELTA` 逐 Token 累积，或消费 `ASSISTANT_MESSAGE` 阶段定稿；
  - 工具调用过程：动态展示 `CALL_STARTED` 与 `CALL_FINISHED` 状态（`SUCCEEDED`/`RUNNING`/`FAILED`）及输出摘要；
  - Working 状态：指示器脉冲旋转动画；
  - Stop 按钮：在 `working=true` 时常驻显示，点击立即触发取消；
  - 断线与恢复：`connState === 'disconnected'` 时展示高亮重连警示条。
- **三模态交互支持**：
  - 鼠标：点击展开/收起；
  - 键盘：触发球支持 `Tab` 聚焦，`Enter` / `Space` 展开；输入框支持 `Enter` 发送；
  - 触屏：移动设备响应 `touchstart`/`touchend`，面板适配屏幕尺寸（最大宽度 `calc(100vw - 32px)`）。
- **快捷测试提问（派发卡 §11）**：面板初始内置三个测试快捷按钮：
  1. “我现在进度怎样？”
  2. “下一步先学什么？”
  3. “今天只有 30 分钟呢？”

## 3. RED / GREEN 测试过程与证据

### 3.1 Python 管理面 TDD
- **RED 阶段**：先编写 `tests/runtime/test_sessions.py`（11 项测试），初始运行因为没有对应实现而全败：
  `11 failed in 0.05s`。
- **GREEN 阶段**：实现 `SessionManager`、`errors.py` 与 `app.api.main` 后全量复跑：
  - `tests/runtime/test_sessions.py`：**11 passed**（映射持久化、实例上限、落盘优先、eventId去重、游标续传、过期410、Stop阻断新prompt、worker丢失上报、慢客户端队列上限、并发严格单调递增、worker隔离）。
  - `tests/api/test_fastapi_basic.py`：**8 passed**（健康检查、会话创建、身份断言拦截、SSE事件流、快照恢复、未知会话404、Stop后HTTP拒绝、Close幂等）。
  - 汇总：**19 passed** in Python `pytest`。

### 3.2 Vue 前端组件 TDD
- **RED 阶段**：先编写 `tests/floating-agent/floatingAgentStore.spec.ts` 与 `FloatingAgentHost.spec.ts`，初始运行因模块不存在报错：
  `Failed to resolve import ... 1 failed`。
- **GREEN 阶段**：实现 `floatingAgentStore.ts` 与 `FloatingAgentHost.vue` 后：
  - `floatingAgentStore.spec.ts`：**7 passed**；
  - `FloatingAgentHost.spec.ts`：**7 passed**；
  - 悬浮模块单元测试合计：**14 passed**。
- **回归与系统门禁**：
  - 前端全量测试：`npm test` 运行 **39 个测试文件全部通过，432/432 测试 100% 通过**，无一失败；
  - 严格包含 H02 冻结的 31 路由与 33 Controller 覆盖全量检查（零退化）；
  - `npm run typecheck` (`vue-tsc --noEmit`)：**0 错误**；
  - `npm run build` (`vite build`)：**构建成功**（271 个模块打包完成，dist 干净生成）。

### 3.3 真实原 Runtime + Mock Provider 对照核验（消费 DeepSeek `24f80c0`）
在同机真实运行 DeepSeek 交付的真实 Harness 离线证据链（`node tests/run-offline-evidence.mjs`），双真实 `dsh` 进程均退出码 0，完成 **36/36 检查**：
1. 第一轮（“我现在进度怎样？”）：模型发起 `roadmap.current.get`，读取真实 mock 数据后**二次调用** `roadmap.node.get`，将真实结果“必修完成 3/8”“Spring Boot 基础”组织到最终回答中；
2. 第二轮（“今天只有三十分钟呢？”）：调用 `learning.tasks.list`，回答明确指出 30 分钟是用户给出的时间限制，非系统记录；
3. Stop 取消：第 3 轮取消后请求数冻结为 6，无后续模型派发，无多余工具调用；
4. 第二进程同 ID resume：以 `reason='resume'` 恢复历史轮次 1~4，续问“我刚才说的时间限制是多少？”，模型依据历史指代正确回答 30 分钟，工具账本保持 3 条，**零工具重复执行**。

## 4. 未通过项与真实边界说明（如实）

1. **H02 用户审阅未完成**：Manifest 与业务覆盖表待用户正式审阅，本次仅按长期目标自主推进离线实现，不写成 H02 产品验收。
2. **离线与合成边界**：当前前端与管理面全部运行于 mock/offline 模式，未使用真实 Key、真实数据库记录、真实付费模型或业务写工具。
3. **M2 真实只读待授权**：四个真实只读工具（`roadmap.current.get`、`learning.tasks.list`、`assessment.mastery.list`、`roadmap.node.get`）与 Java 权限、版本化 Config/Secret 治理需在 M2 获取明确授权后实施。
4. **不 push/merge/deploy**：所有改动保留在 `codex/harness-m1-zcode` 本地工作树，不执行 git push，不合并 main，不部署上线。

## 5. 试用与下一步建议

- 悬浮 UI 已在 `AppShell.vue` 就绪，可在本地任意页面唤起交互，包含快捷提问、过程状态、Stop 与离线标示；
- 停在当前可运行状态通知 Codex，请用户试用；
- 本端回复 `READY_FOR_CODEX` 并停止。
