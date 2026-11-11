# M2-Z4 实际 Java HTTP 与网页业务读取准备（只读预检报告）

task_id: m2-z4-real-http-readiness-zcode-20261111
执行目录: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-zcode
分支: codex/harness-m2-zcode  基线: 95d0e83ac816b7fe3e544b8af86df34f4b190e4b（未切换、未提交源码）
本包仅新建本报告；未写源码、未提交、未启停任何服务、未读 Key/.env/账本、未发真实或付费请求。
标注约定：**事实**＝已读源码或已存在测试可证；**推断**＝基于源码推理但未运行验证；**未知**＝需实测。

## 1. 已验收输入

| 组件 | 版本 | 证据 |
| :--- | :--- | :--- |
| Python/frontend/driver | `m2-zcode` @ `95d0e83` | `m2-z3-codex-final-20261111.md` TECHNICALLY_ACCEPTED（合成组合） |
| M2-D1 插件 | `m2-deepseek` @ `5a2af6b` | `m2-d1-codex-final-20261110.md` |
| Java 业务桥 | `m2-java-minimax` @ `40936d7` | `m2-j1-codex-final-20261107.md` |
| 原 Harness | `Deepseek Harness` @ `ddefc45` | 只读，tracked 源码无修改 |

**事实（终验范围）**：M2-Z3 只证明 原 Harness → 插件 → driver → Python ControlWorker → **合成 Java 形状响应** → 二次模型请求。终验报告明确"不是实际 Java HTTP/网页/账号/真实付费模型全链"。Java 测试与原 Harness 链目前分离。

## 2. 检查项与出处

### 2.1 Java 身份/token/四 READ 路由与 H2 方案
- **事实（路由）**：`backend/src/main/java/com/moxiao/studypilot/agent/api/HarnessBusinessController.java:30` 前缀 `/api/harness/business`；`/identity`（:47）、`/tools`（:56）、`POST /tools/{toolName}/invoke`（:63）。owner 取自 `@AuthenticationPrincipal AuthenticatedUser`，禁止 ownerId/requester/identity/url/effect/token 顶层字段（:33-35、:79-89）。
- **事实（白名单/错误）**：`HarnessBusinessService.java:22-26` 四项只读；`validateAccess` 区分 `ToolNotFound`(404)/`ToolAccessDenied`(403)；`invoke` 保留底层异常（5xx），参数错误 400。
- **事实（现有测试）**：`backend/src/test/java/com/moxiao/studypilot/agent/api/HarnessBusinessControllerTest.java` 使用 `@SpringBootTest` + `@AutoConfigureMockMvc`（:34-35）——**进程内 MockMvc，非真实 HTTP 端口**，覆盖 401/403/400/双用户隔离/额外字段拒绝。`register()`（同文件）通过 `POST /api/auth/register` 拿 `accessToken`，是最省事的合成账号来源。
- **事实（H2 配置）**：`backend/src/test/resources/application.properties` 已是 `jdbc:h2:mem:studypilot;MODE=MySQL`、`ddl-auto=create-drop`、`flyway.enabled=false`。**可零成本复用**，不碰真实 MySQL。
- **事实（随机端口先例）**：同树 `AgentFacadeControllerTest`/`AssistantFacadeContractTest` 仅 `WebEnvironment.MOCK`；`grep RANDOM_PORT` 命中 `auth/api/UnknownApiSecurityIntegrationTest.java` 等（存在使用先例，需实读确认 `@LocalServerPort` 用法）。
- **缺口**：现无"真实随机端口 + 真实鉴权过滤器 + H2 合成数据"的业务桥 HTTP 测试。这是 R-Z4-1 的核心补测点。

