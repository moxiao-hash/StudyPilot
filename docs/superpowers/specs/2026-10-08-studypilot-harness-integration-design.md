# StudyPilot Harness 接入设计

修订日期：2026-11-24。版本：v3（架构升级版：全站 CRUD 权限开放、「增/查免审批直通、改/删需审批」双轨治理与「说人话」通俗化确认协议；保留 2026-10-12 v2 底层 Harness 隔离与安全基线）。

本文件是当前正式设计，[实施计划](../plans/2026-10-08-studypilot-pluggable-harness-runtime.md)是唯一任务流程。旧设计与计划保存在 docs/history，不再指导当前派发。详见[复核与风险登记](../../verification/harness/2026-10-12-recommendations-review.md)。

状态进展（截至 2026-11-24）：
- **M0～M3 已完成**：能力清单与真实只读工具、多轮恢复、流式去重与 Stop/Steer 控制闭环均已打通。
- **M4 基线已完成**：受治理写入首个样板（`learning.task.update`）、旧侧栏 AI 入口退役（侧栏收敛为「系统监测」）、以及 `agent-service` → `ai-service` 全局共享 Provider/API Key 桥接均已落地。
- **v3 架构重定义（用户 2026-11-24 明确指令）**：赋予悬浮 Agent 对项目内所有用户可修改业务实体的完整**增、删、改、查（CRUD）**最高业务操作权限；彻底重构审批门禁为**「查与增免审批直通、改与删弹卡审批」**，并将所有审批确认卡片升级为**「说人话、零代码术语」**的通俗自然语言表达。

## 1. 产品目标与全站 CRUD 权限准则

学习 Agent 理解对话目标，读取真实学习事实，选择工具，依据结果直接完成查询/新增，或发起通俗易懂的修改/删除确认。新主链路直接使用原 Harness，不要求其输出旧 AssistantPlan，不经旧 Planner/Supervisor 预先固定步骤再拼接答案。

### 1.1 四类业务操作（增删改查）双轨权限模型
凡是用户在前端界面可以查看、创建、修改、删除的业务内容，悬浮 Agent 均拥有同等操作能力，并严格按以下双轨规则执行：

| 操作类别 | 覆盖行为范围 | 审批策略 | 治理与执行链路 |
| --- | --- | --- | --- |
| **查（Read / Navigate）** | 读取学习目标、计划、今日/未完成任务、学习路线、节点详情、资料列表、错题集、掌握度、工作区、通知、偏好设置、页面跳转 | **免审批（自动直通）** | 直接经 `/api/harness/business/tools/{toolName}/invoke` 同步返回真实业务数据或触发前端路由跳转 |
| **增（Create / Add / Generate）** | 新建学习目标、新建/激活学习计划、向计划添加任务、报名开启学习路线、导入文本/网页资料、生成节点/任务测验、新建错题复盘、注册工作区、新建自动化规则、标记通知已读 | **免审批（自动直通）** | 标记为 `Effect=CREATE`（`RiskLevel.LOW`），**取消原有的 `WAITING_AUTHORIZATION` 预授权阻断与确认卡**；在 `AgentToolActionService.prepare` 中直接进入 `READY` 并同步执行落库，记录审计日志并通知前端自动刷新对应视图 |
| **改（Update / Modify / Reschedule）** | 修改学习目标、修改学习计划、修改任务（状态打卡/跳过/延期/标题/时长）、升级学习路线版本、重排刷洗今日日程、修改资料元数据、修改学习偏好设置、修改自动化规则与开关 | **需用户批准（弹卡确认）** | 标记为 `Effect=UPDATE`（`RiskLevel.HIGH`），生成 `WAITING_CONFIRMATION` 待确认动作与「人话版」预览卡；用户在悬浮窗点击「确认修改」即视为完成授权并幂等执行 |
| **删（Delete / Remove）** | 删除学习目标、删除学习计划、删除学习任务、删除学习资料、移除错题记录、删除自动化规则、移除已注册工作区 | **需用户批准（弹卡确认）** | 标记为 `Effect=DELETE`（`RiskLevel.HIGH`），生成 `WAITING_CONFIRMATION` 待确认动作与高亮警示的「人话版」删除确认卡；用户在悬浮窗点击「确认删除」后幂等执行 |

> **关键治理简化**：彻底废除 `AgentGovernanceService` 中要求用户先去 `/activity` 手工配置 `AgentGrant` 预授权才能执行写工具的双重门禁。**「查」与「增」默认授信直通；「改」与「删」以用户在悬浮对话卡片上点击确认按钮作为唯一、直接的显式授权凭据。**

