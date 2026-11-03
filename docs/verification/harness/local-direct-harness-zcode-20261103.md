# 本机 Harness 直连 — 移除试用配对门槛（Owner 验收报告）

task_id: local-direct-harness-zcode-20261103
工作树: /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode
分支: codex/harness-m1-zcode
基线: 13f565e
完成提交: 本地提交于本工作树（未 push / 未 merge / 未 deploy）

## 1. 任务范围与权威边界

用户明确要求：去除比较码、手动批准、独立 Agent 配对与复制口令；此前“本机试用必须配对”的要求被本次新指令覆盖。最终成品也不包含这些配对流程，不作为未来正式产品功能重新加入。

- 由现有显式 `--dev --enable-official-trial` 本机启动器，通过新增 `--local-direct` 选择直连模式。
- 默认 `create_app` / 其他调用保持现有访问模式（legacy-token / pairing），**不**把整个项目 API 变公开。
- 保留：精确 Origin、精确 Host、真实 loopback peer、固定 server owner、Key 纯内存、原累计 ¥5.00 账本、原 Harness/插件 pin、业务合成只读及跨 owner/会话检查。
- 必须拒绝：缺失/错误 Origin、错误 Host、非本机 peer；不靠 CORS 替代服务端校验；不改为随机前端万能 token 或自动批准旧 pending。
- 删除：本机配对卡、比较码、手工口令、连接核验按钮、对直连模式的 60 秒反复核验门禁。
- 正常直连时只保留必要模型 Key 配置（原接口），默认真实官方模式；不得静默使用 Mock 回答。
- 未触碰：worker / transport / provider / pins / 预算实现 / Java 业务后端 / 依赖锁；未读真实 Key、未改模型配置、未发真实模型请求。

### 长期产品契约（必须记录）
最终成品不含比较码/手动批准/独立 Agent 配对。网站正常登录身份是正式用户入口，服务连接由系统处理；本任务只落地本机直连，不借此开放公网匿名访问，不扩展为部署或完整账号系统改造。正式部署沿用网站账号/服务身份方案，另阶段实现。

## 2. 实现摘要（仅卡内允许文件）

### 后端（访问边界集中分支）
- `agent-service/app/runtime/config.py`
  - `OfficialTrialAccess` 增加 `access_mode` 字段（`legacy-token` | `local-direct`）。
  - `load(...)` 增加 `local_direct_enabled` 参数；`local-direct` 覆盖配对要求，签发/要求静态控制 token 被省略（token 置空），但 owner/origin/host 校验依旧强制。
- `agent-service/app/api/main.py`
  - `create_app` 增加 `local_direct_enabled` 参数并下传。
  - `_assert_official_access` 在 `access_mode == "local-direct"` 时，经精确 Origin/Host/loopback peer 校验后直接放行，**不发 Bearer 也不要求 Bearer**；legacy/pairing 分支完全保留。
  - `/settings/key` 响应暴露 `accessMode` 供前端识别；SSE 与 logout 的直连分支尊重 owner/origin/host/key 检查。
- `agent-service/scripts/official_trial.py`
  - 新增 `--local-direct` 显式开关；传 `pairing_enabled=False, local_direct_enabled=True`。
  - 直连模式用 `direct_console`（仅 quit/exit 关闭服务，无配对口令），旧 pairing 控制台仅在非直连路径启用。
  - 报告文案区分两种模式。

### 前端（真实无 Bearer 通信 + 直连默认真实官方）
- `web/src/modules/floating-agent/floatingAgentClient.ts`
  - `KeyStatusResult` 增加 `accessMode?`。
  - 新增 `setDirectMode` / `isDirectMode`；`hasTrialAuthorization` 在直连模式直接返回 true；`authHeaders` 在直连模式返回空（不发 Bearer）。
  - `getKeyStatus` 根据服务 `accessMode === 'local-direct'` 置位直连标记。
