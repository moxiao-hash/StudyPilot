# H02 证据与接口约定：MiniMax Code（2026-10-21 owner follow-up）

状态：**READY_FOR_CODEX**（最新 DeepSeek 元数据已重编译；仅本地提交，停止等待 Codex 独立验收）。

## 2026-10-21 最新元数据同步与确定性复验

本节为当前交付证据；后续 Round 5 章节保留为历史，不代表当前路径、状态或本轮执行结果。

### 环境与边界

- 实际 cwd：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-minimax`。
- 分支：`codex/harness-h02-minimax`；进入时 HEAD / 本次编译来源 HEAD：`6f131ec6ca1859031478ad659e5e1fb5d325d1eb`。
- 进入时已有 `M backend/mvnw.cmd`（189 行增删的换行工件）；本轮保持其原始字节，不暂存、不提交。
- DeepSeek 来源：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-deepseek/contracts/agent-capabilities/metadata.yaml`，来源分支 `codex/harness-h02-deepseek`，HEAD `e23de6c`；其元数据没有未提交修改，仅已有相同的 `backend/mvnw.cmd` 工件。
- 旧共享交接路径 `/Users/moxiao/IdeaProjects/project-main-integration/docs/协同开发交接说明.md` 不存在。按现有 worktree、源码、冻结计划及两个 owner 个人报告恢复；未扩大检索到其他工作区。
- 已读取 Obsidian 长期偏好、维护规范与 P004 项目入口；本轮用户限定仅 owner 文件、测试及个人报告，因此未回写共享交接或 Obsidian。
- 未 push / merge / deploy / 付费模型调用 / H03；Java 导出仅使用离线 Maven 和测试 H2 内存数据库，未操作业务数据库或启动持久服务。

### 两阶段诚实溯源机制（Two-Stage Provenance）

#### 为什么编译产物不能自引用自身的交付 Commit？
Git 提交哈希由提交对象内容（包含其指向的树对象 SHA、父提交、作者、提交时间与消息）经 SHA-1 计算得出。若生成产物 `manifest.json` 中的 `sources.commit` 写入包含该 `manifest.json` 自身的交付 Commit，将陷入因果死锁（修改文件内容必然导致树对象哈希改变，进而导致最终 Commit 哈希改变，使得文件内部记录的哈希立即失效）。因此，**产物记录的 Commit 必须是产生该产物时所依据的固定源码 Commit（Source Commit）**。

#### 两阶段提交流水线设计
1. **阶段一（Stage 1: Descriptors & Source Commit）**：
   - 提交 Java 描述符规范化导出器 `HarnessCapabilityDescriptorExportTest.java`、全量回归与稳定性测试 `compile-agent-capabilities.test.mjs`、`capability-source-exporter.test.mjs`、**经规范化导出的真实描述符 `contracts/agent-capabilities/generated/descriptors.json`（固定 SHA256 `14471f9e…`）** 以及文档说明。
   - 关键约束：消费端（ZCode `capability-consumer-verify.mjs`）会从 `manifest.sources.commit` 检出 `git show <sourceCommit>:contracts/agent-capabilities/generated/descriptors.json` 并比对哈希；因此 Stage 1 **必须已包含目标 `descriptors.json`**，否则跨端检出历史描述符会导致 `ERR_COMMIT_DESCRIPTORS_HASH_MISMATCH` 拦截。
   - 产出固定的 Stage 1 提交 Hash（`STAGE1_COMMIT`）。
2. **阶段二（Stage 2: Manifest Artifact Commit）**：
   - 在 Stage 1 固定 HEAD 基础上，以 Stage 1 的真实 `descriptors.json` 与 DeepSeek 最新 `metadata.yaml` 运行编译器生成：
     - `contracts/agent-capabilities/generated/manifest.json`（其 `sources.commit` 自动记录为 `STAGE1_COMMIT`，且 `sources.descriptors_hash` 记为 `14471f9e…`）
   - 如此一来：
     - `manifest.sources.commit` 精准指向 Stage 1；
     - `git show <manifest.sources.commit>:contracts/agent-capabilities/generated/descriptors.json` 计算得出的 SHA256 **百分之百等于 `14471f9e`**；
     - ZCode 及任意消费者不管是静态文件读取还是按 commit 回溯校验，两端哈希完全闭合！
   - 提交 `manifest.json` 及核验证据文档。

### RED → GREEN 与改动

