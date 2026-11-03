# 移除 Agent 首页、工作台作为默认入口（remove-agent-home-zcode-20261103）

**任务标识**：`remove-agent-home-zcode-20261103`  
**执行日期**：2026-11-03  
**工作树根路径**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`  
**分支**：`codex/harness-m1-zcode`  
**基线 HEAD**：`b3a28f9a54954ab8ca143b5f642f0fa7415dcbf9`  
**状态声明**：用户已认可纯聊天悬浮窗并同意删除 Agent 首页；本轮仅执行前端入口收尾（默认入口切换为工作台），不涉及后端、真实凭据、悬浮窗、Key、模型与预算。后续由 Codex 连接现有 Harness 供用户真实对话。

---

## 一、先决核对

- 核对 `cwd` 为原工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`，分支 `codex/harness-m1-zcode`，基线 HEAD `b3a28f9`，工作区仅既有 `backend/mvnw.cmd` CRLF 工件（未纳入本轮提交）。
- 原任务 `unified-settings-chat-zcode-20261102` 已 READY，纯聊天悬浮窗与统一设置均保留；本轮不重复实现，不启动其他 Agent，不真实调用服务。

---

## 二、改造范围与实现（仅允许的前端入口文件）

### 1. `web/src/app/router.ts`
- **根路径重定向**：原根路径 `''` 直接渲染 `AssistantView`（Agent 首页）；现改为 `redirect: { name: 'dashboard' }`，因此访问 `/` 会进入工作台（`/dashboard`）。
- **保留旧具名兼容路由**：新增 `path: 'assistant-home'`、`name: 'assistant'`、`redirect: { name: 'dashboard' }`，作为兼容重定向保留 `assistant` 具名路由，避免破坏既有路由引用与冻结的 H01/H02 测试；该路由不再渲染 Agent 首页组件。
- **登录后默认跳转**：`router.beforeEach` 中，已认证用户访问 `login`/`register` 时由 `{ name: 'assistant' }` 改为 `{ name: 'dashboard' }`，登录无指定 `redirect` 时进入工作台。
- 路由表保持为唯一入口事实来源，未新增任何状态布尔值；`AssistantView` 历史源码保留，仅不再由根页面渲染。

### 2. `web/src/components/AppShell.vue`
- **移除左侧入口**：删除指向 `/` 的 `RouterLink`（`Agent 首页` 文本、`aria-label="Agent 首页"`、`.agent-home-link` 类与 `:class` 激活判断）。
- **移除专属样式**：删除 `.agent-home-link` 的渐变背景样式块。
- 侧栏 `总览 / 学习 / AI 助手` 分组与其他业务入口保持不变，`/settings` 设置入口不变。

### 3. `web/src/modules/auth/LoginView.vue`
- 登录无 `redirect` 查询时，默认跳转目标由 `/` 改为 `/dashboard`（工作台），使登录后直达默认入口；仍优先遵循显式的 `redirect` 查询参数（例如 `/roadmap`）。

---

## 三、测试与验证事实

### 1. RED 先行（实现前确认失败）
新增 `web/tests/remove-agent-home.spec.ts`（5 项）。实现前运行结果为 **3 项失败 / 2 项通过**，失败点即本次要修的行为：
- 根路径仍解析为 `/`（未重定向到 dashboard）；
- 具名 `assistant` 路由未设置为重定向；
- 侧栏仍存在 `a[href="/"]`（Agent 首页链接）。

实现后：**5 项全部通过**，验证点：
1. 访问 `/` 实际重定向到 `/dashboard`（`path` 与 `name` 均为 dashboard）；
2. 路由表仍包含具名 `assistant`，且其带 `redirect`、无渲染组件（兼容保留，不再渲染 Agent 首页）；
3. 侧栏无 `Agent 首页` 文本、无 `a[href="/"]`，且 `/dashboard`、`/settings` 入口仍在；
4. 登录无 `redirect` 查询时跳转到 `/dashboard`；
5. 登录带显式 `redirect=/roadmap` 时仍跳转到 `/roadmap`（保留原有重定向语义）。

### 2. 旧断言更新（按新用户行为契约，非删测试求绿）
`web/tests/roadmap-navigation.spec.ts` 中原断言 `wrapper.find('a[href="/"]').text()).toContain('Agent 首页')` 与已删除入口冲突。更新为：
- `expect(wrapper.find('a[href="/"]').exists()).toBe(false)`（入口已移除）；
- `expect(wrapper.find('a[href="/dashboard"]').exists()).toBe(true)`（默认入口为工作台）。
该测试文件共 26 项，更新后全部通过。

### 3. 冻结契约测试保持不变
- `web/tests/harness-baseline/frontend-baseline.spec.ts` 与 `web/tests/harness-capabilities/capability-consumer.spec.ts` **未做任何修改**；
- 运行两份冻结测试：**90 项全部通过**（其中前端路由表仍严格为 31 个具名路由、`assistant` 路由名仍在，H01/H02 冻结指纹未变）。

### 4. 前端全量回归、类型与构建
- **命令**：`npm --prefix web test`
- **结果**：**53 test files passed, 533 passed**（含新增 5 项与既有覆盖率，无失败）。
- **TypeScript 类型检查**：`npm --prefix web run typecheck`（`vue-tsc --noEmit`）→ **0 错误**。
- **生产构建**：`npm --prefix web run build` → 构建成功（产物 `dist/assets/index-*.js` 约 172.67 kB，`AiMarkdownMessage-*.js` 约 72.11 kB）。
- **生产隔离门禁**：`productionBundleBoundary.spec.ts` → **1 passed**。
- 按卡片要求，本轮**不重复运行后端测试**（后端、Key、模型与预算均未改动）。

---

## 四、未改动与边界声明

1. **后端零改动**：`agent-service`、`backend`、`ai-service` 源码与测试未修改；
2. **悬浮窗与统一设置保留**：纯聊天悬浮窗（已认可）与 `/settings` 统一设置分区均保留，未回退；
3. **安全与契约保持**：`AssistantView` 历史源码保留但不再由根页面渲染；`assistant` 具名路由仅作兼容重定向；未新增状态布尔值，未改动 H01/H02 冻结测试；
4. **无真实调用**：未发起真实模型请求、未读取或写入真实业务数据、未操作真实凭据；服务连接与真实配对由 Codex 独立处理；
5. **工作树状态**：仅提交允许的前端入口/测试与本报告；既有 `backend/mvnw.cmd` CRLF 工件保持未暂存。

---

已准备就绪等待验收：  
**READY_FOR_CODEX_REMOVE_AGENT_HOME**
