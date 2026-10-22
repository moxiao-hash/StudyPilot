# M1-Z1 ZCode 薄管理面与离线悬浮入口

此任务属于 StudyPilot 的离线 M1。开始前核对工作区 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-zcode`、分支 `codex/harness-m1-zcode`、共同基线 `33a39ff1c10f89d07b1ae6c7e9a96c859fb1f2bd`。派发卡落盘后起始 HEAD 为其后续文档提交，先实际核对再开发。不要在旧 H02 工作树或主目录的未提交文件中实施。H02 用户审阅仍待完成；本任务只推进由用户长期目标授权的离线实现，不宣称 H02 产品验收。

先读正式设计 `docs/superpowers/specs/2026-10-08-studypilot-harness-integration-design.md`、实施计划 `docs/superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md` 第 4 节、`contracts/agent-runtime/README.md` 与 Schema、`docs/verification/harness/m1-h03-runtime-readiness-20261021.md`、`docs/verification/harness/m1-studypilot-domain-source-audit-20261021.md`。若协调文件未在本工作树内，先只读查主项目同名绝对路径；不能凭旧 SDK 假设补契约。

Owner 允许新建 `agent-service/app/runtime/**`、`agent-service/app/integration/**`、`agent-service/app/api/**`、相应 `agent-service/tests/**`、`web/src/modules/floating-agent/**`、相应前端测试与 `docs/verification/harness/m1-z1-zcode.md`。仅可最小修改 `web/src/components/AppShell.vue` 和 `web/src/app/router.ts` 以挂离线悬浮入口。`agent-service/app/config/**` 或 Vite 代理若确实必需，先在个人报告列精确文件与理由。不得编辑 DeepSeek 插件、Java、旧 `ai-service`、旧 `AssistantView.vue` 或 `web/src/services/current/assistant.ts`，不得退役旧入口。

Python 管理面保存业务 session 到隔离 worker 的持久映射、实例/排队上限、空闲回收、事件投影与游标，不创建第二个 AgentHandle；所有 create/prompt/cancel/steer/respond/subscribe/close 均转发唯一 TS 控制插件。事件先持久化再发布，同 session 的 eventId/1-based sequence 去重且有序，断线用同 ID 与游标续传；过期游标给明确错误和快照恢复。Stop 阻止新派发，不谎称回滚在飞工具；重启走原 resume，不重发旧 prompt 或重复工具。慢客户端和 worker 无法恢复时报告真实状态。

Vue 在任意业务页提供清楚标明“离线演示/合成数据”的悬浮入口，显示消息、工具过程、Working、Stop、断线与恢复，兼顾鼠标、键盘和触屏。Agent 服务故障不阻断原手工业务。先写失败测试，再实现 Python 映射/事件/Stop/恢复及组件交互；最后与 DeepSeek 的固定提交连用真实原 Runtime 进程+mock provider，完成“当前进度/下一步”后追问“只有 30 分钟”的多轮网页演示。仅 Python fake 或组件测试不能当接入验收。

M1 不使用真实 Key、真实用户数据、付费模型、业务写工具、生产部署或任意 coding/shell/文件/网络出口。只提交允许的 Owner 文件。个人报告写实际 cwd、branch、起止提交、diff、RED/GREEN、单测、浏览器与原进程证据及未通过项。悬浮交互界面成型时停在可运行状态通知 Codex，请用户试用；完成后原会话回复 READY_FOR_CODEX 并停止，不 push/merge/deploy 或进入 M2。
