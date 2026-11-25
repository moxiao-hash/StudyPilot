# StudyPilot 可插拔 Harness Runtime 实施计划

修订：2026-11-24，v3（架构升级版：按用户「全站增删改查开放、增/查免审批直通、改/删通俗人话审批」指令重构 M5 实施路线）。设计依据：[正式设计](../specs/2026-10-08-studypilot-harness-integration-design.md)。复核依据：[建议审查与F01～F10登记](../../verification/harness/2026-10-12-recommendations-review.md)。旧计划存入 docs/history，本文件是唯一实施流程。

当前进度基线（截至 2026-11-24）：
- **M0～M3 已完成**：H01/H02 能力目录、M1 离线网页闭环、M2 独立设置与真实只读工具、M3 扩展只读与多轮恢复均已验收落地。
- **M4 基线已完成**：
  1. 首个受治理写入样板（`learning.task.update` 预览、确认/拒绝、幂等执行与恢复）已打通；
  2. 旧侧栏 AI 入口（`知识问答`、`对话生成计划`、`任务 Agent`）已移除，侧栏分组更名为「系统监测」，全站统一收敛至右下角悬浮 Agent；
  3. `agent-service`（18100）与 `ai-service`（8000）已建立内部动态凭据桥接（`GET /internal/runtime/active-model-config`），用户在悬浮设置中保存的 API Key 与模型自动同步驱动页面内所有 AI 功能（如生成测验、资料分析、代码评测等）。
- **M5 核心目标重定义**：原计划中 M5 仅做评测与旧入口退役（其中旧入口退役与 API Key 共享已提前在 M4 完成）。现根据用户 2026-11-24 的最新架构要求，将 **M5 正式重构为「全站业务增删改查（CRUD）全面赋能与通俗化（说人话）审批落地」**，分 M5-A、M5-B、M5-C 三个子阶段推进。

## 1. 阶段总览与演进变更单

| M视图 | 阶段主题 | 当前状态 | 核心交付与用户可验收结果 |
| --- | --- | --- | --- |
| M0 | 能力真值（H02） | **已完成** | 完整目录、来源、示例、禁用原因与证据 |
| M1 | 离线网页闭环（H03/H07/H09/H10基础） | **已完成** | 离线网页多轮、工具后二次调用、流式、Stop、resume |
| M2 | 独立设置与真实只读助手（H04/H05/H06） | **已完成** | 登录业务页内独立设置与核心真实只读工具 |
| M3 | 扩展只读与可靠交互（H06/H08/H09/H10） | **已完成** | 扩展只读工具、长对话压缩、历史、提问、插话与故障恢复 |
| M4 | 受治理写入样板与统一入口/Key桥接（H11） | **已完成** | `learning.task.update` 写入闭环、旧侧栏 AI 入口移除、`ai-service` 共享 API Key 桥接 |
| **M5-A** | **双轨权限治理底座与「说人话」通用审批卡** | **待启动（下一优先）** | **「查 + 增」免审批直通执行（废除 `WAITING_AUTHORIZATION` 预授权阻断）；「改 + 删」通用审批通道；零 UUID/零版本号/零英文枚举的通俗中文确认卡片** |
| **M5-B** | **核心学习域全量 CRUD 工具补齐与接入** | **待启动** | **学习目标、学习计划、学习任务、学习路线与日程、测验与错题集的全套「增（直通）/ 查（直通）/ 改（人话审批）/ 删（人话审批）」闭环** |
| **M5-C** | **资料/设置/工作区/通知 CRUD 与页面实时联动** | **待启动** | **学习资料、学习偏好设置、自动化规则、工作区、通知的完整 CRUD 接入 + Agent 操作后前端当前视图自动刷新与路由跳转** |

## 2. Owner 与文件边界

