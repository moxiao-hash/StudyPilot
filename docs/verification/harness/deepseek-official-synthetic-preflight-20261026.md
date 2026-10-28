# DeepSeek 官方 API 与合成数据接入预检报告（2026-10-26）

状态：**预检报告完成，待用户预算审批与实施授权。**
任务标识：`deepseek-official-synthetic-preflight-20261026`
工作树：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`
分支：`codex/harness-m1-zcode`
基线 HEAD：`e86f5139df0eac226dd9bb4b89d5289632df02ff`
状态声明：**本阶段为纯只读预检报告。未修改生产代码，未调用真实 API，未接触任何模型密钥，未重启或停止服务，未触碰用户试用会话，不 push/merge/deploy，不提前启动 M2。**

---

## 0. 现场状态与基线核对

| 核对项 | 实际值 |
| --- | --- |
| Primary cwd | `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode` |
| Git branch | `codex/harness-m1-zcode` |
| 当前 HEAD | `e86f5139df0eac226dd9bb4b89d5289632df02ff` |
| 未提交工件 | 仅既有 `backend/mvnw.cmd`（CRLF 行尾差异，未触碰、未提交） |
| 锁定 Harness 源仓 | `/Users/moxiao/Desktop/Deepseek Harness`（HEAD `ddefc45fbc7f8e46dd73185e68295696d1297887`，版本 `0.1.6-alpha.2`，无 tracked 修改） |
| 对端已交付插件 | `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek/agent-plugins/studypilot`（HEAD `208fd5ebebf3720583adfe74cc4d0967acb5c7b3`） |
| 运行中本地服务 | `agent-service` uvicorn PID `26327`（端口 8100）；`web` vite PID `26834`（端口 5173） |

已完整阅读正式设计 `docs/superpowers/specs/2026-10-08-studypilot-harness-integration-design.md` §5/§7、实施计划 `docs/superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md` M2 节、任务卡 `docs/dispatch/deepseek-official-synthetic-preflight-20261026.md` 以及锁定 Harness 源码。

---

## 1. 官方 API 与锁定 Harness 适配器能力核对

依据 DeepSeek 官方文档（`https://api-docs.deepseek.com/`，2026-10-26）与锁定 Harness 原仓（`packages/llm/llm-deepseek/`）源码核对结果如下：

### 1.1 接口端点与协议兼容性（关键发现）
- **官方端点**：`https://api.deepseek.com`
- **协议分支事实**：
  - 源码位置：`packages/llm/llm-deepseek/src/config.ts:81, 104-107`
  - Harness `llm-deepseek` 插件支持两种协议：`chat-completions` 与 `messages`。其默认值是 `messages`，解析出的默认 URL 为 `https://api.deepseek.com/anthropic`；
  - **重要技术风险与必须配置**：DeepSeek 官方线上标准生产接口遵循 OpenAI 兼容格式（`POST https://api.deepseek.com/chat/completions`），对应 Harness 内部的 `protocol: chat-completions` 分支；若使用默认 `messages` 分支会因请求发往非公开的 `/anthropic` 路径而失败。因此，**在接入 DeepSeek 官方 API 时，必须显式在配置中锁定 `protocol: chat-completions` 与 `baseURL: https://api.deepseek.com`**，绝不能依赖插件默认值。

### 1.2 模型选择：推荐先使用 `deepseek-flash`
- **官方当前模型**：
  - `deepseek-flash`（DeepSeek-V3 / V4.1 Flash）：官方标准高并发高速通用模型，支持流式 SSE、JSON 结构化模式、`tools`（Function Calling）与系统提示词；
  - `deepseek-v4-pro`（DeepSeek-V4-Pro / Reasoner）：官方推理专精模型，在输出最终正文前输出 `reasoning_content`（思考 Token）。
- **锁定 Harness 适配器支持度**：
  - 源码位置：`packages/llm/llm-deepseek/src/protocols/chat-completions/translate.ts:17-72`
  - `translate.ts` 已经实现了对 `reasoning` 与 `text` 双重 block 的解析，并将 `completion_tokens_details.reasoning_tokens` 映射到 `TokenUsage.reasoningTokens`；
  - **推荐策略**：首阶段合成数据试用**优先接入 `deepseek-flash`**。原因在于 `deepseek-flash` 首字耗时（TTFT）更短、官方资费最低、Tool Calls 延迟低，完全满足“当前进度 / 下一步 / 30分钟安排”的合成事实读取与总结；后续如需长推理再评估切换 `deepseek-v4-pro`，避免首步引入思考模式带来的时序不确定性。

