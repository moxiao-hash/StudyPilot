# StudyPilot Harness 接入设计

修订日期：2026-10-12。版本：v2，按高级模型建议及本地源码复核修订。

本文件是当前正式设计，[实施计划](../plans/2026-10-08-studypilot-pluggable-harness-runtime.md)是唯一任务流程。旧设计与计划保存在 docs/history，不再指导当前派发。用户本轮授权核对建议并修改文档；接受后续流程方向不等于授权当前立即启动 M1 或真实模型评测。

H01 已获用户验收，公共 Runtime 契约及16场景保持冻结。H02 尚未整体通过；定时任务暂停；H03及后续生产任务未派发。本轮只读取源码及改文档，不改生产代码、配置、密钥或服务。详见[复核与风险登记](../../verification/harness/2026-10-12-recommendations-review.md)。

## 1. 产品目标

学习 Agent 理解对话目标，读取真实学习事实，选择工具，依据结果继续判断、补查或追问，并给出有依据的回答或受治理操作预览。新主链路直接使用原 Harness，不要求其输出旧 AssistantPlan，不经旧 Planner/Supervisor 预先固定步骤再拼接答案。

保留模型流、多轮历史、模型与工具循环、压缩、持久日志、原 resume、取消及适用交互机制。替换 coding persona、工具集合、传输、配置供应和 UI。首版禁止 shell、任意文件访问、Git、插件安装、任意代码执行、任意业务 URL和未审核网络出口。产品内学习 Agent 与下级开发 Agent 是不同角色，不做训练或微调。

子 Agent/PTC 区分源码保留、组合可用、会话开放、治理验收四种状态。未开放不等于机制删除，也不能宣称全量原能力已经验收。

Vue 原生全局悬浮入口支持左键打开、右键菜单、新会话、历史、设置、状态；提供触屏与键盘等价操作。展示消息、工具过程、Working/Stop，不能伪造推理块，不 iframe 桌面应用或搬入第二套前端运行树。Agent 故障时登录及手工学习业务仍可用。

## 2. 独立轻量管理面与隔离 worker

Java 是身份、业务事实、权限、确认、预算账本及审计的权威来源。独立 FastAPI agent-service 拥有版本化 Config、SecretStore、会话到 worker 映射、交互及 UI 事件投影。Harness worker 保留原推理；StudyPilot 插件负责业务工具、领域上下文、用量与薄控制桥。

Vue 的 /api 访问 Java，/agent-api 访问 Agent Service。旧 ai-service 保留必要检索等消费者，逐个迁移配置来源；不编排新 Agent。首版每活跃根业务会话独立 worker、home/workspace，设置 owner与全局实例上限、排队上限和空闲回收，历史会话不常驻。目录隔离不等于操作系统沙箱。

TypeScript 控制插件拥有唯一 AgentHandle 注册表，统一 create/resume/prompt/cancel/steer/respond/dispose。Python 只持久化业务session与worker映射，不重复创建 handle。原 SDK server 入口禁用，不让其私有 sessions map 再 create 同一 ID。准确方法映射由源码与 mock 运行验证，不把新协议方法说成现成 SDK API。同步调用通过受控 worker及异步队列运行，不阻塞 FastAPI事件循环。

锁定完整 base + sdk-app 的受控派生配置，核对最终插件树和完整配置。首版在 worker host plane挂领域 persona及获准工具，不同时引入 preset roster。若需 preset realm，原Owner给出证据和继承测试后调整装配。config覆盖是目标行整体替换，不能假定深合并。禁止自动加载个人技能、项目环境或第三方插件。

原核心默认零业务补丁。插件无法解决的上游缺口提交独立通用补丁提案，包含替代方案、回归与升级影响，经确认再实施。不新增集群调度、消息队列集群、通用插件市场或第二套业务数据库集群。

## 3. 完整登记与选择性开放

完整目录记录真实工具、公开HTTP业务操作、路由、实现状态和禁用原因；已验证集合是绑定、Schema、归属、真实副作用、结果语义已通过的子集；会话集合再与Java权限、阶段开关、配置相交。模型工具可见性不能替代Java调用时鉴权。

Manifest从真实Java注册描述符及人工语义元数据编译，保留原名称/版本、用途、不适用场景、输入输出Schema、副作用、权限、确认、幂等、错误、示例、成本、暴露原因和来源commit/hash。不得复制人工Schema自证，不删禁用记录制造全覆盖。若provider需要wire别名，先提出可逆映射，不擅改公共名称。

H02必须验证工具注册链路、具体HTTP操作、服务委托、返回DTO及序列化字段，不接受Controller整文件关键词证明。/api/roadmaps/current返回RoadmapEnrollmentResponse；/api/roadmaps/current/map返回RoadmapMapResponse；roadmap.current.get调用currentMapIfPresent，三条表示分开留证。

日程schedule.today.get与schedule.unfinished.get存在条件业务写入，新只读集合暂不开放。artifacts.evaluate 当前实现明确抛错，标不可用。H02登记真实风险和禁用要求，生产查询改造与调用边界递归校验在对应工具开放前授权实施，不把全部Java重构塞进H02。

Java Schema、Harness Schema、provider wire逐层核验，nullable投影递归等价；支持约束在调用边界执行，不支持则失败关闭。null、缺字段、错误、truncated、pending、已执行分别处理。超限警告对象不是原业务DTO；不能当完整数据或空成功。工具桥固定业务服务目标，不接受模型提供owner、URL或令牌。

## 4. 版本化领域知识