### 2.2 Python 业务客户端/绑定/epoch/API/worker source 到 Java 的实际接线
- **事实（生产固定 8081 + 显式测试端口守卫）**：`agent-service/app/integration/business_client.py:65-77`。`_allow_test_port=False` 时强制 `http://127.0.0.1:8081`；`=True` 时仍拒绝 8080 与非回环。**守卫不得放松**：集成测试若指向随机端口，必须显式 `_allow_test_port=True` 且注入到 `create_app(business_client=...)`，而不是改默认值。
- **事实（绑定即真实消费）**：`app/runtime/business_binding.py:50-96` 的 `bind()` 会真实调用 `client.identity(token)`（:60）**和** `client.tools(token)`（:66），并校验 `allowedTools`；epoch 在 :85-90 轮换（unbind/换账号新 generation，同 token 复核保持）。
- **事实（API 入口）**：`app/api/main.py:104-125` 支持注入 `business_client`/`business_binding_manager`；`:179-180` 挂到 `app.state`；`:436-472` `_authorize_session` 对绑定会话强制 `x-studypilot-business-token` 并 `bind(expected_owner=...)`；`:747-775` create 时解析 `body["businessSource"]`；`:357` 取自 `rec.extra["businessSource"]` 传 worker。
- **事实（worker 侧）**：`worker.py:61-71,77-78,149,159,173,209`：`business_source` 校验白名单、写入 control 行 + driver 行 + 子进程 env `STUDYPILOT_BUSINESS_SOURCE`。
- **缺口/断点**：Python 侧真实 HTTP 只有一个 **Python 写的 `HTTPServer` 假服务**（`tests/integration/test_business_client.py` 的 `MockJavaServerFixture`，18081 端口）。**从未把真实 Spring 进程接到 `JavaBusinessClient`**。这是 R-Z4-2 的核心补测点：必须让 `JavaBusinessClient(_allow_test_port=True)` 指向真实 Spring 随机端口，经 `create_app(business_client=real_client)` 走真实 `_authorize_session`→`bind`→`worker._handle_business_request`→真实 HTTP，不得用 FakeControlWorker 或直接赋值 `app.state.business_binding` 冒充。

### 2.3 网页登录 token → 业务绑定头 → java-real 会话
- **事实（token 透传）**：`web/src/modules/floating-agent/floatingAgentClient.ts:172-188` `setBusinessTokenSupplier` + `businessHeaders()` 仅向回环目标加 `X-StudyPilot-Business-Token`；`:197,212,351` 用于 snapshot/POST/SSE。`floatingAgentStore.ts:85-88` 由 `useAuthStore().accessToken` 供给，`isDevSynthetic` 时返回 null。
- **事实（会话模式）**：`floatingAgentStore.ts:96` 默认 `offline-mock`；`:371-373,402-404,629-631` 仅在服务 `accessMode==='local-direct'` 时切到 `deepseek-official`。
- **关键缺口（事实，源码直接可证）**：`floatingAgentClient.ts:283-288` 的 `createSession` 请求体**从不发送 `businessSource`**。因此后端 `main.py:748` 的 `requested_source` 分支永远走 `else`（:766-767），按"有 token 即 java-real"推断。前端无法显式声明来源，与 M2-Z3 的显式来源契约不一致。这是 R-Z4-3 必须补的最小改动（前端加 `businessSource` 字段，并由 store 依可信来源传值）。
- **事实（launcher fixture 固定）**：`scripts/official_trial.py:150,168,172` 生成 profile 与 env 均硬编码 `synthetic-fixture`。**因此现有官方试用 launcher 无法产出 java-real 会话**——这不是"配置变化即可"，需源码级新增（例如显式 `--business-source` 参数或按会话来源覆盖），仍受 8081 + 绑定 + Key 门禁约束。属 R-Z4-3 的 launcher 变更点，须由 Codex 决定是否在下一包授权。

### 2.4 覆盖矩阵（已有 vs 必须补）

| # | 场景 | 现有证据 | 结论 |
| :--- | :--- | :--- | :--- |
| 1 | 正常路线→节点（真实 HTTP） | 插件/链用**合成 stub**；Java 用 MockMvc | **须补**：真实 Spring 随机端口 + 真实 `JavaBusinessClient` |
| 2 | 空/null/truncated | `test_business_client.py` 覆盖信封 null/truncated（假服务） | 可复用逻辑断言，**须补**真实 Spring 返回路径 |
| 3 | 401/403/404/5xx | Java `HarnessBusinessControllerTest`（MockMvc）+ Python client 分类单测 | 两段各自有证据，**须补**跨段真实 HTTP 串联 |
| 4 | 两用户隔离 | Java 测试双账号（MockMvc） | **须补**经 Python binding expected_owner 的 403 真实链路 |
| 5 | 解绑后在途响应失效 | M2-Z2/M2-Z3 epoch + 在途校验单测（stub） | **须补**真实 HTTP 下的在途/解绑证据 |
| 6 | fixture 零 Java 请求 | M2-Z3 链 `fixture_turn_completed_without_java_rpc`（真实 CLI） | **可复用**；真实 Spring 下建议再加一次计数断言 |
| 7 | 网页 token→绑定头 | 前端单测 `businessTokenHeader.spec.ts`（fetch 拦截） | **须补**端到端（真浏览器/最小集成 500 级不做，至少集成 HTTP 断言头） |