### 1.3 工具调用（Tool Calls）与流式事件
- 源码位置：`packages/llm/llm-deepseek/src/protocols/chat-completions/adapter.ts:166-230` 及 `translate.ts:74-95`
- 适配器在流式输出中接收 `delta.tool_calls`，按 `callId` 状态机拼装参数，发出 `{ type: 'block-start', blockType: 'tool-call' }`，终结时发出 `{ type: 'finish', reason: { kind: 'tool-calls' } }`；
- Harness 核心循环 `AgentLoop` 会自动执行注册工具并将工具结果组织进下一步 messages，再次向 DeepSeek 发起生成，产出最终文本。此链路与 M1 mock 跑通的工具循环机制完全同构，零业务循环入侵。

---

## 2. 数据流与文件 Owner 拆分方案

坚持微内核与单一 Owner 职责划分，不修改他端生产文件，不篡改锁定 Harness 核心：

```
[前端 Vue 悬浮面板] 
       │ (仅在开发环境且显式试用下激活)
       ▼ HTTP POST /prompt (带 messageId)
[FastAPI agent-service] 
       │ 1. 校验 owner 身份与配额
       │ 2. 从受控 SecretStore 读取会话专属凭据
       │ 3. 构造干净子进程环境变量（剔除 os.environ 泄露）
       ▼ NDJSON stdio 桥 (worker_driver.mjs)
[真实 dsh Worker 进程 (node bin.js --profile m1_deepseek_official)]
       │
       ├── @deepseek-ai/dsh-base + dsh-sdk-app (完整 sdk 派生 profile)
       ├── @deepseek-ai/dsh-llm-deepseek (protocol: chat-completions, 官方 endpoint)
       │         │
       │         ▼ HTTPS fetch (仅流向 https://api.deepseek.com)
       │      [DeepSeek 官方 API 服务]
       │
       ├── @studypilot/m1-control (DeepSeek 插件: 4 个合成只读工具)
       └── @studypilot/m1z1-worker-driver (ZCode 驱动: NDJSON 桥 + 行缓冲)
```

### 2.1 Owner 文件清单与分工

| 责任端 | 文件路径 | 职责与变更说明 |
| --- | --- | --- |
| **ZCode** | `agent-service/app/integration/worker.py` | 1. **彻底剥离 `**os.environ`**，构建仅含白名单基础环境变量的干净最小环境；<br>2. 动态注入从受控 SecretStore 读取的 `DEEPSEEK_API_KEY`；<br>3. 组装 `dsh-profile-m1-official` 配置文件。 |
| **ZCode** | `agent-service/app/api/main.py` | 1. 增加 `/agent/v1/settings/key` 密钥写入与脱敏状态读取接口；<br>2. 增加每会话与单日请求硬上限计数守卫；<br>3. 缺 Key 时立即返回 401 失败关闭，禁止静默回退。 |
| **ZCode** | `agent-service/app/runtime/secret_store.py` (新增) | 内存级受控 SecretStore（单 owner 隔离，仅开发模式驻留，支持脱敏展示，不入磁盘）。 |
| **ZCode** | `web/src/modules/floating-agent/floatingAgentStore.ts` | 增加模型标识与脱敏状态管理，支持用户在面板中录入/查看 Key 状态；调用端点失败时如实展示官方错误码（401/429/500）。 |
| **ZCode** | `web/src/modules/floating-agent/FloatingAgentHost.vue` | 状态标签由“离线演示 · 合成数据”更新为“**真实模型 · 合成数据模式**”；工具明细保持彻底隐藏（仅日志保留）；常驻 Stop 按钮与错误横幅保留。 |
| **ZCode** | `web/src/services/devSyntheticAdapter.ts` | 维持本地回环与开发环境三防线守卫，拦截 `/api/**`，保证零真实数据库访问。 |
| **ZCode** | `agent-service/tests/integration/**` (新增单测) | 补充环境变量洗脱单测、缺 Key 拒绝单测、脱敏单测、假 Gateway 401/429 容错单测。 |
| **DeepSeek** | `agent-plugins/studypilot/cordis.patch.yml` | 开启 `llm-deepseek`（解除 disabled），配置 `protocol: chat-completions`、`baseURL: https://api.deepseek.com`、`model: deepseek-flash`；保持 shell/network/coding 禁用。 |
| **DeepSeek** | `agent-plugins/studypilot/src/index.ts` | 确认插件已注册的 4 个合成只读工具与领域 Section 正常挂载到 `deepseek-official` 路由上。 |

