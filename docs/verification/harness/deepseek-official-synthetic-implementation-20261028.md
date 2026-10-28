# DeepSeek 官方合成试用：R-O1～R-O5 整改交付（2026-10-28）

任务：`deepseek-official-refresh-remediation-20261028`。工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`，分支 `codex/harness-m1-zcode`，基线提交 `3ae88149c35060a97434532d690a2c239b698de2`。本文件记录 R-O1～R-O4 验收通过后，针对 R-O5（官方模式刷新丢失会话及静默回退 Mock 反例）的整改与完整离线验证。

## 事实纠正与计价口径澄清

1. **反例事实与边界核查**：
   - R-O1～R-O4 在提交 `3ae8814` 已获独立验收通过（实际 HTTP 计数等于预算 dispatch、损坏账本失败关闭、显式本地控制授权与服务端 owner 绑定、精确 Origin/Host 与 IPv6 校验）。
   - 新反例 R-O5 成立：旧 store 刷新时未持久化官方会话标识，且初始化默认 mode 为 `offline-mock`，导致刷新后静默创建 mock 新会话，旧官方 worker 遗留失联。
2. **计价口径澄清**：
   - **本地账本为开发防护栏的保守计价，不是 DeepSeek 官方实际扣费**。
   - 官方文档阶梯中缓存命中单价更低（约 0.10 或 0.04 元/M），而本项目本地 `TrialBudgetManager` 采用保守的 **0.50 元/M Token**（`0.0000005 CNY/token`），输入未命中按高峰 **2.00 元/M Token**，输出按 **8.00 元/M Token** 测算。
   - 目的在于以保守上界杜绝超支风险；在飞请求按 0.25 元全额预留，未知或异常用量保留预留占用，不代表官方 API 账单的精确划扣。

## R-O5 刷新恢复架构与元数据安全

1. **非秘密元数据隔离保存**：
   - 仅在 `sessionStorage` 键 `studypilot.m1.floatingSession.v2:<baseUrl>` 中保存白名单元数据：`{ mode, baseUrl, owner, sessionId, configVersion }`；
   - 严格字段校验，未知字段、非预期 JSON 或损坏格式一律失败关闭，报错阻断直到用户明确退出；
   - 不同的 `baseUrl` 相互隔离，互不覆盖；
   - **绝对保密**：DeepSeek API Key、本地控制 Authorization Token 绝不写入 `sessionStorage`、`localStorage` 或日志。
2. **刷新后等待授权门禁，杜绝静默回退**：
   - 刷新后由于内存中的本地控制 Token 已清空，store 进入 `awaitingAuthorization = true` 状态；
   - 界面横幅明确展示：`等待本机授权恢复官方会话（请在设置中重新授权，继续原会话；不会自动切换 Mock）`；
   - 在用户重新输入控制 Token 前，**禁止自动创建 mock 会话，禁止启动新 worker**；
   - 用户提问按钮在未恢复授权前拦截并保持等待。
3. **同会话完整恢复与生命周期闭环**：
   - 用户在 ⚙️ 设置中录入控制 Token 验证成功后，自动读取服务端授权 `owner`；
   - 校验当前授权 `owner` 必须与已保存的会话 `owner` 严格一致，防止跨账号非法接管；
   - 通过 `getSessionData` 获取原会话 snapshot 并校验 `configVersion` 与状态：
     - 若状态为 `READY` / `RUNNING` / `CANCELLING`：读取 `events/range` 恢复历史气泡并复用事件流；
     - 若状态为 `LOST`（worker 进程因内存回收或重启已死）：调用 `apiResume` 恢复原会话 worker，**不重发历史消息，无工具重放**；
     - 若状态为 `CLOSED` / `FAILED` 或 401 失败：拒绝恢复，界面报错提示用户明确新建或退出，**绝不自动新建或降级为 Mock**；
   - “新建会话”必须等待旧会话关闭并显式调用 `apiCreate` 生成新 ID；“退出演示”或登出彻底清空该服务的持久元数据；切换回 Mock 为用户显式触发动作。

## 可复现验证与证据

- **前端 Pinia 刷新与授权测试**：
  - `npm --prefix web test -- tests/floating-agent`：10 个测试文件，**60 passed**；
  - `officialRefresh.spec.ts` 覆盖 15 项断言：无 Token 刷新等待、重新授权恢复同一 sessionId/历史消息、重复刷新防并发、CLOSED/FAILED/401/owner冲突/config冲突拒绝静默新建、LOST 状态单一 resume 且无工具重放、多服务隔离、退出与撤销彻底清空元数据、历史加载中途退出防复活；
  - `vue-tsc --noEmit`：0 错误通过；
  - `npm --prefix web run build`：271 modules 编译通过；
  - `productionBundleBoundary.spec.ts` 扫描生产包资产确认零泄露通过。
- **后端原版 Harness 与 Fake Wire 完整链路**：
  - `.venv/bin/pytest agent-service/tests/integration/test_official_wire.py -q`：**9 passed**；
  - 新增 `test_official_client_reauthorization_and_worker_resume_do_not_replay`：验证客户端丢失 Token 后被拦截、重新授权后获取原 snapshot 与 history 且无额外模型调用、worker 死亡后 resume 同一 ID 不重发工具、后续主动新提问才递增至第 3 次 dispatch；
  - 最终全套后端回归测试：`agent-service/tests` **189 passed**，Node 网络守卫与行缓冲 **11 passed**。

## 提交与停点

- 修改文件严格限制在允许的 Owner 范围：
  - `web/src/modules/floating-agent/floatingAgentStore.ts`
  - `web/src/modules/floating-agent/floatingAgentClient.ts`
  - `web/src/modules/floating-agent/OfficialApiSettings.vue`
  - `web/src/modules/floating-agent/FloatingAgentHost.vue`
  - `agent-service/app/api/main.py`（返回 settings owner）
  - `agent-service/tests/integration/test_official_wire.py`
  - 前端对应 spec 测试文件及本报告。
- 既有 `backend/mvnw.cmd` CRLF 差异未修改、未暂存。未触碰 P004 或主档案。
- 未使用真实 API Key，未向官方发送真实网络请求，未重启既有服务。

**READY_FOR_CODEX_OFFICIAL_OFFLINE_R2**
