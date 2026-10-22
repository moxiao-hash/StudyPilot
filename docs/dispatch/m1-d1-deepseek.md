# M1-D1 DeepSeek Harness 控制与领域插件

此任务属于 StudyPilot 的离线 M1。开始前核对工作区 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m1-deepseek`、分支 `codex/harness-m1-deepseek`、共同基线 `33a39ff1c10f89d07b1ae6c7e9a96c859fb1f2bd`。派发卡落盘后起始 HEAD 为其后续文档提交，先实际核对再开发。不要在旧 H02 工作树或原 Harness 源仓改代码。H02 用户审阅仍待完成；本任务只推进由用户长期目标授权的离线实现，不宣称 H02 产品验收。

先读项目正式设计 `docs/superpowers/specs/2026-10-08-studypilot-harness-integration-design.md`、实施计划 `docs/superpowers/plans/2026-10-08-studypilot-pluggable-harness-runtime.md` 第 4 节、`contracts/agent-runtime/README.md` 与 Schema、`docs/verification/harness/m1-h03-runtime-readiness-20261021.md`、`docs/verification/harness/m1-studypilot-domain-source-audit-20261021.md`。若这些协调文件未在本工作树内，先只读查主项目同名绝对路径；不能用缺文件为理由猜测契约。

Owner 允许新建 `agent-plugins/studypilot/package.json`、`tsconfig.json`、`cordis.patch.yml`、`src/{index,control,interaction,events,protocol}.ts`、`domain/{persona,glossary,evidence-policy,learning-policy}.md`、`tests/**` 及 `docs/verification/harness/m1-d1-deepseek.md`。必要的构建支持文件须先在个人报告中列出精确路径和理由，不能修改原 Harness 核心、公共 H01 契约、Java、Python 管理面、Vue、模型密钥或其他 Owner 代码。完整 sdk profile 派生，保留原 loop、工具反馈、压缩与持久日志，禁用旧 SDK server 的私有 session map；一个根会话只存在一个受控 AgentHandle。禁止改用 sdk-minimal 或假的二次规划器。

先为并发 create、同 ID resume、prompt、cancel、steer、respond、close、重复答复、取消后迟到答复、终态后请求和事件投影写能失败的控制。然后在锁定的原 Harness 源码 `ddefc45fbc7f8e46dd73185e68295696d1297887` 上实现，并用实际原 Runtime 进程加固定 mock provider 证明第一轮工具调用、读真实 mock 工具结果后的再次推理、第二轮理解历史指代。保存最终插件树/persona、源日志、checkpoint、进程退出与无重复工具执行的证据。Mock 必须根据收到的消息决定响应，不能预填最终答案。Stop 后不新派发模型/工具，在飞结果与 MAX_TOKENS/FAILED/CANCELLED 如实投影；同 ID 重启走原 resume，不把重发 prompt 叫恢复。

领域包只使用已核实 StudyPilot 术语和合成事实，区分系统记录、用户给出的 30 分钟、模型建议与未知。`schedule.today.get`、`schedule.unfinished.get` 等 pending，以及写、LOCAL、coding、runner 工具继续禁用。不得触真实 Key、用户数据、付费模型、生产服务或数据库。若旧 Harness 依赖未构建或 Answerer 接口不能按契约使用，保留失败证据并报告准确阻塞，不用替代实现冒充原 Runtime 通过。

只提交自己允许的文件，个人报告写明实际 cwd、branch、起止提交、Owner diff、RED/GREEN、命令与退出码、原进程日志定位、未通过项。完成后在原执行会话回复 READY_FOR_CODEX 并停止；不 push/merge/deploy，不进入 M2。
