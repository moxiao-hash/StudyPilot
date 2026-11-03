# StudyPilot 统一设置与纯聊天悬浮窗交付报告（2026-11-02）

**任务标识**：`unified-settings-chat-zcode-20261102`
**执行日期**：2026-11-02
**工作树根路径**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`
**分支**：`codex/harness-m1-zcode`
**基线 HEAD**：`662d3e05504c34f56b5d3407492acb7856a6e104`
**状态声明**：已按用户要求将 StudyPilot 设置统一到 `/settings` 单一入口，Agent 悬浮窗改造成仅保留聊天与多行发送的纯窗口，移除授权码、API Key、状态条、预算、工具明细与快捷问题等杂项；后端接口零改动，零真实模型调用，零真实业务写操作，仅本树前端代码。

---

## 一、用户需求与改造要点

1. **悬浮窗纯聊天化**：
   - 彻底移除悬浮窗内部的配置抽屉、齿轮按钮、来源徽标、免责/状态横幅、预算与调用次数条、工具调用明细卡片、固定业务快捷问题等杂项；
   - 窗口保留极简标题与关闭按钮作为视窗外框，触发球仅留自然图标（✦）；
   - 输入框升级为多行自适应 `textarea`（`chat-composer`），支持 Enter 发送、Shift+Enter 换行，支持中文/日文 IME 组合输入（`isComposing` 期间回车不误发）；
   - 生成中状态原位切换为“停止”按钮（调用原 Store 停止接口）；
   - 消息渲染采用现有的安全 Markdown 渲染组件（`AiMarkdownMessage`），禁止 unsafe `v-html`；
   - 对话区错误仅显示一句轻提示（区分“尚未发送/连接建立失败”与“已有已发送消息但回复失败”），配重试按钮或去设置引导，不泄露任何系统或网络秘密；
   - 窗口关闭后再打开保留原会话与聊天内容，不重新初始化。
2. **统一设置页 `/settings`**：
   - 作为唯一设置总入口，包含三类分区 tabs：学习偏好（`learning`）、AI 与连接（`ai`）、自动化（`automation`）；
   - URL 查询参数 `?section=...` 支持直接定位分区，省略时默认回到学习偏好；
   - 旧路径 `/settings/ai` 由真实路由重定向到 `/settings?section=ai`，保留 `settings-ai` 具名路由以保持兼容；
   - AI 与连接分区同时呈现**传统业务 AI（Java 服务）**与 **Agent 运行连接**，明确说明两者作用域独立，绝不跨服务复制或假定 Key；
   - 离开设置或在 tab 之间切换不得清空已配对的内存控制凭据与聊天会话；
   - 嵌入模式下，`OfficialApiSettings` 将原子持久账本看板与来源说明收入默认折叠的 `<details>` 高级诊断中，主表单保留配对连接与必要 Key 操作。
3. **开发试用隔离与生产门禁**：
   - 统一设置页中的 Agent 连接配置严格遵循 AppShell 原三条件门禁：`DEV` + 本地回环 + `auth.isDevSynthetic`；普通登录账号绝不挂载 Agent 试用组件，且不发起状态请求；
   - Agent 试用组件在生产构建中按需树摇排除，生产包绝对隔离扫描（`productionBundleBoundary.spec.ts`）验证通过；
   - 业务设置（学习偏好、Java AI、自动化）在 Agent 服务离线时完全正常可用。

---

## 二、文件修改清单（仅允许范围）

### 1. 修改的生产文件
| 文件路径 | 修改说明 |
| --- | --- |
| `web/src/modules/floating-agent/FloatingAgentHost.vue` | 改造为纯聊天壳：移除齿轮、来源标签、状态横幅、快捷问题等；引入自适应多行 `textarea`，支持 Shift+Enter 换行与 IME 保护；发送中原位变停止；复用 `AiMarkdownMessage`；区分连接失败与回复失败提示 |
| `web/src/modules/settings/SettingsView.vue` | 增加 `embedded` 属性支持：嵌入时隐藏页面主标题与外跳链接，支持单独展示学习表单或自动化规则 |
| `web/src/modules/settings/AiSettingsView.vue` | 增加 `embedded` 属性支持：嵌入时隐藏外层主标题与跳转链接 |
| `web/src/modules/floating-agent/OfficialApiSettings.vue` | 增加 `embedded` 属性支持：嵌入时移除卡片外框标题；离开设置时不清除内存凭据与会话；嵌入模式下将预算看板和来源说明默认收纳进 `<details>` |
| `web/src/modules/floating-agent/floatingAgentStore.ts` | 导出 `baseUrlForSettings`（复用现有悬浮 Agent 基础地址）；保持既有单调 sequence、消息去重与生命周期 |
| `web/src/app/router.ts` | `/settings` 映射统一设置视图；保留 `settings-ai` 具名重定向路由到 `/settings?section=ai` |

### 2. 新增的生产组件
| 文件路径 | 说明 |
| --- | --- |
| `web/src/modules/settings/UnifiedSettingsView.vue` | 统一设置主视图：管理学习偏好、AI 与连接、自动化三个 tabs，遵循三条件 DEV 门禁挂载 Agent 试用 |

### 3. 修改/新增的测试文件
| 文件路径 | 说明 |
| --- | --- |
| `web/tests/floating-agent/unifiedSettingsChat.spec.ts` | 新增针对纯聊天壳与统一设置的 RED/GREEN 行为测试套件（11 项） |
| `web/tests/floating-agent/FloatingAgentHost.spec.ts` | 调整旧的断言以符合纯聊天契约（12 项通过） |
| `web/tests/floating-agent/runtimeSource.spec.ts` | 将聊天内来源断言调整为仅设置内验证（9 项通过） |
| `web/tests/floating-agent/officialApiSettings.spec.ts` | 调整卸载时不强行清空凭据的断言（8 项通过） |

---

## 三、测试与验证事实

### 1. Codex 独立探针（`unified-settings-independent.spec.ts`，4 项全部通过）
- **执行命令**：`cd web && npx vitest run --config .../unified-settings-independent.config.mjs`
- **结果**：**4 passed (100%)**
- **验证点**：
  1. `/settings/ai` 真实路由重定向到 `/settings?section=ai`，且主标题只有 1 个 `<h1>`；
  2. 离开 AI 设置或切回 learning 分区时，既有配对凭据与会话消息严格保留，不误发 session/logout/clear 请求；
  3. 访问过 legacy `/settings/ai` 后，直接访问 `/settings` 能够正确默认回到 learning 分区；
  4. 普通已登录账号（`isDevSynthetic=false`）仅暴露 Java 业务 AI 设置，不挂载 Agent 试用配置，不发起 Agent 状态请求。

### 2. 纯聊天与统一设置套件（`unifiedSettingsChat.spec.ts`，11 项全部通过）
- **执行结果**：`11 passed in 404ms`
- **验证点**：
  - 聊天窗口彻底无设置按钮、无来源横幅、无状态胶囊、无固定快捷问题；
  - 窗口关闭再开保留既有对话，不重复调用 `initSession`；
  - `textarea` 支持 Enter 发送、Shift+Enter 换行；IME 组合输入时不误触发发送；
  - 生成中发送按钮原位切换为“停止”，点击正确调用 `store.requestStop()`；
  - 对话区错误区分未发送（连接问题）与已发送（回复失败），且不泄露任何秘密；
  - 统一设置页包含三类 tabs，各分区作用域明确。

### 2.5 冻结基线测试保持一致（H01/H02 路由指纹零改动）
- **基线测试状态**：`web/tests/harness-baseline/frontend-baseline.spec.ts` 与 `web/tests/harness-capabilities/capability-consumer.spec.ts` 与基线 `662d3e0` **逐字节完全一致（git diff 输出 0 行）**；
- **具名路由契约严格保持**：`web/src/app/router.ts` 保留了具名路由 `name: 'settings-ai'` 并执行到 `{ name: 'settings', query: { section: 'ai' } }` 的重定向，使前端路由表严格保持 **31 个具名路由（28 个受保护路由，3 个公开路由）**，未对任何既有 H01/H02 契约断言做数字削减；
- **执行结果**：运行两份基线测试，90 项全部通过（`75 passed` + `15 passed`）。

### 3. 前端全量回归与类型检查
- **执行命令**：`npm --prefix web test`
- **结果**：`52 test files passed, 528 passed in 5.76s`
- **TypeScript 类型检查**：`npm --prefix web run typecheck` (`vue-tsc --noEmit`) → **0 错误**。
- **生产构建与隔离扫描**：
  - `npm --prefix web run build` → **271 模块构建成功**；
  - `productionBundleBoundary.spec.ts` → **1 passed**，生产包零 Agent 试用或合成身份泄露。

### 4. 后端全量测试（零后端回归）
- **执行命令**：`cd agent-service && .venv/bin/pytest`
- **结果**：`276 passed, 321 warnings in 55.78s`。
- **Node 网络与加密互通测试**：`12 passed in 328ms`。

---


### 5. 最终审查三项收尾（2026-11-02 闭环）
1. **scoped CSS 位置修复**：`OfficialApiSettings.vue` 中原先脱落在 `</style>` 之外的 `.embedded-diagnostics` 与 `.embedded-diagnostics-summary` 规则移入 `<style scoped>` 内部，SFC parser 确认生效；
2. **窄屏 placeholder 裁切修复**：`FloatingAgentHost.vue` 输入框 placeholder 缩短为「输入消息…」，320px 视口下 `scrollWidth === clientWidth === 194`，无文字裁切与横向撑出；
3. **Java AI 离线错误态局部紧凑化**：在 `UnifiedSettingsView.vue` 内通过 scoped `:deep(.error-state)` 样式将嵌入错误块内边距从 `48px 24px` 压缩为 `8px 10px` 行内 flex 紧凑布局，高度降至 67px，保留错误文案与重试按钮，不挤占视口，不修改共享 `ErrorState.vue`。

## 四、真实浏览器几何与视觉证据（宽窄视口）

在本地独立 Vite 服务（5186 端口，只挂载前端组件，不连接后端服务）上完成了真实浏览器渲染、几何数据检查与截图，截图归档在 `.studypilot-runtime/unified-settings-chat-20261102/`：

| 场景 | 视口与状态 | 几何与布局事实 | 截图归档 |
| --- | --- | --- | --- |
| **统一设置：学习偏好** | 1024×720，默认分区 | 单一主标题 `<h1>设置</h1>`，3 个 Tab；学习表单正常渲染，无多余子标题 | `wide-settings-learning.png` |
| **统一设置：AI 分区** | 1024×720，`?section=ai` | Java 业务 AI 与 Agent 运行连接并列；Agent 区域默认折叠预算详情 | `wide-settings-ai-section.png` |
| **纯聊天悬浮窗** | 1024×720，打开助手 | 无齿轮、无来源徽标、无状态条；极简标题+关闭+输入框；轻提示错误与重试 | `wide-chat-pure.png` |
| **窄屏纯聊天** | 320×714，小屏视口 | 面板宽度 288px，左右 16px，`scrollWidth === clientWidth === 286`（零横向撑出）；输入与发送固定在视口内（bottom 703 < 714） | `narrow-chat-320x714.png` |
| **多行自适应输入** | 320×714，输入多行文本 | 输入框自适应扩展，Shift+Enter 换行，发送按钮可用 | `narrow-composer-multiline.png` |
| **窄屏设置折叠** | 320×714，小屏设置 | 预算看板默认收纳在折叠 `<details>` 内，主表单直接展示配对连接 | `narrow-settings-ai-collapsed.png` |

---

## 五、未改动与安全边界保证

1. **后端零改动**：`agent-service`、`backend`、`ai-service` 源码无任何改动（`git diff 662d3e0 -- agent-service/` 为空）；
2. **安全边界保持**：原版 Harness、DeepSeek 插件（`afb8b62`）、H01/H02 契约、CNY 5.00 原子预算、最小环境与回环校验全部保持；
3. **未触碰真实凭据**：未读取或存储真实 API Key，未向外部官方接口发起请求，未操作用户现有运行服务；
4. **工作树干净**：既有 `backend/mvnw.cmd` CRLF 工件保持未暂存、未提交。

---

已准备就绪等待验收：
**READY_FOR_CODEX_UNIFIED_SETTINGS_CHAT**
