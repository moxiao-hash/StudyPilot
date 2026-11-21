# StudyPilot M4 受治理的任务状态变更

2026-11-21。T3 Code 集成分支 `codex/harness-m4-integration`，候选代码 `79ae4f3496b426e2142ccfd7f5680ac1503fa893`，M3 基线 `a1a479009df5e15bc654689f84a920a0ac1b57f8`。T3 管理的隔离工作树位于 `/Users/moxiao/.t3/worktrees/StudyPilot/codex-harness-m4-integr-301015fc38f8786d`，对应项目主目录 `/Users/moxiao/IdeaProjects/StudyPilot`。原 Harness 固定 `ddefc45fbc7f8e46dd73185e68295696d1297887`，控制插件固定 `edc94ffa3f1d6a4b3357d25f764320a956dfe11f`。

本阶段在隔离 H2 环境交付 `learning.task.update`。Harness 提议变更任务，Java 保存待确认操作，浮窗展示任务、目标状态和预期版本。用户点击确认后，Java 才执行业务变更。拒绝、过期和版本变化通过 Java 状态表达。重复提交同一个预览复用操作记录，重复确认只返回权威结果。断线后回读状态，刷新时恢复原操作卡。默认应用装配关闭该功能，试用使用固定离线 provider 和合成数据。

- Java 治理与学习任务合同回归 24 项通过。覆盖预览后任务版本不动、同键同参复用 action 和 execution、同键异参冲突、跨用户拒绝、超时与租约恢复路径，以及陈旧版本无法提交业务变更。
- 真实 Chrome、原 Harness、Python 和隔离 Java HTTP 共 64 项浏览器检查通过。先预览后拒绝，再重新预览并确认。整页刷新后显示两条各自的终态。Java fixture 复查合成任务结果为 COMPLETED 且版本恰好增加 1。浏览器和 Vite 的自建进程回收通过。最后一次执行为 `.studypilot-runtime/m4-evidence-03/`。
- Python 全量 494 项通过、1 项跳过。回归模拟 Java 提交后响应丢失，确认下一次查询使用 GET，且跨用户与跨会话的决策请求到不了 Java。真实浏览器和 Java 分别复验了正常路径。
- Vue 浮窗 157 项通过，包含生产包边界。较早发现既有登录页开发组件被打入生产包，修正 `import.meta.env.DEV` 的静态分支后重新构建，边界回归通过。
- T3 ZCode 在独立工作树交付确认卡，提交 `6df97948140108eda9d8b33c69f86b5856eb2a98`。Codex 独立复验后纳入集成。MiniMax 的初始独立测试因免费上游 429 终止，经核对只有历史 `mvnw.cmd` 行尾变化。相关验收由 Codex 在集成树完成。

下级 Agent 默认路由更新为 Mix-Plus。Kimi 和 WorkBuddy 的既有配置已核实，ZCode、MiniMax 与 DeepSeek Harness ACP 更新并回读。T3 `delegate_task` 对明确可选的 provider 显式传入模型 ID，避免使用目录首项。模型配置验证不含实时报价或模型调用。

请审查三个动作，预览前后任务状态、拒绝后重新预览、确认后刷新回读。M5 处于阶段审查门禁。