### 2.2 原证据复用与预计验证时间
- **可复用原证据**：
  - H01 运行时轨迹校验器（`scripts/harness/runtime-contract.mjs`）；
  - NDJSON 驱动行缓冲器（`agent-service/tests/integration/test_line_buffer.mjs`，6/6 PASS）；
  - 4 实例配额准入与 `sessionStorage` 会话复用机制；
  - 4 个只读合成工具（Roadmap/Task/Mastery）fixture 与执行账本；
  - 正式构建产物排除扫描测试（`productionBundleBoundary.spec.ts`）。
- **预计验证时间**：
  - ZCode 端单测与干净环境改造：**40 分钟**；
  - 与 DeepSeek 插件配置联调（离线 fake gateway）：**30 分钟**；
  - 用户批准预算并录入真实 Key 后的真实连通性测试：**15 分钟**。

---

## 3. 独立服务端配置与密钥安全隔离方案

### 3.1 环境变量继承安全漏洞与修正方案（核对 `worker.py` 现状）
- **现状风险**：当前 `agent-service/app/integration/worker.py:128` 使用了 `**os.environ`，导致宿主机开发环境中可能存在的各类敏感环境变量（如系统全局 `OPENAI_API_KEY`、`AWS_*`、`GITHUB_TOKEN`、内部代理密码等）被子进程无差别继承；
- **修正方案**：实施**最小环境白名单机制**，抛弃 `**os.environ`，仅提取 OS 必需字段：
  ```python
  clean_env = {
      "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"),
      "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
      "LANG": os.environ.get("LANG", "zh_CN.UTF-8"),
      "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),  # Windows 兼容
      "DSH_HOME": str(home),
      "DSH_STUDYPILOT_PROJECTION_DIR": str(projections),
      "DSH_TELEMETRY_DISABLED": "1",
      # 仅注入通过受控 SecretStore 认证的单个会话密钥，不继承任何环境默认值
      "DEEPSEEK_API_KEY": resolved_key_for_session,
  }
  ```

### 3.2 密钥全生命周期隔离设计
1. **来源控制**：
   - 禁止从桌面 `~/.dsh/`、当前项目 `.env`、Java 配置文件或 shell 环境中隐式回退或窃取默认 Key；
   - 必须由测试者在开发页面显式录入，或通过专用受控启动环境变量 `STUDYPILOT_DEV_DEEPSEEK_KEY` 单向注入开发内存；
2. **传输与存储隔离**：
   - 前端表单在提交点击后立即清空内存字段；
   - 密钥仅在 `agent-service` 进程内存中持存，绝不写入 SQLite、MySQL、events.jsonl、前端 sessionStorage 或日志输出；
   - API 查询密钥状态仅返回脱敏信息（例如 `{ "configured": true, "preview": "sk-****...a1b2", "provider": "deepseek-official" }`）；
3. **缺 Key 失败关闭**：
   - 当会话未绑定有效密钥时，创建会话或发送提问立即返回 HTTP 401 `UNAUTHENTICATED: No API key configured for provider deepseek-official`；
   - **严禁静默降级为 mock**：绝不能在真实模式下因缺 Key 假装成功返回 mock 预置答案，避免误导使用者。

---

## 4. 费用与有界消耗控制方案

在完整 M2 Java 账本（`AgentLedgerService`）未交付前，必须建立开发环境的**硬性防护栏**，防止模型死循环或并发请求产生意外费用：

### 4.1 首次联调硬性消耗上限