### 1.2 「说人话」通俗化审批卡片规范（零代码术语）
发起「改」或「删」批准时，前端确认卡（`AgentTaskActionCard.vue` 将升级为通用 `AgentBusinessActionCard.vue`）与后端预览生成器必须遵守**「说人话」铁律**：
1. **严禁暴露底层技术字段**：卡片界面禁止出现 UUID/数据库主键（如 `任务: 7f9c2e10-...`）、乐观锁版本号（如 `预期版本: 3`、`版本 v4`）、幂等键（`idempotencyKey`）、后端英文枚举值（如 `DEFERRED`、`COMPLETED`、`SKIPPED`、`ACTIVE`）或代码字段名（如 `expectedVersion`、`scheduledDate`）。
2. **实体名称前置解析**：Java 端在生成预览（`prepare`）时，必须先从数据库查询目标实体的真实业务名称（例如将 `taskId` 解析为《复习 Spring Boot 事务与幂等性》，将 `planId` 解析为《Java 后端冲刺计划》）。
3. **结构化人话变更对比（`displayChanges`）**：
   - **标题（`cardTitle`）**：直白说明动作类型，如 `修改学习任务`、`修改学习偏好`、`删除学习资料`。
   - **一句话通俗摘要（`summary`）**：例如 `把任务《复习 Spring Boot 事务与幂等性》标记为已完成，并记录用时 25 分钟` 或 `删除学习资料《Spring 事务传播机制笔记》`。
   - **变更明细列表（`displayChanges: [{ label, before, after }]`）**：用中文业务词展示修改前后对比，例如：
     - `状态`：`待完成` → `已延期`
     - `计划日期`：`2026-11-22` → `2026-11-25`
     - `每日学习时长`：`60 分钟` → `90 分钟`
   - **按钮与状态文案**：使用 `确认修改` / `确认删除` 与 `取消`，执行完成后显示 `已完成修改` / `已删除`。

### 1.3 运行时安全红线（保持不变）
保留模型流、多轮历史、模型与工具循环、压缩、持久日志、原 resume、取消及适用交互机制。首版继续禁止 shell、任意宿主机文件访问、Git、插件安装、任意代码执行、任意外部未审核网络出口。Agent 只通过受控的业务工具集操作 StudyPilot 自身的业务域。

## 2. 独立轻量管理面、隔离 worker 与全站 AI 凭据共享

Java 是身份、业务事实、权限、确认、预算账本及审计的权威来源。独立 FastAPI `agent-service` 拥有版本化 Config、SecretStore、会话到 worker 映射、交互及 UI 事件投影。Harness worker 保留原推理；StudyPilot 插件负责业务工具、领域上下文、用量与薄控制桥。

Vue 的 `/api` 访问 Java，`/agent-api` 访问 `agent-service`。用户在「设置 → AI 与连接」中配置的活跃 Provider、Model 与 API Key 由 `agent-service` 统一加密托管，并通过内部受保护回环端点（`GET /internal/runtime/active-model-config`）实时共享给 `ai-service`，驱动全站所有内置 AI 功能（路线/任务测验生成、资料入库分析、代码题评测、成果批改、计划智能调整、答疑对话），实现**「一处配置 API Key，全站 Agent 与内嵌 AI 功能同时生效」**。

TypeScript 控制插件拥有唯一 AgentHandle 注册表，统一 `create/resume/prompt/cancel/steer/respond/dispose`。Python 只持久化业务 session 与 worker 映射，不重复创建 handle。

## 3. 全站业务模块 CRUD 工具矩阵与双通道桥接

### 3.1 双通道业务桥接架构
为打破原先 `HarnessBusinessService` 只放行 9 个只读工具、`HarnessTaskActionController` 硬编码单个 `learning.task.update` 的瓶颈，Java 与 `agent-service` 之间的业务桥统一收敛为两条标准通道：
1. **直通执行通道（Direct Execution Channel，用于全部 `查` + `增` + `页面跳转`）**：
   - 端点：`POST /api/harness/business/tools/{toolName}/invoke`
   - 行为：校验 `Effect in {READ, CREATE, NAVIGATE}` 后直接调用 `AgentToolRegistry.invoke` 同步返回结果。对于 `CREATE` 类操作，Java 自动记录 `SUCCEEDED` 审计日志，并在返回负载中附带 `refreshTargets`（如 `["goals", "plans", "tasks", "materials"]`），由前端悬浮宿主自动派发全局业务刷新事件，让当前页面立刻呈现出 Agent 新增的内容。
2. **通用审批通道（Governed Approval Channel，用于全部 `改` + `删`）**：
   - 端点：`POST /api/harness/business/actions/preview`、`POST /api/harness/business/actions/{actionId}/confirm`、`POST /api/harness/business/actions/{actionId}/reject`、`GET /api/harness/business/actions/{actionId}`
   - 行为：不再硬编码 `learning.task.update`，支持任意 `Effect in {UPDATE, DELETE}` 的注册工具。自动解析目标实体的当前版本号（免除模型或用户关心 `expectedVersion`）与中文名称，生成人话预览结构；用户点击确认后执行落库并触发前端页面刷新。

### 3.2 全模块 CRUD 能力盘点表