- `web/src/modules/floating-agent/floatingAgentStore.ts`
  - 新增响应式 `directMode` ref（修复非响应式 Map 缓存 false 的问题）。
  - `refreshKeyStatus`：读状态后若 `accessMode === 'local-direct'` 则响应式置位并默认真实官方模式（不创建会话/不发模型请求）。
  - `initSession` 与 `officialAccess`：真实冷启动/恢复前先只读探测服务模式；直连模式直接进官方、不回 Mock、不要求 token；Key 未配置时抛“官方 Key 未配置”提示（提示去设置），不创建新会话/不自动发请求。
  - 移除对直连模式的 60 秒反复核验门禁依赖；切 tab/失焦只做只读 recheck，不清空连接与聊天。
- `web/src/modules/floating-agent/OfficialApiSettings.vue`
  - 删除配对卡、比较码、手工口令、连接核验按钮与 60 秒门禁对直连模式的阻挡。
  - 直连模式显示“本机直连（已校验来源）”徽标 + 默认可达的 Key 录入/撤销；直连模式隐藏手动“重新核验”按钮（保留旧模式兼容），不再有 60 秒反复核验门禁。
- `web/src/modules/settings/UnifiedSettingsView.vue`
  - 仅改一句过时文案“本机配对确认”→“已校验本机来源；用于悬浮助手的连接与官方接口配置”。

### 测试
- 新增 `agent-service/tests/api/test_local_direct_access.py`（RED→GREEN，4 项：直连免 Bearer 读状态/录 Key/会话/SSE；非法 Origin/Host/owner 仍拒绝；旧 legacy 模式仍 401）。
- `agent-service/tests/test_official_launcher.py` 增加 `--local-direct` 断言（禁用配对、local_direct_enabled=True）。
- 前端 `officialApiSettings.spec.ts` 重写为直连用例（徽标、无配对/口令、无 Bearer、失焦仍可达、模式切换无 token 门禁、Key 录入/撤销）。
- 删除已无对应 UI 的 `officialPairingUi.spec.ts`（配对 UI 已从成品移除）。

## 3. 验证结果

### 后端
- `pytest agent-service/tests`：**281 passed**（含新增 local-direct 4 项）。
- 独立 `local-direct-independent.py`（集成树）设计覆盖：直连可信本机无 Bearer 可读状态/录 Key/会话；非法来源拒绝；旧授权模式未放开。

### 前端
- `vitest run`：**526 passed**（52 文件）。
- `vue-tsc --noEmit`：无类型错误。
- `vite build`：成功，且 `dist/assets/*.js` 扫描无任何 `比较码 / startLocalPairing / localPairing / pairingProbeCli` 残留（生产 bundle 隔离通过）。
- 独立 `local-direct-frontend-independent.spec.ts`（集成树真实组件）：
  - 首次挂载/失焦两项：通过。
  - 真实冷启动两项（先聊天不先进设置；已有 official metadata 刷新）：修复后通过——`initSession`/`officialAccess` 先只读探测服务模式，local-direct 不回 Mock、不要求 token，Key 未配置仅提示去设置。

### 用户实测（由 Codex 以 `--local-direct` 启动 8116）
- 状态 `configured=false`、预算 ¥0，浏览器可核验直连徽标与 Key 录入入口；按用户要求未录入真实 Key。

## 4. 未变更 / 隔离确认
- worker.py / official_transport.mjs / provider 配置 / HARNESS_COMMIT（ddefc45）/ PLUGIN_COMMIT（afb8b62）/ 预算实现 / Java 业务后端 / 依赖锁：均未改动。
- 账本：未初始化或重置；原累计 ¥5.00 上限保持不变。
- 冻结 H01/H02 契约（31 命名路由等）：未触碰。

## 5. 状态
本地提交完成，未 push / 未 merge / 未 deploy。等待 Codex 独立复验并仅重启本任务自建 8116 以加载批准的新模式；用户亲自录 Key。