| Owner | 职责范围 | 边界约束 |
| --- | --- | --- |
| Java Backend (`backend/`) | `AgentGovernanceService`、`AgentToolActionService`、`AgentWriteToolConfiguration`、`HarnessBusinessService`、`HarnessTaskActionController`（升级为通用 `HarnessBusinessActionController`）及各业务域 Controller/Service 缺失的 Update/Delete 能力补齐 | 权威身份、数据持久化、实体中文名与变更前后对比（`displayChanges`）构建、乐观锁自动对齐与审计落盘 |
| Harness Plugin & Agent Service (`agent-plugins/`、`agent-service/`) | `official_transport.mjs` 全量 CRUD 工具注册映射、`task_actions.py`（升级为通用 `business_actions.py`）、`domain/` 提示词规则（查/增直通、改/删走确认卡、全程说人话） | 不自造业务库状态，所有「增/查」走直通 invoke，「改/删」走通用 preview/confirm/reject |
| Frontend (`web/`) | `AgentTaskActionCard.vue`（升级为通用人话审批卡 `AgentBusinessActionCard.vue`）、`FloatingAgentHost.vue` 操作成功后派发页面数据刷新事件與导航联动 | 卡片严禁展示 UUID、`expectedVersion`、英文枚举或代码字段名 |

## 3. M0～M4 历史阶段摘要（已封板基线）

- **M0（能力真值）**：冻结 16 场景与公共契约，完成 Java 注册描述符、Manifest Schema 与语义元数据对齐。
- **M1（原 Harness 离线网页闭环）**：一 worker 一根 session、唯一 `AgentHandle` 控制，打通多轮工具循环、流式落盘去重、Stop 与断线同 session resume。
- **M2（独立设置与首个真实只读助手）**：打通按 owner 隔离的 Config/SecretStore、Java 短时身份与预算账本，开放首批真实只读查询。
- **M3（扩展只读与可靠交互）**：扩展 9 个只读工具，完成长对话压缩、历史恢复、steer 插话与崩溃恢复校验。
- **M4（受治理写入基线与全局收敛）**：
  - 完成 `learning.task.update` 从预览、确认/拒绝到 Java 终态落盘的完整链路；
  - 移除旧版侧栏 `知识问答`、`对话生成计划`、`任务 Agent` 导航及页面内跳转按钮，侧栏分组改为 `系统监测`；
  - 打通 `agent-service` 到 `ai-service` 的 `/internal/runtime/active-model-config` 内部凭据共享，恢复页面内生成测验等全部内嵌 AI 能力。

---

## 4. M5-A 任务卡：双轨权限治理底座与「说人话」通用审批卡

### 4.1 架构痛点与改造目标
当前代码存在三处阻碍用户期望的架构瓶颈：
1. **双重门禁阻断「增」操作**：`AgentWriteToolConfiguration` 中所有写工具均设置了 `requiresConfirmation = true`，且 `AgentGovernanceService.createNewExecution` 对 `RiskLevel.LOW` 工具若未在 `/activity` 预先配置 `AgentGrant` 会返回 `WAITING_AUTHORIZATION`（报错“该操作需要先完成授权，暂不能确认”）。
2. **桥接层单工具硬编码**：`HarnessBusinessService` 仅白名单放行 9 个只读工具；`HarnessTaskActionController` 与 `agent-service/app/integration/task_actions.py` 均硬编码了 `learning.task.update`。
3. **审批卡充满代码黑话**：`AgentTaskActionCard.vue` 直接渲染 `任务: <UUID>`、`预期版本: 3`、`更新学习任务状态为 DEFERRED`，普通用户阅读困难。

### 4.2 具体实施内容
1. **治理引擎双轨化（Java `AgentGovernanceService` & `AgentToolActionService`）**：
   - **「查（READ / NAVIGATE）」与「增（CREATE）」免审批直通**：
     - 将所有新增/创建/导入/报名/生成测验/标记已读工具统一标记为 `Effect = CREATE`、`requiresConfirmation = false`、`RiskLevel = LOW`。
     - 修改 `AgentGovernanceService.createNewExecution`：废除 `WAITING_AUTHORIZATION` 状态阻断；凡是 `requiresConfirmation == false`（含全部 `READ`、`NAVIGATE`、`CREATE`）的操作，直接进入 `PENDING` → 在 `AgentToolActionService.prepare` 中判定 `initialStatus == READY` 后**立即同步执行工具并提交 `SUCCEEDED` 审计记录**，直接向 Agent 返回执行成功结果，无需弹出确认卡。
   - **「改（UPDATE）」与「删（DELETE）」强制弹卡审批**：
     - 将所有修改/状态变更/日程重排工具标记为 `Effect = UPDATE`（`requiresConfirmation = true, RiskLevel = HIGH`），所有删除/移除工具标记为 `Effect = DELETE`（`requiresConfirmation = true, RiskLevel = HIGH`）。
     - 调用时进入 `WAITING_CONFIRMATION`，前端渲染确认卡片；**用户在卡片上点击「确认修改」或「确认删除」即代表当次显式授权**，无需任何前置授权表配置。
