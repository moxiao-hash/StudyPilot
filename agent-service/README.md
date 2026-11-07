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