| 维度 | 硬上限阈值 | 触发后动作 |
| --- | --- | --- |
| **单请求输出 Token** | `maxTokens: 2048` | Harness 自动在 2048 Token 处截断并发出 `finish_reason: length`，投影为 `MAX_TOKENS(ok=false)` |
| **上下文历史容量** | `contextWindow: 16384` | 超过 16k Token 时触发压缩或拒绝，杜绝全量历史导致输入费用激增 |
| **单轮工具迭代次数** | 最多 **3 次迭代** | 超过 3 次迭代强制终止该轮推理循环，防止工具循环死锁 |
| **会话总轮次** | 最多 **5 轮对话** | 超过 5 轮要求用户点击“新建会话”重置历史 |
| **开发总请求次数上限** | 单进程累计最多 **20 次网络调用** | 达到 20 次后主动熔断并报 `BUDGET_EXHAUSTED`，需人工重启确认 |
| **单次请求网络超时** | `timeout: 30s`，空闲流超时 `15s` | 超时自动中断 fetch 连接并发送 `cancel` |
| **失败重试策略** | 429 或 5xx 最多重试 **1 次** | 间隔 2 秒；重试失败直接返回错误，不持续轮询 |

### 4.2 费用测算（以 deepseek-flash 官方定价为准）
- **官方资费**：输入约 1.0 元/百万 Token（命中缓存 0.1 元/百万 Token）；输出约 2.0 元/百万 Token；
- **试用测算**：
  - 跑通完整两轮对话（Q1 进度 + Q2 30分钟）预计消耗：输入约 4,000 Token，输出约 800 Token；
  - 单次完整测试花费约为 **0.005 元人民币**；
  - 20 次请求硬上限总花费预计**不超过 0.10 元人民币**；
- **阻塞声明**：尽管单次花费极低，但根据任务卡红线，**在用户在对话中明确回复批准首次联调的费用预算（例如确认单日上限 1.00 元）之前，严禁向官方 API 发送任何真实的 HTTP 请求**。

---

## 5. 工具与出口安全边界审计

为确保真实模型调用期间绝对安全，保持如下白名单与禁用约束：

1. **白名单只读工具（4 个）**：
   - `roadmap.current.get`：只读路线紧凑投影；
   - `roadmap.node.get`：只读知识节点详情；
   - `learning.tasks.list`：只读任务状态与估时；
   - `assessment.mastery.list`：只读掌握度记录；
   - **数据源依然使用合成数据（synthetic fixture）**，不向真实 Java 后端或 MySQL 数据库查询任何用户生产记录。
2. **绝对禁用的高危能力（由 Cordis Patch 锁定整行关闭）**：
   - 禁用任何形式的业务写入工具（创建/修改/删除路线、打卡、提交测验、接受成果）；
   - 禁用所有 Shell/CLI 执行插件（`subprocess`, `jobs`, `sandbox`）；
   - 禁用任何联网搜索与抓取插件（`web-search`, `web-fetch`, `mcp-resources`）；
   - 禁用子 Agent 派发与 PTC 运行时（`subagent`, `ptc-runtime`, `workflow`）；
   - 严禁模型自报 URL、外部 IP、Owner 授权或数据库连接串。

---

## 6. 测试矩阵与验收方案

### 6.1 阶段 A：离线 TDD 验证（先红后绿，使用假 Gateway / 离线断言，不花一分钱）
1. `test_worker_env_scrubbed`：断言 `build_worker_command` 产生的环境变量中不存在宿主机 `os.environ` 的额外敏感 key；
2. `test_missing_key_returns_401`：未设置 Key 时，发起对话返回 401 `UNAUTHENTICATED`，断言响应不含 mock 数据；
3. `test_settings_key_masking`：测试端点存储与读取，断言返回给前端的仅为脱敏掩码，原密钥不泄露；
4. `test_gateway_401_invalid_key`：使用本地 mock HTTP 模拟官方 401 报错，验证前端悬浮面板准确展示“API Key 无效或未授权”；
5. `test_gateway_429_rate_limit`：模拟官方 429 限流，验证重试一次后诚实报错，不假死；
6. `test_real_tool_loop_with_wire_format`：使用本地仿照 DeepSeek Wire 的 OpenAI chunk 格式，验证模型发出的 `tool_calls` 正确被插件捕获、执行合成工具并完成最终回复；
7. `test_real_stop_cancels_stream`：在流式生成中发送 Stop，验证底层 HTTP 请求连接被即时 abort，且后续能正常发起新对话。

