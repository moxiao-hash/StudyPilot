# StudyPilot 离线 M1 原版 Harness 接入 DeepSeek 官方 API 实施与验证报告

**任务标识**：`deepseek-official-synthetic-implementation-20261028`  
**执行日期**：2026-10-28  
**工作树根路径**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`  
**分支**：`codex/harness-m1-zcode`  
**基线 HEAD**：`e86f5139df0eac226dd9bb4b89d5289632df02ff`  
**锁定上游基线**：
- DeepSeek Harness (`0.1.6-alpha.2`)：`ddefc45fbc7f8e46dd73185e68295696d1297887`
- StudyPilot 控制插件：`208fd5ebebf3720583adfe74cc4d0967acb5c7b3`
- 公共 H01 契约与 Java 规范：未触碰

---

## 1. 实施声明与安全边界合规性核对

1. **零外部网络与真实 Key 访问**：
   - 本次实施全过程**未发起任何外部真实网络请求**，未连接外部 `https://api.deepseek.com`；
   - 本地所有验证均通过线程级回环 Fake Wire 服务（`FakeWireServer`）模拟官方 SSE Wire 格式完成；
   - 未读取宿主机任何真实密钥文件，未接触系统真实凭据。
2. **上游固定提交零篡改**：
   - 锁定原版 Harness 仓（`ddefc45`）与 StudyPilot 插件仓（`208fd5e`）源码保持 100% 只读，无任何修改；
   - 官方能力通过 ZCode 运行装配 overlay 配置文件（`dsh-profile-m1-official.json`）动态引入 `llm-deepseek` 原生模块。
3. **合成数据与无写操作原则**：
   - 保持 4 个合成只读工具（`roadmap.current.get`, `roadmap.node.get`, `learning.tasks.list`, `assessment.mastery.list`）；
   - 业务数据源仅为 M1 预置合成数据，不触碰生产数据库，不执行写操作。
4. **既有服务与文件范围**：
   - 未全局 pkill 或重启用户运行中的服务（8100/5173 保持正常运行）；
   - 仅修改卡内允许的 ZCode Owner 路径文件，`backend/mvnw.cmd` 既有 CRLF 未暂存、未提交。

---

## 2. 核心架构与模块实现细节

### 2.1 持久原子预留预算管理 (`agent-service/app/runtime/trial_budget.py`)
- **固定批次**：`batch = deepseek-official-first-trial`；
- **硬性上限**：总预算累计最多 **CNY 5.00**，跨会话、跨 worker 进程、跨服务重启不可重置；
- **并发与持久原子性**：
  - 底层基于 `.run/trial_budget_deepseek-official-first-trial.json` 文件存储；
  - 核心读写逻辑使用 `fcntl.flock(f, fcntl.LOCK_EX)` 实施文件级排他锁，杜绝并发竞争超支；
- **预派发最坏预留与实际结算**：
  - 每次网络 dispatch 之前预留最坏情况费用（`0.25 CNY/dispatch`）；
  - `active_reservations` 追踪在飞预留；
  - 公式：`spent_cny + reserved_cny + requested_cny <= total_budget_cny`，超额抛出 `BudgetExhausted`；
  - `settle_usage` 在收到底层 `USAGE_REPORTED`（`prompt_tokens`, `completion_tokens`, `prompt_cache_hit_tokens`）时，按官方高峰阶梯定价（输入 2.00 元/M，输出 8.00 元/M，缓存命中 0.50 元/M）结算实际支出并释放对应预留差额；
  - 若调用异常/取消，释放在飞预留；若用量未知，保守扣减实际预留；
- **单测覆盖**：`agent-service/tests/runtime/test_trial_budget.py`（7 tests 100% PASS）。