| 业务模块 | 查（免审批直通） | 增（免审批直通） | 改（需人话审批卡确认） | 删（需人话审批卡确认） |
| --- | --- | --- | --- | --- |
| **学习目标 (Goals)** | `learning.goals.list` | `learning.goal.create` | `learning.goal.update`（改标题/描述/领域/截止日期/状态） | `learning.goal.delete` |
| **学习计划 (Plans)** | `learning.plans.list`<br>`learning.plan.get` | `learning.plan.create`<br>`learning.plan.confirm`（激活草稿计划） | `learning.plan.update`（改标题/起止日期/状态） | `learning.plan.delete` |
| **学习任务 (Tasks)** | `learning.tasks.list`<br>`schedule.today.get`<br>`schedule.unfinished.get` | `learning.task.create`（向指定计划新增任务） | `learning.task.update`（完成打卡/跳过/延期/改标题/改预估或实际时长/改知识点） | `learning.task.delete` |
| **学习路线与日程 (Roadmap & Schedule)** | `roadmap.current.get`<br>`roadmap.stage.get`<br>`roadmap.module.get`<br>`roadmap.node.get` | `roadmap.enroll`（报名开启学习路线） | `roadmap.upgrade`（升级路线版本）<br>`schedule.refresh`（重排覆盖日程安排） | —（路线模板为系统内置） |
| **测验与错题集 (Assessment & Wrong Questions)** | `assessment.mastery.list`<br>`assessment.wrong_questions.list`<br>`assessment.wrong_questions.summary` | `assessment.node_quiz.generate`<br>`assessment.node_quiz.retry`<br>`assessment.task_quiz.generate`<br>`assessment.wrong_question_review.create` | — | `assessment.wrong_question.delete`（移除已掌握/无需保留的错题） |
| **学习资料 (Materials)** | `materials.list`<br>`materials.get` | `materials.text.import`<br>`materials.web.import` | `materials.update`（改标题/分类/标签/隐私级别） | `materials.delete` |
| **学习偏好与自动化 (Settings & Automation)** | `settings.learning.get`<br>`automation.settings.get`<br>`automation.rules.list` | `automation.rule.create` | `settings.learning.update`（每日时长/周末开关/时区/隐私/时间段）<br>`automation.rule.update`<br>`automation.settings.update` | `automation.rule.delete` |
| **工作区与通知 (Workspaces & Notifications)** | `workspaces.list`<br>`notifications.list` | `workspaces.register`<br>`notifications.mark_read` | — | `workspaces.delete` |
| **全局导航与上下文 (Navigation & Context)** | `learning.context.get`<br>`navigation.resolve` | — | — | — |

## 4. 版本化领域知识

`agent-plugins/studypilot/domain/` 含 `persona.md`、`glossary.md`、`evidence-policy.md`、`learning-policy.md` 及按需 playbooks。系统提示词明确告知 Agent：
- 遇到用户的「查询」与「新增/创建/导入/生成测验/开启路线」请求时，**直接调用对应工具完成操作**，无需先口头询问“是否允许我创建”；
- 遇到用户的「修改/调整/打卡/延期」或「删除/移除」请求时，**直接调用对应的 `update` / `delete` 工具生成人话确认卡片**，由用户在卡片上点击「确认修改」或「确认删除」，不在纯文本里用代码术语追问版本号或 ID。

## 5. 配置、身份、出口与预算

Agent Config 按 owner 版本化 provider、endpoint、model 与真实支持参数。SecretStore 按 owner 加密。Java 签发短时、可撤销、限定 owner/audience/scope 的身份。Java 预算账本是唯一权威额度，运行时负责预占及幂等上报。

## 6. 事件、停止、人话确认与恢复

Harness 原日志负责推理历史与原恢复；Agent Service 投影负责 UI 及断线续传；Java `action/execution` 负责业务完成真值。

「改」与「删」操作复用 Java `preview/action/confirm/reject`，聊天文本回复“好的”不替代卡片点击确认。**乐观锁版本号由 Java 预览与执行层自动关联核验，对用户完全透明**：若预览后实体被其他页面并发修改，系统自动提示“该内容刚刚已被更新，请重新发起修改”，无需用户理解什么是“版本号”。

## 7. 阶段演进路线

- **M0～M3（已完成）**：能力真值、离线网页闭环、真实只读助手、扩展只读与长对话可靠交互。
- **M4（已完成基线）**：首个受治理写闭环（`learning.task.update`）、旧 AI 侧栏入口退役、以及 `agent-service` 与 `ai-service` 全局 API Key 共享桥接。
- **M5（重构为「全站 CRUD 能力开放与通俗化审批」主阶段）**：
  - **M5-A**：治理引擎改造（「增/查免审批直通，改/删弹卡审批」，移除 `WAITING_AUTHORIZATION` 预授权阻断）+ 通用审批桥接 + 「说人话」确认卡片改造。
  - **M5-B**：核心学习业务（目标、计划、任务、路线、日程、测验、错题）全量增删改查补齐与接入。
  - **M5-C**：资料、偏好设置、自动化规则、工作区、通知全量增删改查接入 + 前端当前页实时联动刷新与端到端验收。