### 6.2 阶段 B：真实 API 连通性冒烟（用户确认费用并录入 Key 后）
1. **冒烟探针**：在命令行或独立测试中向 `https://api.deepseek.com/chat/completions` 发送单条最小心跳（`prompt: "pong"`），验证官方握手、`deepseek-flash` 模型可用、`usage` 报告正常、账户余额可读；
2. **业务页（`/dashboard`）端到端演示**：
   - 打开真实 `/dashboard` 业务页；
   - 发送“我现在进度怎样？”，观察真实官方模型输出，验证其消费合成工具 `roadmap.current.get` 与 `roadmap.node.get` 的事实并生成流畅分析；
   - 追问“今天只有三十分钟呢？”，验证模型正确理解 30 分钟是用户给出的时间限制，并推荐合成任务；
   - 期间点击 Stop 验证实时截断并显示 `终态：CANCELLED`；
   - 页面刷新验证 sessionStorage 会话复用无实例泄漏；
   - 记录该会话对应的请求总数、Token 总用量及预估花费（控制在 0.05 元以内）。

---

## 7. 预检结论与阻塞项说明

1. **核心兼容结论**：
   - 锁定版本原版 Harness（0.1.6-alpha.2）的 `llm-deepseek` 插件完全具备调用 DeepSeek 官方 API 的能力，但**必须显式配置 `protocol: chat-completions`** 才能走标准的 `https://api.deepseek.com/chat/completions` 接口；
   - 推荐使用官方 **`deepseek-flash`** 模型进行首期接入；
   - 当前工作树中的 `worker.py` 存在 `**os.environ` 泄露缺陷，已给出确切的最小环境白名单修复设计。
2. **当前唯一前置阻塞**：
   - **费用与调用授权待确认**：在用户明确批准单次联调的费用预算（建议设定硬上限 1.00 元人民币）并提供/配置测试 Key 之前，**暂不执行任何真实网络请求或代码变更**。

---

## 8. 纠错与勘误（2026-10-28 独立验收核对更正）

经 Codex 独立审阅（`deepseek-official-preflight-codex-review-20261028.md`）及官方文档复核，本预检报告存在以下三项技术认知事实偏差，特此澄清并作为实施阶段严格基线：

1. **官方端点公开性勘误**：
   - *原预检声称*：`https://api.deepseek.com/anthropic` 为“非公开/内部路径”；
   - *客观事实*：DeepSeek 官方正式对外公开提供 Anthropic 协议兼容端点（包含 `/anthropic/v1/messages`）。但鉴于本项目原版 Harness 中 `llm-deepseek` 的 `chat-completions` 协议在流式 Function Calling、Tool Use 及 Token 映射上最为完整和直接，本次接入仍显式锁定 `protocol: chat-completions` 与 `baseURL: https://api.deepseek.com`。
2. **定价与峰值费用测算勘误**：
   - *原预检声称*：`deepseek-flash` 官方资费固定为“输入 1.0 元/百万 Token、输出 2.0 元/百万 Token”；
   - *客观事实*：官方采用分时段阶梯定价。在高峰期（北京时间 08:30-00:30）无缓存时，输入单价为 **2.00 元/百万 Token**，输出单价为 **8.00 元/百万 Token**（低峰期为 1.00 / 2.00）。因此预算预留必须以最坏高峰无缓存峰值单价测算，单次调用最坏输入上界 + 2048 输出的理论极端支出上限约为 0.025~0.25 元，不能按 0.005 元低估。
3. **预算控制机制（进程内存 vs 原子持久存储）勘误**：
   - *原预检声称*：单进程累计 20 次网络调用（内存计数器）作为硬上限；
   - *客观事实*：进程内存计数器在 worker 崩溃、uvicorn 重载、重启或多 worker 并行时会被清零重置，无法防止累计超出 CNY 5.00 预算。实施阶段必须采用**文件级锁（`fcntl.flock`）与原子持久化账本（`TrialBudgetManager`）**，跨进程、跨会话、跨重启强制保证 `spent + reserved <= 5.00 CNY`。

---

**READY_FOR_CODEX_PREFLIGHT**

