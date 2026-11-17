# M2 隔离浏览器全链（B1/B2/B3）独立实现与技术验收报告（Codex 2026-11-18）

- **执行模式**：按用户明确指令暂停外部 Agent 派发（已取消并关闭 `m2-j9-dispatch-20261118-01`），由 Codex 独立完成全部剩余编码、RED/GREEN 测试与端到端隔离浏览器集成验收。
- **固定组件与提交 Pin**：
  - 领域插件（含 M2-J9 模型输入证据与 `lastUserText` 脱敏）：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-deepseek` @ `4084f611448450c2ca9dcfb308d1060f5ef9a9a5`
  - Python 服务与隔离浏览器编排：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-codex-browser-integration`（分支 `codex/harness-m2-browser-integration`，基线 `77d2d0a7c424694935866602eca132f84998700d`）
  - 前端（只读复用）：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-kimi` @ `d32fca5752a2e94e4ff6bf942e35617a557fd51d`
  - Java 隔离 HTTP/H2 夹具（只读复用）：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-java-minimax` @ `107fbf94b2b035a9c1fca966a0559fb3505a638c`
  - 原 DeepSeek Harness（只读复用）：`/Users/moxiao/Desktop/Deepseek Harness` @ `ddefc45fbc7f8e46dd73185e68295696d1297887`

## 1. 交付文件清单

### 插件树（`4084f611448450c2ca9dcfb308d1060f5ef9a9a5`）
- `agent-plugins/studypilot/tests/fixtures/mock-provider.ts`：在 `StudyPilotMockAdapter.stream -> log` 实际路径生成当前轮次 `toolEvidence`（`toolEvidenceSchemaVersion: 1`），记录 `callIdSha256`、`toolName`（四工具白名单）、`argumentsSha256`、`resultState`、`resultTextSha256`、`selectedNodeIdSha256`、`nodeIdArgumentSha256`、`dataIsNull`，移除持久化 JSONL 中的 `lastUserText`。
- `agent-plugins/studypilot/tests/j9/m2-j9-model-evidence.spec.ts`：8 项行为单测（RED 8 失败 -> GREEN 8 通过；全套插件 70 项测试全部通过）。

### 浏览器集成树（`codex/harness-m2-browser-integration`）
- `agent-service/app/integration/worker.py` 及相关 pin 常量文件：同步更新 `ACCEPTED_PLUGIN_COMMIT` 至 `4084f611448450c2ca9dcfb308d1060f5ef9a9a5`。
- `agent-service/tests/integration/m2_codex_browser_helper.mjs`：零导入副作用、共享内存脱敏上下文、3 个独立非持久 Playwright `browser.newContext()`（B3 未登录重定向与浮窗隐藏、B1 Alice 真实 `/api/auth/me` + 浮窗会话 + 两只读工具 + Stop 取消演示、B2 Bob 独立空路线且零 Alice 串扰）。
- `agent-service/tests/integration/test_m2_codex_browser_helper.mjs`：4 项纯 Node 导入零副作用、多层脱敏与 CLI 异常输入边界测试（RED -> GREEN）。
- `agent-service/tests/integration/run_m2_codex_browser_child.py`：由 `M2HarnessHttpFixtureIT` 经 `stdin` JSON 启动，在独立回环端口装配真实 `JavaBusinessClient`、`create_app`（legacy-token 内存控制令牌）、只读前端隔离 Vite，运行浏览器辅助并交叉核验 Java 节点 ID、投影事件 `callId` 与模型输入 `toolEvidence` SHA256 哈希，最后按进程组回收并校验 `group_absent: True`。
- `agent-service/tests/integration/run_m2_codex_browser_parent.py`：分配排除 `8080/8081/8116/5186` 的随机回环端口（本次实测 `webPort=61306`、`agentPort=61307`），启动 Maven `M2HarnessHttpFixtureIT` 并归档脱敏证据。
- `agent-service/tests/integration/test_m2_codex_browser_chain.py`：3 项端口隔离、`stdin` 进程组捕获解析、B1/B2 哈希关联与防篡改反例单测（RED -> GREEN）。