2. **双通道通用桥接（Java & Python & Node Transport）**：
   - 扩充 `HarnessBusinessService.invokeReadOnlyTool` 为 `invokeDirectTool`：放行所有已注册的 `READ`、`CREATE`、`NAVIGATE` 工具。
   - 将 `HarnessTaskActionController` 与 `task_actions.py` 扩展为支持所有 `UPDATE` 与 `DELETE` 工具的通用 Action 预览/确认/拒绝通道，同时保留原 `/api/harness/task-actions/*` 路由兼容。
   - Java 预览阶段自动从数据库读取目标实体的当前 `version` 并写入 Action 快照，**模型调用 `update`/`delete` 工具时不再强制要求传入 `expectedVersion`**。
3. **「说人话」人话预览协议与卡片重设计（Java Preview Builder & Vue `AgentTaskActionCard.vue`）**：
   - Java 预览返回结构统一增加通俗化展示字段：
     - `actionKind`: `"UPDATE"` | `"DELETE"`
     - `cardTitle`: 如 `"修改学习任务"`、`"修改学习目标"`、`"删除学习资料"`
     - `targetTitle`: 实体真实中文名称，如 `"复习 Spring Boot 事务与幂等性"`
     - `summary`: 自然语言完整句，如 `"将任务《复习 Spring Boot 事务与幂等性》延期至 2026-11-25"` 或 `"删除学习计划《Spring Cloud 进阶计划》"`
     - `displayChanges`: `Array<{ label: string, before?: string, after: string }>`，所有状态枚举自动翻译为中文（`PENDING`→`待完成`、`COMPLETED`→`已完成`、`SKIPPED`→`已跳过`、`DEFERRED`→`已延期`、`ACTIVE`→`进行中`、`ARCHIVED`→`已归档` 等）
   - 前端卡片彻底移除 `任务 ID`、`预期版本`、`版本 vX` 等技术字段展示；对 `DELETE` 操作采用醒目的警示色调与 `确认删除` 按钮，对 `UPDATE` 操作采用 `确认修改` 按钮。

### 4.3 验收标准
- 用户对 Agent 说“帮我创建一个学习目标/新增一个任务/导入一段笔记/生成测验”，Agent **直接完成创建**并告知结果，全程不弹审批卡、不报“需要先完成授权”。
- 用户对 Agent 说“把今天的 Spring Boot 任务标记为完成/延期到明天”或“删掉某个目标”，悬浮窗弹出纯中文人话确认卡（显示《任务名称》及“状态：待完成 → 已完成”），看不到任何 UUID、版本号或英文枚举；点击「确认修改/确认删除」后真实生效。

---

## 5. M5-B 任务卡：核心学习域全量 CRUD 工具补齐与接入

在 M5-A 底座之上，补齐并打通核心学习主链路 5 大模块的全套增删改查工具，并在 `official_transport.mjs` 与 `domain/` 中完整注册：

### 5.1 学习目标（Learning Goals）
- **查（直通）**：`learning.goals.list`（列出全部/按状态筛选学习目标）
- **增（直通）**：`learning.goal.create`（创建学习目标：标题、描述、领域、目标完成日期）
- **改（人话审批）**：新增 `learning.goal.update`（对接 `PATCH /api/learning-goals/{goalId}`，支持修改标题、描述、领域、截止日期、状态；预览卡展示目标《标题》及修改前后字段对比）
- **删（人话审批）**：在 `LearningGoalController/Service` 新增删除能力并注册 `learning.goal.delete`（预览卡提示“删除学习目标《XXX》”及关联影响说明）

### 5.2 学习计划（Learning Plans）
- **查（直通）**：`learning.plans.list`、`learning.plan.get`
- **增（直通）**：`learning.plan.create`（创建计划）、新增 `learning.plan.confirm`（确认并激活草稿计划，免审批直接激活）
- **改（人话审批）**：新增 `learning.plan.update`（修改计划标题、开始/结束日期、状态）
- **删（人话审批）**：在 `LearningPlanController/Service` 新增删除能力并注册 `learning.plan.delete`（删除指定学习计划及其下属未完成排期）

