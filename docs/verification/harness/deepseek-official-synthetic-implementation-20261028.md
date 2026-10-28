# DeepSeek 官方合成试用：R-O1～R-O4 整改交付（2026-10-28）

任务：`deepseek-official-round1-remediation-20261028`。工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`，分支 `codex/harness-m1-zcode`，本轮基线 `31140454323334b1071a351ece4bb9ada0251ea5`。本文件替代该提交报告中的实现结论与启动说明；上一版本仍可通过 `git show 3114045:<本文件路径>` 查询。

## 事实纠正与范围

独立审查 `m1-integration/docs/verification/harness/deepseek-official-codex-round1-20261028.md` 及同名 JSON 的四个反例成立：旧实现两次真实 HTTP 仅记一次 dispatch，损坏 JSON 会恢复空预算，未 opt-in 的匿名 Key 写入成功，其他 localhost 端口可撤销调用者自报 owner 的 Key。上轮“所有边界 100% 通过”“多租户安全隔离”“每网络派发预留”“未知费用实际结算”等说法没有证据支持，撤回。旧 pytest48/Vue460 的通过仅代表当时测试集合，不能证明这些边界。

本轮仅使用假凭据、合成业务与本机临时 fake wire。没有读取真实 Key、调用官方接口、重启已有8100/5173、操作用户会话、push/merge/deploy 或改动 P004/协调文件。`backend/mvnw.cmd` 既有行尾差异未修改/暂存。没有重新进行浏览器人工试用，不把组件测试或 TestClient 原版 Harness 链路称为浏览器验收。上轮曾执行一次该 wrapper 的 checkout 操作，不能再声称整个历史从未触碰它；本轮保留现存差异。

上游固定不变：Harness `ddefc45fbc7f8e46dd73185e68295696d1297887`，版本0.1.6-alpha.2；StudyPilot 插件 `208fd5ebebf3720583adfe74cc4d0967acb5c7b3`。未改上游源码、Java 或 H01。

## R-O1：实际网络发送边界

`agent-service/app/integration/official_transport.mjs` 由 `worker.py:61` 组装为 `node --import .../official_transport.mjs <原CLI> --profile m1z1`。在任何 Harness 模块导入前安装全局 fetch 守卫，仍使用原生 llm-deepseek adapter 和原 Agent/tool 循环，没有另写 chat 循环。完整插件顺序继续为 base + sdk-app + m1-control + Owner 运行 overlay；实际文件是每会话 `home/profiles/m1z1/cordis.patch.yml`，不是旧报告所称 `dsh-profile-m1-official.json`。

每次 fetch 在完整请求检查后，先通过 NDJSON `budget` RPC 向 Python 请求独立 reservationId，获准才发送。`worker.py:304` 的 ControlWorker 将保留号绑定当前 worker/session，拒绝跨 worker 结算；stdin 写操作加互斥，`worker_driver.mjs` 接收 budgetResponse。main 已移除 prompt/USAGE_REPORTED 层账务逻辑。

发送边界固定官方 `https://api.deepseek.com/chat/completions`。测试可显式注入 `http://127.0.0.1:<临时端口>` 或IPv6回环 fake wire；没有从 HTTP 请求体、prompt、模型或环境 ambient 配置目标的通道。其余 fetch（搜索、files、遥测、库存、其他模型目标/路径/查询参数）拒绝；重定向 error；发出的头只含固定 Authorization、Content-Type、Accept，剥离归因及调用者头。SDK server、title、遥测、库存、网络工具等继续由原 accepted patch 禁用；压缩 header 请求显式拒绝，其他意外同目标请求仍必须通过同一完整守卫与逐请求预算。

输入要求：完整 JSON UTF-8最多48,000字节，最多64条消息、累计64个工具调用、最多4个指定合成只读工具，content为纯字符串；模型仅 deepseek-flash，thinking disabled，stream与include_usage必须开启，输出1～2048。未知顶层字段、多模态、其他工具、无限输出都拒绝。body包含system/tools/history。保守以每输入UTF-8字节不超过1token，另给16,000 token的消息/工具模板开销，取输入64,000 token上界：`64000×2/1e6 + 2048×8/1e6 = 0.144384 CNY < 0.25 CNY`。该界依赖已锁定text-only byte编码及有界模板；输入/模型/协议能力变化必须重验，不能静默放宽。provider retryPolicy显式normal/maxRetries=0；任何未来 fetch重试仍走守卫。30秒请求/流总超时、2MB响应流上限。