1. 新增当前输入与生成产物一致性、65 工具及 exposure 分布断言。重编译前 2 项均失败：旧产物 metadata hash 为 `0c5f714d…`，分布为 28 allowed / 33 disabled / 4 pending，`schedule.unfinished.get` 错为 allowed。
2. 编译器测试移除已失效的绝对旧路径；默认优先本 checkout 元数据，否则使用相邻 `h02-deepseek`，也可显式传入 `H02_METADATA_PATH`。
3. 重新从本树真实 Java 注册表导出时发现 `Map.of` 迭代顺序跨 JVM 漂移。先补导出规范顺序回归并确认失败，再在 owner 导出测试中递归排序 Schema 对象键和无序 `required` 集合，其他数组顺序保留。与进入时描述符作语义比较一致，仅对象顺序和 required 顺序规范化；业务源码与契约语义未改。
4. 两次独立 Maven/JVM 导出后的 descriptors 字节完全相同；从最新 DeepSeek 元数据和当前 MiniMax 描述符/Schema 重编译两次，manifest 字节完全相同。
5. `schedule.unfinished.get` 当前为 pending，保留 Java READ/NONE 事实及合法成功示例，元数据说明条件业务写入与治理暂缓；本轮未执行真实业务副作用复现。

### 检查命令与结果

```bash
# RED：重编译前 2 fail，重编译后包含于全量 GREEN
node --test --test-name-pattern='generated manifest stays synchronized|H02 exposure inventory' scripts/compile-agent-capabilities.test.mjs
# RED：导出规范化前 1 pass / 1 fail，规范化后包含于全量 GREEN
node --test scripts/harness/capability-source-exporter.test.mjs
# GREEN：规范化后以两个独立 JVM 各运行一次，每次 1 test / 0 failures / 0 errors
(cd backend && ./mvnw -q -o test -Dtest=HarnessCapabilityDescriptorExportTest)
# GREEN：45 compiler + 2 exporter + 5 structure verifier + 91 H01 = 143 pass / 0 fail
node --test scripts/compile-agent-capabilities.test.mjs scripts/harness/capability-source-exporter.test.mjs scripts/harness/capability-source-verifier.test.mjs scripts/harness/runtime-contract.test.mjs
# 确定性编译（本轮实际连续编译并比较字节）
node scripts/compile-agent-capabilities.mjs --metadata /Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-deepseek/contracts/agent-capabilities/metadata.yaml
```

正向控制包含合法本地 `$ref`、Schema 形式 additionalProperties、合法完整基线和治理暂缓工具的合法成功示例；负向控制包含伪造 handler、缺失来源/Schema、未知或遗漏工具、写工具/编码工具违规放行、鉴权字段注入、类型/枚举/数值约束、非法 `$ref` 与 additionalProperties 等。

另以独立 Node 断言核对：所有输入文件原始字节 SHA256 与 `sources` 一致；4 个 Java 来源文件在编译 HEAD 和当前工作树字节一致；65 个描述符 handler 和 manifest handler 对应源码提取绑定；所有 registration/output_schema 来源路径存在；H01 Runtime Schema 与共同基线 `16b37d34…` 字节一致。

| 检查项 | 当前结果 |
| --- | --- |
| Manifest 工具总数 | **65** |
| Exposure | **27 allowed / 33 disabled / 5 pending** |
| Metadata SHA256 | `10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982` |
| Descriptors SHA256（两次 JVM 相同） | `14471f9eeda5c57c878a9b4859d7d7f65b91b59f5bdaa8f842fa5665326af7d3` |
| Java source SHA256 | `13ff8548e69cf9c4d7fecb99e299b0f44d005afc25347cf7964847c0468ba6c8` |
| Manifest SHA256（两次编译相同） | `0fbdc21ce7944c5bbead24a21d3271ba837240e359a9064e7e65ae4c6ecd6ef4` |
| H01 Runtime Schema SHA256（冻结值一致） | `df5950c9f9b482b4bea8a21c67e7cad4c5098bd342ce11139199ec9cc6bc5923` |
| Manifest sources.commit | `0bc6b157a3a8494f45d449c0be3646add536c135`（精确指向已包含规范化 descriptors 的 Stage 1 提交） |
| git show sources.commit 描述符 SHA256 | `14471f9eeda5c57c878a9b4859d7d7f65b91b59f5bdaa8f842fa5665326af7d3`（100% 吻合） |
| ZCode 真实 Consumer CLI 验证 | `34/34 checks PASSED, 0 failures`；负例探针（篡改 hash 报 `ERR_COMMIT_DESCRIPTORS_HASH_MISMATCH`，伪造 commit 报 `ERR_FORGED_SOURCE_COMMIT`）均严格失败关闭（exit 1） |