### 5.3 学习任务（Learning Tasks）
- **查（直通）**：`learning.tasks.list`、`schedule.today.get`、`schedule.unfinished.get`
- **增（直通）**：新增 `learning.task.create`（对接 `LearningTaskService.createTask`，支持向指定计划添加新任务：标题、知识点、计划日期、预估时长、笔记，免审批直接创建）
- **改（人话审批）**：升级 `learning.task.update`（除状态打卡/跳过/延期/实际时长/笔记外，扩充支持修改任务标题、预估时长、知识点；免传 `expectedVersion`，由后端自动对齐版本并输出人话对比）
- **删（人话审批）**：在 `LearningTaskController/Service` 新增删除能力并注册 `learning.task.delete`（删除指定学习任务）

### 5.4 学习路线与日程（Roadmap & Schedule）
- **查（直通）**：`roadmap.current.get`、`roadmap.stage.get`、`roadmap.module.get`、`roadmap.node.get`
- **增（直通）**：`roadmap.enroll`（报名开启一条学习路线，调整为 `Effect = CREATE` 免审批直通）
- **改（人话审批）**：
  - `roadmap.upgrade`（升级当前学习路线到新模板版本，保留为需审批，人话说明升级前后的路线版本名称）
  - `schedule.refresh`（重排当前路线日程，保留为需审批，人话说明“根据当前容量重新编排未来学习日程”）

### 5.5 测验与错题集（Assessment & Wrong Questions）
- **查（直通）**：`assessment.mastery.list`、`assessment.wrong_questions.list`、`assessment.wrong_questions.summary`
- **增（直通）**：
  - `assessment.node_quiz.generate`、`assessment.node_quiz.retry`、`assessment.task_quiz.generate`（生成节点/任务测验，调整为 `Effect = CREATE` 免审批直通）
  - `assessment.wrong_question_review.create`（创建错题复盘计划，免审批直通）
- **删（人话审批）**：新增 `assessment.wrong_question.delete`（移除指定错题记录，弹出人话删除确认卡）

---

## 6. M5-C 任务卡：资料、设置、工作区、通知 CRUD 与前端联动刷新

### 6.1 学习资料（Materials）
- **查（直通）**：`materials.list`、`materials.get`
- **增（直通）**：`materials.text.import`（导入文本笔记）、`materials.web.import`（抓取导入网页资料），均调整为免审批直通
- **改（人话审批）**：新增 `materials.update`（修改资料标题、分类、标签、隐私级别）
- **删（人话审批）**：新增 `materials.delete`（删除指定学习资料，人话卡片显示资料《标题》）

### 6.2 学习偏好设置与自动化规则（Settings & Automation）
- **查（直通）**：`settings.learning.get`、`automation.settings.get`、`automation.rules.list`
- **增（直通）**：`automation.rule.create`（新增自动化提醒/排期规则，免审批直通）
- **改（人话审批）**：
  - 扩充 `settings.learning.update`（支持修改每日学习时长、周末学习开关、时区、默认隐私级别、每日可用时间段，人话卡片清晰展示修改前后的偏好对比）
  - `automation.rule.update`、`automation.settings.update`（修改自动化规则或总开关）
- **删（人话审批）**：`automation.rule.delete`（删除指定自动化规则）

### 6.3 工作区、通知与页面实时联动（Workspaces, Notifications & UI Sync）
- **查（直通）**：`workspaces.list`、新增 `notifications.list`、`learning.context.get`、`navigation.resolve`
- **增（直通）**：`workspaces.register`（注册本地代码工作区，免审批直通）、`notifications.mark_read`（标记通知已读，免审批直通）
- **删（人话审批）**：新增 `workspaces.delete`（移除已注册工作区）
- **前端视图实时联动刷新**：
  - 当 Agent 完成任何「增」直通操作，或用户在审批卡上点击「确认修改 / 确认删除」成功后，`FloatingAgentHost.vue` 自动派发 `studypilot:business-data-changed` 全局事件（携带受影响模块标识），触发当前激活的业务页面（工作台、今日任务、学习路线、学习资料、错题集、设置等）无缝重新拉取最新数据，无需用户手动刷新浏览器。

## 7. 每次交付的固定证据与安全边界

- 每次子阶段交付均须提供：Java 单元测试与集成测试、Python `agent-service` 桥接测试、前端 Vitest 组件与交互测试，以及在真实运行环境（`15173` / `18081` / `18100` / `8000`）上的端到端验证。
- 严格遵守「查与增零阻力直通、改与删人话确认、零代码黑话暴露」的用户体验标准。