### 2.2 本地受控瞬态密钥管理 (`agent-service/app/runtime/secret_store.py`)
- **纯内存隔离**：`DevEphemeralSecretStore` 仅在 Python 进程内存字典中持有 API Key，绝不落盘、不写入 SQLite/MySQL、不记入事件投影或日志；
- **按 Owner 隔离**：支持多租户隔离，本地开发固定为 `offline-demo`；
- **格式校验**：严格校验 `^sk-[A-Za-z0-9_-]{16,}$`；
- **脱敏状态查询**：对外接口 `get_status` 仅返回布尔值 `{ "configured": bool, "provider": "deepseek-official", "model": "deepseek-flash" }`，不返回明文或切片；
- **撤销即时阻断**：提供 `revoke_key(owner)`，撤销后立即清空内存，后续请求直接 401 拦截，并关闭该 owner 关联的活跃 worker；
- **单测覆盖**：`agent-service/tests/runtime/test_secret_store.py`（3 tests 100% PASS）。

### 2.3 Worker 子进程最小环境白名单 (`agent-service/app/integration/worker.py`)
- **彻底根除 `**os.environ` 泄露**：
  - 仅白名单继承 OS 基础运行必需项：`PATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TMPDIR`, `TMP`, `TEMP`, `SYSTEMROOT`, `WINDIR`, `NODE_PATH`, `HOME`, `USER`, `LOGNAME`；
  - 屏蔽所有宿主机 ambient 变量（`DEEPSEEK_API_KEY=""` 强置为空，防止隐式回退；禁用外部代理或云密钥隐式污染）；
- **装配配置 Overlay**：
  - 生成 `dsh-profile-m1-official.json` 运行时配置；
  - 显式激活 `@deepseek-ai/dsh-llm-deepseek`，锁定 `protocol: "chat-completions"`, `baseURL: "https://api.deepseek.com"`, `model: "deepseek-flash"`, `thinking: false`, `maxTokens: 2048`；
  - 将受控 SecretStore 中提取的密钥通过 `STUDYPILOT_DEEPSEEK_KEY` 单向注入子进程。

### 2.4 FastAPI 管理面与安全回环守卫 (`agent-service/app/api/main.py`)
- **回环保护与 Origin 校验**：
  - `/agent/v1/settings/key` 路由要求 Host 与 Origin 必须为本地回环（`localhost` 或 `127.0.0.1`）；
- **401 未认证与 409 配额耗尽断言**：
  - 创建官方模式会话时：若 SecretStore 无 Key，直接返回 401 `UNAUTHENTICATED`；若总预算耗尽，返回 409 `BUDGET_EXHAUSTED`；
- **网络 Dispatch 费用闭环**：
  - 每次发送 prompt 时先原子预留 0.25 CNY；收到 `USAGE_REPORTED` 事件后调用 `budget_manager.settle_usage`；
  - 终态结算后将账本状态实时刷新到 `/agent/v1/settings/key` 查询接口中。

### 2.5 前端开发试用面板与状态机 (`web/src/modules/floating-agent/`)
- **组件结构**：
  - `OfficialApiSettings.vue`：开发模式设置抽屉，提供离线 Mock 与官方 API 模式单选切换；
  - 官方模式下实时显示原子预算账本看板（总上限 ¥5.00、已消耗、剩余额度、调用次数）；
  - 提供 API Key 临时录入框（密码框），提交到服务端内存后前端变量立即清空，绝不存入 Pinia、`localStorage` 或 `sessionStorage`；
  - 提供一键“撤销密钥”按钮；
- **FloatingAgentHost.vue 诚实界面呈现**：
  - 顶部增加 ⚙️ 设置按钮；
  - 免责声明横幅动态识别状态：
    - 离线 Mock 模式：`离线演示 · 合成数据（M1 工程闭环，不使用真实模型/用户数据/付费 API/写操作）`；
    - 官方模式（未配 Key）：`真实模型试用模式（未配置 API Key，请点击右上角 ⚙️ 录入临时密钥）`；
    - 官方模式（已配 Key）：`真实模型 · 合成数据模式（DeepSeek-Flash + 离线合成数据，无真实账户与写操作）`；
  - 工具调用明细（Tool Calls）持续隐藏，仅由 store 保留审计日志；Stop 按钮与流式文本正常生效；
- **生产构建隔离验证 (`productionBundleBoundary.spec.ts`)**：
  - 14 项敏感模式串（含 `official-api-settings`, `api-key-input`, `deepseek-official`, `deepseek-official-first-trial`, `api.deepseek.com` 等）全面扫描 `dist/assets/*.js`，全部通过（ZERO LEAKS）。