本轮交付采用两阶段提交：
1. **Stage 1 (Descriptors & Source commit)**: `0bc6b157a3a8494f45d449c0be3646add536c135`（Java 规范化导出器、规范化生成的真实 `descriptors.json`、编译同步与回归测试、两阶段机制设计）。
2. **Stage 2 (Manifest Artifact commit)**: 在 Stage 1 基础上编译生成并提交 `manifest.json`，产物内部 `sources.commit` 精准记录 Stage 1 源码 Hash，并附带本报告最终核验结果。`tool-bindings.json` 重新导出无差异。两阶段均未推向远端。

---

# 历史：Round 5 审查整改交付

## 0. ACKNOWLEDGED（环境与核验基准）

| 项目 | 实际值 |
| --- | --- |
| 工作树 / cwd | `/Users/moxiao/IdeaProjects/project-harness-h02-minimax`（显式进入新树，未在原 Task33 目录操作） |
| 分支 | `codex/harness-h02-minimax` |
| 共同基线 HEAD | `16b37d34c882a17e7bc45c69c84411f28f52bff8` |
| 审查基准 (Round 5) | `a354f5a7f64cf12e795c3482387c7c1d38056386`（实现 `50544d505cefd30fc5550f6247c8175aa0ccb57b`） |
| Codex 审阅意见 | `CHANGES_REQUESTED`（见 `docs/verification/harness/h02-codex-minimax-round5.md` 及 `h02-codex-minimax-round5-extra-probes.json/mjs`） |
| 当前 UI 模型标签 | `MiniMax Code`（系统 prompt 声明）；真实 provider model ID：**未知** |
| 边界遵从 | 离线执行，未 push / merge / deploy，未改动模型配置或密钥，未重启服务，未动数据库，未进入 H03 |

---

## 1. Codex 第五轮审查缺陷与 R-M11 整改清单

### 1.1 R-M11: 正确 root 上下文解析本地 $ref，执行 Schema 形式 additionalProperties，对齐关键字执行与声明
- **本地 $ref 解析与失败关闭**：
  - 在 `validateValueAgainstSchema` 及 `capability-source-verifier.mjs` 中实现 `resolveRef(ref, rootSchema)`：
    - 正确在根模式（如当前工具的 `inputSchema` 或 `outputSchema`）上下文中解析形如 `#/$defs/N` 的本地引用；
    - 严格校验引用格式：必须是以 `#/` 开头的内部路径，对未解析路径（如 `#/$defs/missing`）或非标准格式直接抛出异常拒绝（拦截 `unresolved ref`）；
    - 对引用解析后的目标 Schema 递归执行完整类型与约束校验（拦截 `local ref invalid value`）；
- **执行 Schema 形式的 additionalProperties**：
  - 当 `additionalProperties` 为对象（子 Schema）时，对未在 `properties` 中显式声明的额外字段值递归执行该子 Schema 校验（拦截 `schema additionalProperties` 非法字符串传给 integer 属性）；
  - 当 `additionalProperties` 为布尔值时：`false` 拒绝任何未允许属性，`true` 允许通过；
  - 对任何非法类型（非布尔且非对象）的 `additionalProperties` 在模式检查阶段直接报错失败关闭；
- **编译器与结构验证器行为及关键字盘点完全对齐**：
  - `compile-agent-capabilities.mjs` 与 `capability-source-verifier.mjs` 逻辑完全对齐，白名单内所有 assertion 关键字（`$ref`, `type`, `properties`, `required`, `additionalProperties`, `items`, `enum`, `const`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `minLength`, `maxLength`, `pattern`, `format`, `minItems`, `maxItems`, `uniqueItems`, `anyOf`, `oneOf`, `allOf`, `not`, `if`, `then`, `else`）均具备真实执行语义，遇到不支持关键字直接拒绝；
  - 修正过往陈述：精准描述当前实现的白名单校验集合，声明与执行严格一致；
  - 增补合法控制用例与非法语义用例，不依赖魔术命名或哨兵硬编码。

---

## 2. RED 证据（整改前 3 项额外探针失败记录）

