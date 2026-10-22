# M1 最小 StudyPilot 领域素材核查（2026-10-21）

状态：只读核查。本文给离线 mock 与首版领域规则提供来源，**不是**真实用户记录、已启用工具或模型效果证明。下列源码路径相对于 H02 MiniMax 工作树 `.worktrees/h02-minimax/`，文件来自固定提交 `62a35d47`，语义来自 DeepSeek 固定提交 `f32942ac`。H02 Manifest 中的 `allowed` 表示候选，真正开放仍需后续会话权限和调用边界验证。

## 三个离线对话问题

| 用户问题 | 可核实的项目事实 | 回答边界 |
| --- | --- | --- |
| “我现在进度怎样？” | `learning.context.get` 汇总学习状态、当前路线和 warning，见 `backend/src/main/java/com/moxiao/studypilot/agent/tool/AgentLearningContextService.java:45-77`。路线的必修完成数和总数来自 `backend/src/main/java/com/moxiao/studypilot/roadmap/application/RoadmapQueryService.java:201-221`；紧凑节点投影见 `backend/src/main/java/com/moxiao/studypilot/agent/tool/AgentRoadmapMapResponse.java:21-39`。 | `roadmap=null` 表示尚未加入路线，不能说进度为 0%。大结果可能变为 `{warning, originalBytes, truncated}`，见 `backend/src/main/java/com/moxiao/studypilot/agent/tool/AgentToolRegistry.java:82-96`；截断时不能补造指标。 |
| “下一步先学什么？” | `roadmap.current.get` 给节点 ID、代码、标题和显示状态，见 `backend/src/main/java/com/moxiao/studypilot/agent/tool/AgentRoadmapMapResponse.java:63-73`。状态规则见 `backend/src/main/java/com/moxiao/studypilot/roadmap/application/RoadmapQueryService.java:442-463`。若要目标、前置条件或估时，按真实 nodeId 再查 `roadmap.node.get`，返回字段见 `backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapNodeResponse.java:5-27`。 | 紧凑路线不含完整节点蓝图。不能猜教材内容、前置条件已完成或节点已经解锁。无路线时先说明状态并询问目标。 |
| “今天只有 30 分钟呢？” | 30 分钟是用户本轮给出的限制。现有任务的日期、估时、状态与实际用时见 `backend/src/main/java/com/moxiao/studypilot/learning/api/LearningTaskResponse.java:10-37`；节点估时见 `backend/src/main/java/com/moxiao/studypilot/roadmap/api/RoadmapNodeResponse.java:14-18`；用户真实学习上限与可用时段见 `backend/src/main/java/com/moxiao/studypilot/user/api/UserSettingsResponse.java:11-37`。对应候选工具为 `learning.tasks.list`、`roadmap.node.get`、`settings.learning.get`。 | 只能提出依据现有事实的可尝试安排，不能保证完成或说系统已排定日程。用户未配置设置时，`settings.learning.get` 返回不存在错误；`learning.context.get` 的默认时区不能冒充真实设置。 |

## 当前不能借用的日程来源

H02 Manifest 将 `schedule.today.get` 与 `schedule.unfinished.get` 列为 pending。前者调用同日起止的 `getOrCreate`，但服务要求连续七日窗口；后者调用 `getOrCreate`，在没有既有排期时可能创建或刷新数据库行。见 `backend/src/main/java/com/moxiao/studypilot/agent/tool/AgentReadToolConfiguration.java:121-151`、`backend/src/main/java/com/moxiao/studypilot/roadmap/application/RoadmapScheduleService.java:73-110,317-320`，以及 H02 元数据第 784～850 行。离线 mock 不得把这两个候选工具当作已通过的真实只读能力，也不得把失败解释成“今天没有安排”。

领域规则的首版应区分系统事实、用户给出的时间约束、模型建议和未知状态。合成 fixture 应覆盖有路线、有任务、无路线、无设置、截断和工具错误；每个回答保留其事实来源。前端页面定位只能帮助选择查询对象，不能替代服务端事实或 owner 校验。

M1 实施范围和用户试用标准见[当前实施计划](../../superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md)。
