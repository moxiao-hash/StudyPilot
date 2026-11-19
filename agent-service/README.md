# StudyPilot Agent Service

Python-based lightweight management plane for StudyPilot Harness integration.

## 核心职责

1. **会话与进程生命周期管理**：驱动 out-of-process DeepSeek Harness (`dsh`) worker 进程，通过 NDJSON stdio 桥（`worker_driver.mjs`）转发操作与投影 H01 事件。
2. **官方 API 试用网络边界**：原子持久账本（CNY 5.00 限额）、纯内存临时 Key 管理、回环来源安全校验（`local-direct` 模式）。
3. **M2-Z2 真实业务身份与受限业务 RPC**：
   - 浏览器经专用请求头 `X-StudyPilot-Business-Token` 传递用户现有真实登录 opaque Bearer 凭据（绝不进入模型/URL/worker/存储）。
   - 服务端经由固定回环地址 `http://127.0.0.1:8081`（严禁 8080）调用 Java 业务桥 `GET /api/harness/business/identity` 核验业务身份，owner 仅由 Java 返回的 principal 确定。
   - 业务 token 仅在进程内存中按 session_id 暂存绑定；会话关闭、登出、切换账号立即清理；重启后缺绑定显式要求重新登录。
   - worker 进程无法直接访问网络或业务凭据，通过 worker stdio 发送 `business_request`，由 Python 异步转交 Java 执行，返回 `business_response`，非阻塞防止死锁。

## 业务 RPC 协议 (stdio)

- **Worker → Python**：
  ```json
  {"type": "business_request", "requestId": "breq-...", "toolName": "roadmap.current.get", "arguments": {}}
  ```
- **Python → Worker**：
  ```json
  {"type": "business_response", "requestId": "breq-...", "ok": true, "result": {"toolName": "roadmap.current.get", "toolVersion": 1, "data": {...}, "truncated": false, "action": null}}
  ```
  或失败响应：
  ```json
  {"type": "business_response", "requestId": "breq-...", "ok": false, "error": {"code": "FORBIDDEN", "message": "..."}}
  ```

## 冻结的领域插件消费接口

在 `worker_driver.mjs` 中注册 Cordis 服务 `studyPilotBusiness`：
```typescript
interface AgentToolInvocationResponse {
  toolName: string
  toolVersion: number
  data: unknown
  truncated: boolean
  action: string | null
}

interface StudyPilotBusiness {
  readonly isRealBusiness: boolean
  readonly businessSource: 'java-real' | 'synthetic-fixture'
  invoke(toolName: string, arguments?: Record<string, unknown>): Promise<AgentToolInvocationResponse>
}
```
领域插件仅消费 `ctx.studyPilotBusiness.invoke(...)`，不接触网络或任何用户凭据。
四项只读工具白名单：
- `roadmap.current.get`
- `roadmap.node.get`
- `learning.tasks.list`
- `assessment.mastery.list`

## M2-Z3 固定已验收插件与候选启动说明

精确版本（启动前由 `verify_upstream` / `inspect_assembly` 强制校验，错误 SHA、dirty 插件源、缺依赖一律拒绝启动）：
- 原 Harness：`/Users/moxiao/Desktop/Deepseek Harness` @ `ddefc45fbc7f8e46dd73185e68295696d1297887`
- 领域插件：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger` @ `edc94ffa3f1d6a4b3357d25f764320a956dfe11f`
- Java 业务桥：固定回环 `http://127.0.0.1:8081`（严禁 8080）

生成的 `m1z1` profile 为 sdk-derived 分层装配（`@deepseek-ai/dsh-base` → `@deepseek-ai/dsh-sdk-app` → `@studypilot/m1-control` → 可信 profile overlay）。overlay 整行替换 `studypilot-control` 并显式写入 `businessSource`（`java-real` 或 `synthetic-fixture`），同时把同一来源传给 `studypilot-worker-driver` 的晚绑定服务；官方模型不再推断真实业务来源。

候选启动命令（仅供 Codex 审查；**不得据此直接替换现有 8116/5186**，现有实例由 Codex 管理并沿用既有 Origin/Host/owner/本地直连保护门禁）：

```bash
cd /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-zcode/agent-service
.venv/bin/python scripts/official_trial.py \
  --dev --enable-official-trial --local-direct \
  --owner <fixed-owner> \
  --origin <existing-ui-origin> \
  --host <existing-service-host> \
  --bind 127.0.0.1 --port <chosen-port> \
  --harness-root "/Users/moxiao/Desktop/Deepseek Harness" \
  --plugin-worktree /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m3-j3-durable-ledger \
  --runtime-root /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/m2-z3-runtime \
  --state-dir /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/m2-z3-state \
  --preflight
```

**preflight 与账本（如实）**：`--preflight` 做装配检查，但返回前仍会调用 `TrialBudgetManager` **只读**现有共享账本（不写、不重置），因此不能声称“完全不触碰账本”。本包的全部验证均使用隔离合成 Java stub 与临时运行时目录，未对原 5 元账本执行 preflight 或写入；若需账本只读预检，应由 Codex 使用隔离测试账本执行。正式替换实例前必须由 Codex 显式停启现有 8116，且用户自行在浏览器中录入 Key；本包不触碰账本、不读取 `.env`/Key、不发付费请求。

### 完整合成调用链证据

`tests/integration/run_m2_z3_business_chain.py` 派生真实原 Harness CLI、已验收插件、真实 `worker_driver.mjs` 与 Python `ControlWorker`，由固定 mock provider 首轮选工具 → stdio `business_request` → 合成 Java 信封（含**本次运行 uuid4 生成的独有 `nodeId`**）→ 原 AgentLoop 第二/三次真实模型请求消费工具结果 → 完成回答。fixture 模式不触发 Java RPC；缺业务绑定、未知 source、错误 pin、缺依赖均失败关闭。这是**纯合成**全链验证，不代表真实用户数据、真实 Java/DB 或真实付费模型已接通。

证据目录使用唯一运行子目录（`.studypilot-runtime/m2-z3-runs/run-<uuid>` 与 `m2-z3-runtime-runs/run-<uuid>`）；直接脚本收到已存在非空目录会 `REFUSE`（退出码 3）且不修改任何历史字节。