在整改前运行 Codex 第五轮额外探针 `h02-codex-minimax-round5-extra-probes.mjs`，3 项非法变异探针被接受：
```
✖ local ref invalid value: actual accept (expected reject)
✖ unresolved ref: actual accept (expected reject)
✖ schema additional properties: actual accept (expected reject)
```
在 `scripts/compile-agent-capabilities.test.mjs` 中预先添加对应负例及合法控制断言：
```
✖ negative: compiler rejects local $ref invalid value
✖ negative: compiler rejects unresolved $ref
✖ negative: compiler rejects schema additionalProperties invalid value
✔ control: compiler accepts valid value resolved through local $ref
✔ control: compiler accepts valid value conforming to schema additionalProperties
```

---

## 3. GREEN 证据（整改后）

### 3.1 Codex 第五轮独立探针全量通过（4/4 + 4/4 全绿）
1. **第五轮额外探针（4/4 PASS）**：
   运行 `cd /Users/moxiao/IdeaProjects/project && node docs/verification/harness/h02-codex-minimax-round5-extra-probes.mjs`：
   ```json
   [
     { "name": "latest typed baseline", "expect": "accept", "actual": "accept", "pass": true },
     { "name": "local ref invalid value", "expect": "reject", "actual": "reject", "pass": true, "error": "值类型不匹配: governance.health.get.examples[overall assistant health].input.n->$ref(#/$defs/N) 期望 integer，实际 string" },
     { "name": "unresolved ref", "expect": "reject", "actual": "reject", "pass": true, "error": "未解析的 Schema 引用: #/$defs/missing (在路径 \"$defs\" 无法解析)" },
     { "name": "schema additional properties", "expect": "reject", "actual": "reject", "pass": true, "error": "值类型不匹配: governance.health.get.examples[overall assistant health].input.extra 期望 integer，实际 string" }
   ]
   ```
2. **第五轮基准探针（4/4 PASS）**：
   运行 `cd /Users/moxiao/IdeaProjects/project && node docs/verification/harness/h02-codex-minimax-round5-probes.mjs`：4 项探针全绿。

### 3.2 编译器单元与负例全量测试套件（43/43 PASS）
```bash
$ cd /Users/moxiao/IdeaProjects/project-harness-h02-minimax
$ node --test scripts/compile-agent-capabilities.test.mjs
ℹ tests 43, pass 43, fail 0
```

### 3.3 描述符导出与结构验证测试（6/6 PASS）
- `node --test scripts/harness/capability-source-exporter.test.mjs`: `pass 1, fail 0`
- `node --test scripts/harness/capability-source-verifier.test.mjs`: `pass 5, fail 0`（包含完整结构校验、缺失文件拦截、枚举类型非法拦截、子模式 additionalProperties 违规拦截、本地 $ref 违规拦截）
- `cd backend && ./mvnw -o test -Dtest=HarnessCapabilityDescriptorExportTest`: `BUILD SUCCESS`

### 3.4 H01 存量回归测试（91/91 PASS）
- `node --test scripts/harness/runtime-contract.test.mjs`: `pass 91, fail 0`（H01 冻结运行时契约零退化）

---

## 4. 交付文件清单与提交溯源

- **实现提交 Hash**：`4cc217692e4436abc3c7433ce941efc703fd5368`
- **证据提交 Hash**：`<本提交>`
- 分支：`codex/harness-h02-minimax`
- 共同基线：`16b37d34c882a17e7bc45c69c84411f28f52bff8`

交付所有权文件清单（12 项）：
1. `contracts/agent-capabilities/manifest.schema.json`
2. `contracts/agent-capabilities/README.md`
3. `contracts/agent-capabilities/generated/descriptors.json`
4. `contracts/agent-capabilities/generated/tool-bindings.json`
5. `contracts/agent-capabilities/generated/manifest.json`
6. `scripts/compile-agent-capabilities.mjs`
7. `scripts/compile-agent-capabilities.test.mjs`
8. `scripts/harness/capability-source-exporter.test.mjs`
9. `scripts/harness/capability-source-verifier.mjs`
10. `scripts/harness/capability-source-verifier.test.mjs`
11. `backend/src/test/java/com/moxiao/studypilot/agent/tool/HarnessCapabilityDescriptorExportTest.java`
12. `docs/verification/harness/h02-minimax.md`

工作树保持干净，`backend/mvnw.cmd` 保持基线未修改状态不暂存，未向远端 push，停止等待 Codex 独立验收。