## 2. 核心验收结果（26/26 全通过，总耗时 12.086 秒）

1. **B1（Alice 真实鉴权与工具闭环）**：
   - 临时非持久 `sessionStorage` 恢复身份后，真实 `GET /api/auth/me` 返回 `200`，浮窗触发器可见，点击面板发送“我现在进度怎样，接下来先学什么？”。
   - 真实创建 `mode="offline-mock"`、`businessSource="java-real"` 会话，服务端 `BusinessBindingManager` 绑定 owner 与 Java principal 完全一致。
   - 第 1 轮完成 `roadmap.current.get`（`SUCCEEDED`）与 `roadmap.node.get`（`SUCCEEDED`），第 2 轮发送“今天只有 30 分钟呢？”完成 `learning.tasks.list`（`SUCCEEDED`，返回真实种子任务 `M2-J2 fixture task` 并声明未排定日程），第 3 轮发送“刚才我的时间限制是多少？”完成历史指代回忆且不重调工具，前三轮均 `COMPLETED`。
   - `mock-requests.jsonl` 中第 3 次模型请求 `toolEvidence` 的 `ev[0].selectedNodeIdSha256`、`ev[1].nodeIdArgumentSha256` 与 Java 真实种子节点 `studypilot-java-ai-v2-java-environment-first-program` 的 SHA256（`f76afbac259fd1859c9ab238b5ac1260f7626a3ca2a6b82f93280cf93359f7bb`）三方完全相等；投影 `callId` 映射哈希与 `ev[0].callIdSha256`、`ev[1].callIdSha256` 完全相等。
2. **B2（Bob 独立非持久 Context 与空路线隔离）**：
   - 独立 `browser.newContext()` 真实 `GET /api/auth/me` 返回 `200`，新建独立会话 ID（与 Alice 不同）。
   - `roadmap.current.get` 真实返回 `data: null`，模型输入 `toolEvidence` 记录 `dataIsNull: true`、`selectedNodeIdSha256: null`，未发起任何 `roadmap.node.get` 调用，助手气泡明确提示无可用节点且不含 Alice 节点信息。
3. **B3（CORS、未登录门禁、401 保持离线与 Stop 取消演示）**：
   - 未登录 `browser.newContext()` 访问 `/roadmap` 自动重定向至 `/login`，`[data-testid="floating-agent-trigger"]` 数量为 `0`。
   - Java `OPTIONS /api/auth/me` 精确放行 `http://127.0.0.1:61306`，拒绝 `http://evil.example.com`。
   - Agent `GET /agent/v1/settings/key` 在正常 `webOrigin` 缺控制 Bearer 时返回 `401`（前端保持 `offline-mock` 不弹 Key 要求），恶意 Origin 携带控制 Bearer 返回 `403`，合法 Origin + 控制 Bearer 返回 `200`（`configured: false`）。
   - Alice 面板发送“取消演示”（mock 工程取消流），流式气泡出现后点击 Stop 按钮，服务端记录 `TURN_FINISHED`（`endReason: "CANCELLED"`）并恢复发送按钮。
4. **生命周期与秘密安全**：
   - 浏览器 Context 与实例全部关闭，浏览器辅助与 Vite 两个自建进程组均 `leader_reaped: true`、`group_absent: true`、`unknown: false`，本机无残留进程。
   - `aliceToken`、`bobToken`、`controlToken` 及用户原文在 `mock-requests.jsonl`、标准输出与证据文件中零泄漏。

## 3. 已知边界说明

- 本次验证为隔离内存 H2 + 随机回环端口 + 离线 Mock 模型的合成浏览器全链验证，不触碰生产数据库、现有常驻端口（`8080/8081/8116/5186`）、真实用户账号或付费官方 API。
- Stop 按钮验证基于 `mock-provider.ts` 的确定性“取消演示”流式挂起分支，如实反映工程控制通道取消能力。
