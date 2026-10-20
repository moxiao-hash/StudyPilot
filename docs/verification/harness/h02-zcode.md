# H02 ZCode 第十三轮原 R-Z16 整改证据

执行日期：2026-10-20。执行 Agent：ZCode；会话模型标签：`f535ffb7-ab30-473f-bf6a-477b0323d8a8/codex/gpt-6.1-sol`。

## 工作树与授权范围

- 执行 cwd：`/Users/moxiao/IdeaProjects/project-harness-h02-zcode`。
- 分支：`codex/harness-h02-zcode`。
- 起点：`2ca29e783a57fad37fdec1c91187aa136f583fa2`。
- 初始状态只有已知 `backend/mvnw.cmd` CRLF 工件；未编辑、未暂存该工件。
- 本轮只执行原 H02/M0 的 R-Z16 整改。只修改 Owner 的 `scripts/harness/capability-consumer*`、`web/tests/harness-capabilities/**` 和本报告；coverage JSON 无须变更。
- 任务书及 Codex Round13 报告、factory-source.py/json 已完整读取。Codex 历史证据保持只读。知识库、索引、全局偏好均未写入，由 Codex 归档。

## 根因和实现

上一轮在原始方法源码中搜索某处 `return new Dto(...)`，并且仅要求任一参数提到源入参，不能证明完整返回路径。块注释中的构造代码及条件分支后的构造返回都可被误认作整体来源证明。

本轮新增 Owner 共享实现 `scripts/harness/capability-consumer-factory-source.mjs`，CLI 与 Vitest 校验器均调用同一个函数，移除两份弱正则。相邻 `.d.mts` 只提供 TypeScript 声明，未修改公共编译器或契约。

支持语法明确限定为：一个无歧义的顶层 record、简单类型的有序组件、一个 `public static Dto method(Source source)` 工厂、完整方法体仅含 `return new Dto(...) ;`。每个构造参数必须按组件顺序直接调用该源入参的同名 `field()`、`getField()` 或 `isField()`，且调用无参数。参数数量必须等于组件数量。

- 分词按顺序处理注释与字符串/字符字面量。注释不产生代码 token；字符串保留为不可匹配代码的 literal token。引号内的注释符不会吞掉后续执行代码。
- 栈式括号匹配界定完整 record 和工厂体，支持单行及多行方法；不会把后续方法中的构造返回算进当前工厂。
- 对完整方法体做匹配，不搜索局部子串。有分支、多返回、包装调用、重赋值、额外语句、副作用参数或未知表达式时，均拒绝并给出 DTO、方法和具体原因。
- 全部有序组件逐项验证，常量、错位 getter、部分来源或额外构造参数均拒绝。
- record 中存在其他成员、显式/紧凑构造器、重载或不支持的声明上下文时拒绝，避免工厂看似正确但构造器改写事实。
- Unicode 转义在 Java 词法处理前展开，本有限子集不支持，直接拒绝；没有为指定坏例增加字符串黑名单。
- CLI 要求 DTO 文件唯一；测试校验器明确指定源码根时不回退读取另一个源码根。

Controller 继续采用既有直接调用或未覆盖的单次局部返回证明；工厂同样要求对完整受支持结构证明，不能以某处出现调用或构造就放行。

## RED → GREEN

新增 16 项持久 Vitest 控制，保留原有 58 项专项测试。修复前运行同一套件得到 10 failed / 61 passed（共 71 项），其中两项指定坏例均表现为 `expected true to be false`。其余失败覆盖重赋值、多返回、常量字段、字段错位、参数副作用、字符串伪造构造、相邻方法体混淆；合法单行、注释、参数重命名和 accessor 控制也已固化。

复核另发现仅 CR 结束行注释时可能吞掉实际代码，已补 CR/LF/CRLF 三项控制：修复前 CR 用例失败，修复后全部通过。

修复后：

| 检查 | 结果 |
| --- | --- |
| `npm --prefix web test -- tests/harness-capabilities/ tests/harness-baseline/` | 74/74，59 capability + 15 baseline，退出 0 |
| `npm --prefix web test` | 37 文件，402/402，退出 0 |
| `npm --prefix web run typecheck` | 退出 0 |
| 五组旧 CLI 控制 | 25/25，含各组重复正本 |
| 新工厂来源 CLI 控制 | 10/10，含本组正本与两个新增合法变体 |

完整前端测试仍出现现有 localStorage 实验提示、Pinia injection 和无匹配路由警告；测试退出 0，不将其描述为零警告。

## 隔离源码 CLI 证据与正确计数

从 Codex Round13 的六个脚本复制到 Owner `scripts/harness/capability-consumer-round13-{suite}.py`，仅更换独立输出路径并增加失败时非零退出断言；factory-source 另增加合法及字段来源控制。没有执行会覆盖 Codex JSON 的历史脚本。结果保存在同目录 `capability-consumer-round13-{suite}.results.json`。

| suite | 结果 | 正本计数 |
| --- | --- | --- |
| recheck | 9/9 | 1 |
| extra | 5/5 | 1 |
| additional | 5/5 | 1，另有合法局部返回 |
| transform | 3/3 | 1 |
| factory | 3/3 | 1 |
| factory-source | 10/10 | 1，另有两个合法工厂变体 |

旧五组是 **9 + 5 + 5 + 3 + 3 = 25**，不是上一轮报告误计的 24；加本轮工厂来源组 10，共 **35/35 次控制**。各组重复正本均纳入计数，未称为 35 个不同变异。

新组正本退出 0；注释内假构造、条件 null 路径、部分常量字段、错误字段映射、源入参重赋值和字符串假构造、CR 后的条件返回均退出 1。合法参数重命名且含无害注释、合法单行完整方法均退出 0。错误信息包含 `LearningTaskResponse.from` 及控制流、直接构造或具体组件映射原因。结果 JSON 的 head 是执行时未提交改动所基于的起点 HEAD，不伪称为尚未创建的提交。

## 证明范围、限制与交付

所有源码变异只针对临时隔离副本；没有修改生产 Java、生产 Web、router、公共 Schema/metadata/编译器、其他 Owner 或共享 docs。这里证明的是有限源码形态及同名逐字段映射，不是任意 Java 全程序分析，也不证明源 getter 内部语义、编译可行性、Jackson 运行时序列化或服务运行行为。未执行 javac、JVM、真实业务请求、真实数据或付费模型评测。

未安装依赖、重启服务、更改模型或密钥、移动清理工作树、push/merge/deploy；未操作定时任务，保持暂停；未进入 M1/H03。

交付状态：**READY_FOR_CODEX**。本地提交后等待 Codex 独立验收，不宣称 H02/M0 或最终三端交叉验收已通过。提交哈希见交付回复及本分支 HEAD；本报告随实现与证据同一提交交付。