原始 SSE usage与本次 reservationId关联，仅HTTP成功且收到[DONE]后结算；不再从H01已拆分token事件反推。prompt_tokens包括cache hit，按prompt-hit计算miss，不重复减cache。缺失、负值、类型错误、cache矛盾、未知usage、HTTP错误、取消或超时均保留在飞占用，spent保持未知，不冒报实际花费。发送前已经aborted才允许显式notSent撤销槽位；fetch后不释放未知费用。预留与真实发送间崩溃可能保守多占一个槽，宁可阻断，不自动退费。

原版Harness测试工具循环第一问：2 HTTP = 2 dispatch，原始usage为80输入/25输出以及240总输入（50 hit+190 miss）/48输出，实际账本合计`0.000360 + 0.000789 = 0.001149 CNY`。同会话续问、Stop、明确新问、杀本测试worker后resume、旧messageId NO_OP、新问结束后：6 HTTP = 6 dispatch，spent=0.0035160、reserved=0.25。Stop竞态已修：cancel返回后重新读取当前状态，避免旧RUNNING快照覆盖已到达的TURN_FINISHED；更新旧“Stop后永久拒绝提问”测试以符合原契约。

## R-O2：账本失败关闭

`agent-service/app/runtime/trial_budget.py:46`默认固定主仓内部ignored路径：`/Users/moxiao/IdeaProjects/StudyPilot/.studypilot-runtime/trial_budget/deepseek-official-first-trial.json`。不随session、state_dir、worker、cwd、worktree改变。开发测试显式注入临时账本。服务不自动初始化预算。

只有对全新且经核对无旧批次的路径，显式`TrialBudgetManager(bootstrap=True)`能首次建立。正常启动`TrialBudgetManager()`要求既有有效账本、初始化marker和原锁文件。marker含ledger身份及锁inode/device，先fsync marker再写账本；损坏、丢失、旧schema、重复JSON字段、初始化中断、锁替换都失败关闭。不会自动迁移或重建旧5元预算。持久写采用同目录临时文件/fsync/replace/目录fsync；读改写持flock。

有限非负金额、固定总额5、batch/schema、预留/历史/汇总/dispatch一致性逐项校验。结算exact-cost重放幂等，未知ID/冲突拒绝；usage超过预留保留占用并持久冻结批次。unknown保留reserved，spent不变。最后¥0.25的六子进程竞争只有一项成功；跨重启保留占用；损坏/删除/非法字段/NaN/负数/总额篡改与并发结算等110个测试通过。

缺失/损坏恢复必须先核对历史账务并人工协调，不提供“删除即可重获5元”恢复指令。完全删除整个存储或回滚全部历史文件的恶意本机管理员不在本地开发文件账本的可信边界内；这不替代Java生产权威账本。

## R-O3、R-O4：显式开发授权与精确来源

`app/runtime/config.py:34` 的 OfficialTrialAccess默认关闭，只有明确ENABLED=1且完整有效本机策略才开启。每进程一个配置固定owner和独立随机本地控制token，token不是DeepSeek Key。所有Key状态/录入/撤销/退出、官方create/resume/prompt/stop/close/snapshot/events/range/SSE均校验Bearer控制token、真实回环peer、精确Origin及Host。匿名、错端口、缺Origin/null/路径/不同scheme/伪Host都拒绝。IPv6使用urlsplit/ipaddress，不按冒号截断；testserver没有默认特赦，仅测试显式注入允许testclient和testserver。

owner由服务端绑定。body/query/requester/identity若声明其他owner即403；前端官方操作不再发送合成owner/identity。撤销或替换Key立即kill关联官方worker，后续prompt/resume缺Key拒绝；退出还撤销当前控制授权，需新服务进程重新授权。Key纯服务内存，查询无切片；控制token留客户端模块内存、表单提交即清，不进Pinia/storage/URL/event。官方SSE改用fetch携带Authorization，mock继续原EventSource。33个真实API授权策略探针通过；前端补header-only、token清理、远端拒绝、SSE取消与表单授权测试。

前端仍受AppShell原DEV+loopback+isDevSynthetic门禁，普通登录及生产bundle无此入口。刷新后必须重新授权；官方sessionId不写sessionStorage，刷新不自动续官方会话，旧worker由原4实例/空闲机制处理。已知刷新用户气泡缺失保留。本轮没有宣称官方刷新自动恢复已验收。

## 可复现验证与证据

