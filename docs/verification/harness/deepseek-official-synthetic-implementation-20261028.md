# 真实 Agent 接线与诚实运行来源（agent-real-trial-zcode-20261028）

## 2026-10-29 依赖交接已完成（基线 f4e15ee）

已完整读取派发卡末尾补充和`agent-natural-codex-review-20261029.md/json`。Codex明确接受DSH `afb8b62e7848286e6a955cefc019f3cfe2d57732`后，worker、官方启动器、原进程测试同步精确更新该pin，Harness仍锁定`ddefc45fbc7f8e46dd73185e68295696d1297887`，校验未放松。下方前一提交“等待新pin/预检拒绝”的说明为历史，现由本段替代。

最终prompt装配没有system-prompt整行覆盖；驱动使用原`ctx.systemPrompt.section`追加单一`studypilot:runtime-source`段（order1100、非complete），只包含由Python装配写入的transport/provider/model与业务合成数据性质，不改上游通用问答策略。官方、FakeWire、Mock三种配置均严格校验，FakeWire明确“不是真实模型响应”，官方仅声明固定装配不等于请求成功。原生fake-wire测试实际截获adapter请求system文本，确认上游“一般知识问题直接用模型知识回答”“是否调用工具由你按问题意图自主判断”仍存在、新transport=fake-wire及provider/model正确、旧业务-only语句不存在。该证据仍是提示词结构/原loop证明，不是模型效果证明。

仅额外修改授权的`web/src/components/AppShell.vue`合成页banner：说明“业务页使用合成数据，无真实账户与数据库；模型连接状态请查看 Agent 实际运行来源”，不再静态断言未连接付费模型，导航/页面设计/激活门禁未改。测试先红：新pin与追加context2失败、banner1失败；实现后均绿。

正式账本只读预检使用下方既有官方启动命令（带`--preflight`），现 **exit0**：实际pluginCommit=afb8b62、固定https://api.deepseek.com/chat-completions、deepseek-flash、完整base+sdk-app+m1-control；状态configured-awaiting-ui-key、realProviderRequestVerified=false。未创建app/listener/worker，未录控制token或Key。正式批次总5、spent/reserved/dispatches均0；预检前后三工件SHA-256逐字节未变，且本轮所有工程测试预算使用tmp_path隔离：

| 正式工件 | 预检前后共同SHA-256 |
| --- | --- |
| deepseek-official-first-trial.json | 47bb3e2a958fd94c12c7e59458bb3e86f782f44b6d2c078ccf4673c2bb96792f |
| deepseek-official-first-trial.lock | e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 |
| deepseek-official-first-trial.initialized | d1ee202edb18ae3645b67b360cab8125e20e578f8ac42bca0763f090fad8bcf5 |

最终验证直接使用新DSH工作树，未再用历史208fd5e临时检出：后端完整 **258 passed / 36.69秒**；Node **11 passed**；受影响Vue **68 passed**；vue-tsc/Vite271模块构建通过，新构建productionBundleBoundary扫描1 passed。未运行官方模型请求或用户服务，未修改上游/Java/H01/模型配置/Key/正式账本/P004，无push/merge/deploy，既有wrapper差异未暂存。真实普通问答与多样问题效果仍需Codex安排用户本机录Key后在CNY5累计预算内验收。

**READY_FOR_CODEX_GENUINE_AGENT_WIRING**

## 前一提交交付与停点（2026-10-29，历史）

基线187540017abb91dccc2f1dc178231b0d95065a29，原m1-zcode树/分支。用户实际试用中的路线3/8固定回复来自FakeWire QA服务被协调器交付为试用页面，不归因于R-O5刷新修复，也不能用关键词FAQ修补。本轮只完成本Owner真实接线、来源标识和固定启动路径，不声称真实模型效果已经验收。历史R-O5报告留在下方，历史测试数量不代表本轮重跑结果。

### 实际来源而非模式/Key标签

- `app/api/main.py:208` `_runtime_binding` 从实际integration/worker_factory/base_url装配生成transport/provider/model/protocol/endpoint，持久绑定session及config；create/resume信封、snapshot与认证settings返回`runtimeSource`。snapshot保持原来源；resume拒绝来源缺失/变化，不能把旧FakeWire会话换接成官方会话。
- 四种transport：`offline-mock`为固定mock、`fake-wire`为loopback覆盖或测试worker_factory、`official`为固定官方装配、`unavailable`为装配缺失/非法。即使假Key、前端伪造runtimeSource、H01完成事件或FakeWire完整响应，也不能变成官方请求已确认。settings只有全局装配待Key/已配置状态，不借用别的会话成功证据。
- `worker.py:340` 专用request RPC绑定当前worker持有的reservation：attempt、response真实HTTP状态、complete/failed。只有已预留、实际响应2xx且完整流验证并正确结算后才允许complete；未绑定/未结算/非2xx完成被拒。`official_transport.mjs:80`保留逐HTTP预算、固定目标、纯文本/完整输入/输出边界、重定向拒绝和零自动重试。
- 原生adapter在[DONE]就返回，直接等EOF结算会被parser取消；已在原版Harness测试复现后修复：缓存含[DONE]最终块至底层EOF核验/结算完成，再交给原解析器，正常delta仍流式发送。未知usage/取消/超时保留占用，不冒报花费。
- UI的触发球、panel标签、横幅、设置统一使用同一来源标签：工程测试Fake Wire、官方接线等待Key、官方接线尚未确认请求、官方请求已确认、官方请求失败。`floatingAgentStore.ts:98`要求来源sessionId/config与当前会话相符，且官方provider/model/protocol/endpoint一致。不把mode+configured当作实际调用；来源不入storage，刷新后重新向服务端核验。TURN_FINISHED后只GET snapshot更新来源，不发模型请求。401/429保留错误/HTTP状态，不回固定答案。