---

## 3. 测试与验证事实汇总

### 3.1 Python 后端自动化测试 (`pytest`)
- 执行命令：`./.venv/bin/pytest agent-service/tests`
- **结果**：**48 passed in 24.13s (100%)**
- 关键覆盖：
  - `test_trial_budget.py`：原子预留、锁竞争、超额熔断、实际用量折算、进程重启恢复持久性（7 tests）；
  - `test_secret_store.py`：单 owner 隔离、脱敏预览、撤销清理（3 tests）；
  - `test_worker_protocol.py`：环境变量白名单清洗、敏感变量剔除、配置生成（7 tests）；
  - `test_official_wire.py`：Fake Wire 本地流式联调，验证 Bearer Key 校验、`deepseek-flash` 模型指定、Function Calling 触发合成工具 `roadmap.current.get`、两轮流式回答拼接、Stop 终止以及预算扣减结算（4 tests）；
  - `test_fastapi_basic.py` & `test_sessions.py` & `test_control_channel.py`：存量基础与生命周期单测（27 tests）。

### 3.2 Web 前端自动化测试 (`vitest`)
- 执行命令：`npm test`
- **结果**：**45 test files passed, 460 passed in 26.87s (100%)**
- 关键覆盖：
  - `web/tests/floating-agent/officialApiSettings.spec.ts`：模式切换、Key 录入后清空、脱敏展示、撤销操作（3 tests）；
  - `web/tests/floating-agent/FloatingAgentHost.spec.ts`：免责声明动态更新、设置展开、无障碍、工具日志隐藏、Stop 按钮（8 tests）；
  - `web/tests/floating-agent/floatingAgentStore.spec.ts`：运行模式状态机、Key 生命周期、消息与事件去重（9 tests）；
  - `web/tests/floating-agent/productionBundleBoundary.spec.ts`：生产包绝对隔离扫描（1 test）。

### 3.3 TypeScript 类型检查与生产构建
- `vue-tsc --noEmit`：**0 错误，全部类型通过**；
- `npm run build`：**271 modules transformed，打包成功**；
- 生产构建产物检查确认：所有 Floating Agent 与官方 API 试用代码均被 Vite 生产模式树摇剔除，无任何泄露。

---

## 4. 用户本机 Key 录入与试用启动指引

当本次离线验收通过且用户希望进行真实官方 API 联调时，按如下步骤操作即可：

1. **确认服务运行**：
   - 后端管理面：`cd agent-service && uvicorn app.api.main:app --host 127.0.0.1 --port 8100`；
   - 前端应用：`cd web && npm run dev`（访问 `http://localhost:5173`）；
2. **进入合成演示工作台**：
   - 访问 `http://localhost:5173/dashboard`，点击右下角悬浮球打开 StudyPilot Agent 悬浮窗；
3. **切换官方试用模式并录入 Key**：
   - 点击面板右上角的 ⚙️ 设置按钮；
   - 选择单选框 **“DeepSeek 官方 API (真实模型 + 离线合成数据)”**；
   - 在 API Key 输入框中输入测试使用的 DeepSeek 官方 API 密钥（格式 `sk-...`），点击 **“录入”**；
   - 录入后输入框立即清空，显示 `✓ 已配置 (服务端纯内存暂存)`；
4. **发起提问与验证**：
   - 可直接点击预置快捷问题（如 “我现在进度怎样？”、“下一步先学什么？”）；
   - 面板显示思考与流式回复，观察预算面板调用次数增加与剩余额度扣减；
   - 随时可点击 ⚙️ 面板中的 **“撤销密钥”**，服务端立即销毁内存凭据并关闭会话。

---

## 5. 结论与就绪状态

StudyPilot 离线 M1 针对 DeepSeek 官方 API（`deepseek-flash`）的接入改造已全部完成，代码与单测均已就绪，所有边界条件、持久原子预算管控（5.00 CNY 封顶）与生产隔离测试均已 100% 验证通过。

已就绪等待独立验收：
**READY_FOR_CODEX_OFFICIAL_OFFLINE**