- 红：独立四反例JSON保持原样；新增transport测试在模块不存在时ERR_MODULE_NOT_FOUND；账本红测100失败/1通过后实现，替换锁回归单项红后转绿。随后真实链路发现Stop快照竞态、旧测试契约矛盾和前端授权未完成，均修正后复跑。
- `.venv/bin/pytest agent-service/tests -q`：最终189 passed，34.60秒。现存FastAPI/Starlette弃用警告不影响结果。
- `node --test agent-service/tests/integration/test_official_transport.mjs agent-service/tests/integration/test_line_buffer.mjs`：11 passed（transport5+原line buffer6）。包括真实回环fetch超时、目标/model/输出/多模态/超输入/压缩/未知字段拒绝、usage保留、重定向不重试。
- `npm --prefix web test -- tests/floating-agent`：9文件45 passed；`npm --prefix web run typecheck`通过；`npm --prefix web run build`通过271模块；新构建后productionBundleBoundary再跑1 passed。未重跑不受影响的整套旧Vue460，不能把它记成本轮结果。
- 原版Harness9场景证据保存在本Owner ignored目录 `.studypilot-runtime/official-r1-owner-evidence-20261028/`，每case `wire-summary.json`保留actualHttpRequests/ledgerDispatches/nativeSessionDispatches/金额/安全请求摘要，真实events/profiles/账本亦保留。工具循环主case `test_actual_http_count_tool_lo0`：6=6，spent0.0035160、reserved0.25。最后槽case先人为占用4.75，此测试准备记录不是真实HTTP；只比较增量1HTTP=1新dispatch，JSON中nativeSessionDispatches=1，账本总2包含准备占用，未混作实际发送。
- native产物扫描假Key未落入json/jsonl/yml/log。测试临时worker仅由TestClient所属registry管理，退出清理；不触及现有用户服务。未覆盖独立Codex证据JSON。

## 正确启动与本机入口说明（本轮未执行）

仅在独立离线审阅通过后由本机开发启动者安排新实例，不能直接重启8100/5173。模块没有`app`对象，旧`uvicorn app.api.main:app`不可用。正确factory为：在agent-service目录使用`../.venv/bin/uvicorn app.api.main:create_app --factory --host 127.0.0.1 --port <空闲端口>`。

需先核对既有批次历史及上面固定预算目录；首次确认为全新批次才单独运行`from app.runtime.trial_budget import TrialBudgetManager; TrialBudgetManager(bootstrap=True)`，不是每次启动都运行。发现任何旧账本/marker/lock或旧试用记录先协调，不能删除重置。本轮只初始化了各测试临时账本，没有初始化正式默认批次。

启动装配需明确设置：`STUDYPILOT_AGENT_RUNTIME_ROOT`（Owner ignored运行目录）、`STUDYPILOT_AGENT_STATE_DIR`、`STUDYPILOT_HARNESS_ROOT=/Users/moxiao/Desktop/Deepseek Harness`、`STUDYPILOT_PLUGIN_WORKTREE=/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek`、`STUDYPILOT_MOCK_REQUESTS`。授权需`STUDYPILOT_OFFICIAL_TRIAL_ENABLED=1`、`..._OWNER=<固定开发owner>`、`..._ACCESS_TOKEN=<新生成至少32ASCII随机字符>`、`..._ALLOWED_ORIGINS=http://localhost:<前端端口>`、`..._ALLOWED_HOSTS=localhost:<后端端口>`；后四项均使用完整前缀`STUDYPILOT_OFFICIAL_TRIAL_`。用本机交互方式传递独立控制token，不放VITE配置/文件/命令日志，不在这些变量中放DeepSeek Key。

前端单独空闲端口启动`npm run dev -- --host 127.0.0.1 --port <前端端口> --strictPort`，VITE_AGENT_API_BASE需指向精确已批准后端authority的`/agent/v1`。访问开发登录页`/login?trial=synthetic`，显式进入已有合成工作台后打开悬浮设置；先录入本地控制token完成授权，再选官方模式，最后由用户主动在新密码框录入Key。所有真实请求依旧等待独立审阅与用户本机步骤，本轮未执行。关闭面板不等于退出，退出合成模式/登出会撤销Key与授权。

本轮结论限于上述离线源码和探针；仍待Codex独立验收、浏览器试用与受控官方连通性，不宣称整个项目或生产门禁完成。

**READY_FOR_CODEX_OFFICIAL_OFFLINE_R1**