**事实**：场景 1-5 的"Java 侧"与"Python 侧"证据目前**分处两棵树、两套测试**，没有任何一条测试同时持有真实 Spring 进程与真实 `JavaBusinessClient`。这是 M2 当前无法声称"网站可读真实业务"的唯一根本缺口。

## 3. 下一编码包建议（M2-Z5）

**主 Owner：ZCode（原会话）**，路径 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-zcode`，分支 `codex/harness-m2-zcode`，基线 `95d0e83`。

**文件边界（建议）**
- 新增 `agent-service/tests/integration/java_business_stub_server.py` 或复用 `m2-java-minimax` 的 Spring 随机端口启动器（外部进程）——优先**启动真实 Spring**而非再造假服务。
- 新增 `agent-service/tests/integration/test_m2_z5_real_java_http.py`：`JavaBusinessClient(base_url=真实随机端口, _allow_test_port=True)` → `create_app(business_client=..., business_binding_manager=...)` → 真实 `_authorize_session`/`bind` → `ControlWorker._handle_business_request` → 真实 HTTP。
- `web/src/modules/floating-agent/floatingAgentClient.ts` + `floatingAgentStore.ts` + 对应测试：为 `createSession` 增加显式 `businessSource`。
- `agent-service/scripts/official_trial.py`：按 Codex 决定新增显式来源参数（不改默认 fixture、不放松 8081/Key/绑定）。
- 报告 `docs/verification/harness/m2-z5-*.md`。

**依赖与协作（避免无意义并行/双写契约）**
- Java 侧只读：M2-Z5 **不得**改 `m2-java-minimax`；若需 Spring 测试支持（如新增随机端口 profile），由 Java Owner（MiniMax）单独小包交付并先验收，ZCode 只消费其结果。**不双写**同一契约。
- 原 Harness 只读，不新增 Agent 并行编码。

**必须补的隔离合成测试（最小集）**
1. 真实 Spring 随机端口（H2 MySQL 模式，随机账号经 `/api/auth/register`）→ 真实 `JavaBusinessClient` 取 identity/tools/invoke。
2. 正常路线→节点（动态 nodeId 来自真实 Java 响应）+ 空/null/truncated。
3. 401/403/400/5xx 分类经真实 HTTP。
4. 两用户隔离（Bob 的 token 访问 Alice 会话 403）。
5. 解绑后在途响应不发布 ok=true。
6. fixture 模式真实 Java 请求计数为 0。
7. 前端 `createSession` 显式 `businessSource` 单测 + 头透传断言。

## 4. 完整用户试用前置门禁（需用户/Codex 明确批准，本包未执行）

- **现有 8116/5186 与内存 Key**：目前由 Codex 管理；真实试用前必须显式列明停启顺序、校验新实例健康后旧实例回退方案。
- **真实数据**：需用户明确批准"读取其真实学习路线/任务/掌握度"；本包与 M2-Z5 默认只用 H2 合成账号。
- **付费模型**：真实试用会触发真实 DeepSeek 调用与 5 元账本消耗，必须单独批准；本包与建议包均不发起。
- **可回退方案**：保留当前 8116 实例与内存 Key 不动，新实例独立端口/独立账本副本验证，验收后再切换；任一步失败回退到现有 8116。
- **仍需源码变更**：前端 `businessSource` 显式化与 launcher 来源参数（见 2.3），未完成前不能接真实业务读取。

## 5. 结论

- **READY（只读预检完成）**：缺口已定位到具体文件与行号，最小合成验证方案与 Owner 边界已给出。
- **有界阻塞（需决策/授权）**：① 前端 `createSession` 缺 `businessSource`；② launcher 硬编码 fixture 无法产 java-real；③ 真实 Spring↔Python 的 HTTP 串联测试缺失；④ 真实试用需用户批准数据/付费/重启。
- 未做：任何源码修改、提交、服务启停、真实/付费调用、读取 Key/.env/账本、真实库访问。

READY_FOR_CODEX_M2_Z4