### 原Harness与待DSH精确pin

删除worker.py中本Owner整段system-prompt覆盖，不新增普通问题模板、关键词路由或强制工具调用。原loop、SDK、控制插件、合成只读工具和安全禁用能力保持。上游persona由DSH Owner负责；历史208fd5e中仍有普通问答限制，本端没有另加override掩盖它。

接受pin仍为控制插件208fd5ebebf3720583adfe74cc4d0967acb5c7b3、Harness ddefc45fbc7f8e46dd73185e68295696d1297887。实际DSH Owner工作树目前为afb8b62e7848286e6a955cefc019f3cfe2d57732，未经本轮Codex精确指定，不自动接受。**当前正式启动预检失败关闭，等待Codex审过新DSH提交后派发精确pin。** 本端自身修复先提交。

### 固定官方启动路径（本轮仅运行preflight，未开服务）

新增唯一启动器`agent-service/scripts/official_trial.py:172`：隔离Python运行、剥离ambient配置、固定官方端点/协议/模型，完整原profile；禁止CLI改endpoint/model/pin/预算路径或注入test worker。检查真实builder的临时装配、无persona override、精确上游提交和干净代码，只打开既有稳定TrialBudgetManager()，不bootstrap/reset。控制token由不回显getpass录入，DeepSeek Key只能用户本机UI输入，不从宿主环境/旧服务读取。

启动器传`official_only=True`，官方试用服务拒绝默认mock创建、旧mock会话resume/prompt/读取等路径，防止页面默认mock选择导致fixture返回。用户先本机控制授权，再明确选官方接口配置及录Key；缺Key等待，不启动假回答。普通mock工程入口仍保留在原通用开发服务，不会被官方启动器使用。

可审查命令（18100需由操作者确认空闲；本轮未启动/重启任何用户服务）：

```bash
/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/.venv/bin/python -I \
  /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode/agent-service/scripts/official_trial.py \
  --dev --enable-official-trial --owner local-reviewer \
  --origin http://localhost:5173 --host 127.0.0.1:18100 --bind 127.0.0.1 --port 18100 \
  --harness-root '/Users/moxiao/Desktop/Deepseek Harness' \
  --plugin-worktree /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek \
  --runtime-root /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/official-trial/workers \
  --state-dir /Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/official-trial/sessions \
  --preflight
```

实跑结果exit1：`Official trial refused during assembly (requires accepted clean upstream pins; pending pins require Codex review).` 未创建app/listener/worker，未提示输入token或Key。精确pin审阅完成且preflight通过后，操作者才移除`--preflight`启动，并将开发前端`VITE_AGENT_API_BASE`指向`http://127.0.0.1:18100/agent/v1`，从`/login?trial=synthetic`进入现有合成工作台。本轮没有运行这一步，不改模型配置/Key/已有服务。

### 本轮验证事实

- 红：前端来源7例中6失败/1通过；后端来源5项及transport2项红；启动器缺失红，限制性persona注入回归红后绿。
- 最终后端：`STUDYPILOT_PLUGIN_WORKTREE=/var/folders/dh/wntx38ln18n5nksw2jwwlj380000gn/T/studypilot-accepted208-g_9ult3y/plugin .venv/bin/python -m pytest -q --disable-warnings agent-service/tests` → **256 passed，37.04秒**。
- 为保持旧精确pin，上述测试使用本机临时shared clone detached208fd5e，既有依赖symlink，只读原Owner源码，不新建永久worktree/不改DSH树。原native FakeWire工具循环2HTTP=2dispatch/2结算/reserved0，多轮Stop/resume6HTTP通过；来源始终fake-wire/engineering-test。**这些是工程链路证据，不是模型智能/自然问答效果证据**。
- Node transport+NDJSON：**11 passed**。官方确认正例用guard RPC/响应证据模拟，负例未绑定reservation/未结算/401/429拒绝；没有向官方发送请求。
- 启动器57项包含真实builder临时装配检查，但上游verifier/源码目录stub；app/uvicorn启动用mock，不能叫真实Harness启动证据。实际原Harness启动证据来自上面native fake-wire测试。
- 前端`npm --prefix web test -- tests/floating-agent` → **11文件68 passed**；来源8例、既有刷新15例全部保留。类型检查通过，Vite生产构建271模块通过；新构建后生产边界扫描1 passed，新来源标记也排除。
- CNY5固定批次、逐HTTP0.25预留、最小环境、Key与控制token纯内存、Origin/Host与owner授权均保持；预算文件未清理/初始化。缓存0.50元/M是本地保守计价，不是官方实际扣费；FakeWire费用数值是合成usage本地计算，真实官方请求仍0。

本轮未做真实模型多样问答/浏览器人工效果验收，未读真实Key，未重启既有8100/5173或操作用户会话，未改上游/Java/H01/P004/协调JSON，未push/merge/deploy。`backend/mvnw.cmd`既有差异未暂存。任务知识记录限本Owner报告，按派发边界不写P004主档案。

**READY_FOR_CODEX_GENUINE_AGENT_WIRING**

---

# 历史：DeepSeek 官方合成试用 R-O1～R-O5 整改（2026-10-28）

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