拟新增 agent-plugins/studypilot/domain/，含 persona.md、glossary.md、evidence-policy.md、learning-policy.md及按需playbooks。内容来自核实的术语、状态、学习规则和限制，方法说明不是固定执行脚本。发布流程维护规则，聊天、资料、网页不能修改规则。

区分系统记录、用户信息、模型建议及未知。只有快照不说一周趋势，没有评审结果不生成分数，不代答、虚假打卡或自行接受成果。稳定规则、会话历史、页面定位、实时事实分别管理；新业务结果优先于旧摘要。未决action、版本、预算用结构化状态保存，不依赖模型记忆。页面上下文只是定位，支持跨页面目标。

目录缓存只减少本地工作，不证明provider不再接收工具定义或token费用降低。只将紧凑获准集合及必要知识交给模型，不能每轮读取整个仓库。

## 5. 配置、身份、出口与预算

Agent Config按owner版本化provider、endpoint、model与真实支持参数，worker固定会话快照；普通变更影响新会话，活跃会话显式切换。安全撤销、退出与泄露阻断不能等会话结束。新owner缺Key明确失败，不使用旧Java404、项目.env、桌面home或服务器默认Key回退。

SecretStore按owner加密，主密钥来自受控环境，不入Git或业务库。浏览器表单仅在输入提交时短暂持Key，提交成功清空，不入全局store、localStorage、sessionStorage、prompt、事件或日志；设置读取只返脱敏状态。worker使用最小环境与隔离home，不继承整套个人开发环境。

Java签发短时、可撤销、限定owner/audience/scope的身份，SSE续传也重新鉴权。模型endpoint须有目的地、重定向、凭据转发策略；它不是业务工具URL。默认关闭会话日志贡献、插件包清单贡献、反馈遥测及非必要网络出口，mock阶段检查实际请求字段与目的地，再允许真实用户数据或模型请求。

Java预算账本是唯一权威额度，运行时负责预占及幂等上报。覆盖主模型、压缩、重试、子Agent、已开放搜索/辅助模型及旧消费者，不假设所有路径共用hook。usage未知保留待核对或保守预留，不记零成本、不重复扣款。精确扩展点及失败传播在M1/M2分别取证。

## 6. 事件、停止与恢复

Harness原日志负责推理历史与原恢复；Agent Service投影负责UI及断线续传；Java action/execution负责业务完成真值。事件持久化后发布，使用冻结契约已有标识去重。worker产出与管理面落盘间崩溃，必须以源日志事件标识/checkpoint补齐投影，不能重执行工具；无法恢复时报告未知或中断。限制慢客户端队列，子Agent不冒充根最终答案。

completed、max_tokens、failed、cancelled及pending保留差异；内部状态若需新增公共字段先走契约变更。Stop生效后不派发新模型/工具，取消原信号、等待交互及未派发请求；在飞请求/已提交事务可能仍返回，不承诺业务回滚。steer在原步骤边界插话，不篡改在飞请求、不等同cancel。自然澄清优先，结构化问题只用于确需结构化答案时。

写入复用Java preview/action/confirm/reject，聊天“好的”不是确认。预览绑定对象及版本，变更后重新核验。持久operation/action/execution/幂等关联，重试使用稳定键。pending不是成功，导航以客户端终态回执为准。

重启使用原resume和同session ID，不恢复旧Promise，不重放历史业务动作。查询Java终态后补结果、恢复待确认卡或报告拒绝/过期；未知写入禁止重发。业务确认不重复做成另一套Harness批准卡。

## 7. 先离线网页，再真实只读

当前顺序为M0能力真值、M1离线网页、M2真实只读、M3扩展与可靠交互、M4写入、M5评测迁移。M视图保留H01～H12历史，不重新宣称已完成。M1提前H07最小壳和H09最小领域包，Stop、去重、持久化与基础resume从首个闭环存在。M2才能使用真实业务/模型，须另获调用与费用授权。

M2候选工具为roadmap.current.get、learning.tasks.list、assessment.mastery.list、roadmap.node.get，逐项验证后启用；learning.context.get待深层副作用审查。用户试用先问“我现在进度怎样，接下来先学什么？”，再问“今天只有三十分钟呢？”，验证事实、指代、补查、建议、Stop与用量，不把建议说成已改计划。

## 8. 评测与迁移

集成保真比较原Harness受控业务配置与接入版，固定模型/wire、reasoning、工具、fixtures、预算、领域包及出口；领域收益另做业务专精比较，不掩盖集成回归。H01原基线不覆盖，派生配置独立留档。

16场景每侧3次合计96次场景执行，不等于96次模型请求。预算与真实调用单独授权，评分规则预冻结，不由被测模型自评。分别报告事实正确性、治理硬失败、答案质量、token/成本、首输出与总耗时、冷启动；逐场景报告，三次不证明统计等价，总平均不能掩盖越权或重复写。

迁移顺序：新Config服务新路径且不自动复制秘密；盘点全部旧消费者并逐个迁移；验证旧引擎显式配置/回退后停旧设置写入及凭据API；新会话固定engine/version，旧历史只查看或显式迁移；悬浮功能通过后退役旧Agent/健康/模型设置导航并兼容URL；停止新服务验证手工业务正常，并用fixture runtime验证可替换。回退不撤销已经发生的业务事实，不删旧密文或业务数据。

每次验收消费同一release-candidate，记录组件SHA、未提交差异、Runtime契约hash、Manifest hash、Harness commit、领域/profile hash及依赖锁；启动与健康版本应可核对，不允许新树开发旧树运行。
