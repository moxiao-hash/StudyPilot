# H02 验证证据：前端业务能力覆盖、跨端消费与真实性防线 (ZCode) — Round 11

- **执行 Agent**：ZCode
- **驱动模型标签**：`f535ffb7-ab30-473f-bf6a-477b0323d8a8/gemini-3.8-flash-high`（真实 Provider Model ID：未知）
- **测试等级**：`[OFFLINE_BASELINE]` / `[STRUCTURAL_AUDIT]` / `[BEHAVIORAL_NEGATIVE_TESTS]` / `[CROSS_CONTRACT_VALIDATION]`
- **执行时间**：2026-10-18 (Asia/Shanghai)
- **工作树路径**：`/Users/moxiao/IdeaProjects/project-harness-h02-zcode`
- **关联分支**：`codex/harness-h02-zcode`
- **共同基线 HEAD**：`d62c31808aeb82284f9a2aff870593afa20d7ea5`（Round 11 审查起点：`d62c31808aeb82284f9a2aff870593afa20d7ea5`）
- **审查结论整改**：`CHANGES_REQUESTED`（第十一轮定向整改闭环：针对 R-Z16 剩余的两项绕过漏洞——任意 stream map 返回 typed null 丢弃事实、括号内 `(result = null)` 嵌套赋值绕过覆盖检查——实现明确支持的实际 DTO 映射及全表达式嵌套赋值识别，未知转换和无法证明的语法严格 fail-closed 拦截）
- **所有权边界**：独占 `docs/verification/harness/h02-zcode.md`、`docs/verification/harness/h02-business-coverage.json`、`scripts/harness/capability-consumer*`、`web/tests/harness-capabilities/**`；未实现 UI、未修改生产路由或生产 Web 代码，未触碰公共 Schema/metadata/编译器，未合并 `main`，未写 Obsidian/索引/全局偏好（由 Codex 归档），未启动 Task H03 / M1。
- **交付状态**：**READY_FOR_CODEX ROUND11**（等待 Codex 第十一轮独立技术验收）

---

## 1. 开始前环境与基线核对

1. **实际 Workspace / cwd / Branch**：
   - 实际工作树目录：`/Users/moxiao/IdeaProjects/project-harness-h02-zcode`
   - Git 分支：`codex/harness-h02-zcode`
   - 起始基线提交：`d62c31808aeb82284f9a2aff870593afa20d7ea5`
   - 前序审查提交：`d62c31808aeb82284f9a2aff870593afa20d7ea5`
   - 工作树可访问性：完全可读可写，已通过独立命令测试。
   - 原 Task 33 工作树（`/Users/moxiao/IdeaProjects/project-zcode-task-33`）保持原样，零修改。
2. **基线来源溯源 (`h02-baseline-provenance.json`)**：
   - 本工作树快照继承了共同基线 `16b37d34c882a17e7bc45c69c84411f28f52bff8`，包含 H01 三端验收通过的所有产物（MiniMax `14f6529c`、ZCode `9d6061a1`、DeepSeek `70ab2760`）。
3. **快照工件说明**：
   - `backend/mvnw.cmd` 在 Git 中记录了来源工作文件的 CRLF 原始字节；在检出时被规范化为 LF，导致初始状态显示修改。此为已知快照工件，执行 Agent 未修改、未暂存、未提交该文件。
4. **操作禁令遵守**：
   - 未执行 `git push`、`git merge`、`deploy`；
   - 未更改应用模型配置与任何平台密钥；
   - 未重启现有服务或操作业务数据库；
   - 未调用真实付费模型进行跑分评测；
   - 未提前编写 H07 悬浮球生产代码或删除旧页面；
   - 未修改 H01 Runtime 契约冻结文件；
   - 定时任务保持暂停（PAUSED）；
   - 严守外部写入边界：未写入 Obsidian 知识库、项目索引或全局偏好文件，由 Codex 统一归档。

---

## 2. 第十一轮验收意见 (R-Z16 剩余两项绕过) 深度整改闭环

### 2.1 R-Z16: 流式 map 任意转换与 typed null 丢弃事实拦截 (`.map(x -> (LearningTaskResponse) null)`)
- **问题根因**：第十轮 `isValidTransformChain` 仅通过括号配对检查 `.stream().map(...).toList()` 外部语法外形，未对 `.map(...)` 内部映射参数进行来源与语义核验，导致形如 `.map(x -> (LearningTaskResponse) null)` 的 Lambda 表达式即使将所有事实丢弃并置空仍被判为有效委托。
- **整改实现**：
  1. 确立明确支持的实际 DTO 映射白名单：作为权威事实源的流式转换必须使用可静态证明来源的工厂方法引用（如 `^[A-Z][A-Za-z0-9_]*::(?:from|of)$`，例如 `LearningTaskResponse::from`）；
  2. 提取 `.map(...)` 内部实际表达式，严格拒绝任何 Lambda（`->`）、类型转换表达式（`(Type) null`）、字面量 null 或未受证明的任意函数调用；
  3. 若后端 Java 源码目录可用，同步核验方法引用所指向的 DTO 类在源码树中真实存在，杜绝虚构类或伪造方法；
  4. 未知转换与无法证明事实保留的映射一律触发 `ERR_UNSUPPORTED_MAP_TRANSFORM` 并严格失败关闭退出。

### 2.2 R-Z16: 括号与嵌套表达式内局部变量覆写拦截 (`Objects.isNull((result = null))`)
- **问题根因**：原赋值检查正则 `(?:^|\s)\b${varName}\s*=(?!=)` 要求变量名前必须为行首或空白字符，导致嵌套在括号内的赋值表达式（如 `(result = null)` 前缀为 `(`）逃过匹配，使已被置空的局部变量仍作为权威事实源返回。
- **整改实现**：
  1. 覆盖检查升级为通用左值赋值检测：使用否定逆序环视 `(?<![A-Za-z0-9_$.])\b${varName}\s*=(?!=)`，无论变量出现在行首、空格后、括号 `(`、逗号 `,`、运算符后还是深层嵌套函数参数中，均能准确捕获；
  2. 统计语句中对该变量的所有赋值操作。只有位于顶级变量声明语句（`^(?:final\s+)?(?:var|Type)\s+varName\s*=\s*...`）中且全局仅出现一次的赋值，才被允许作为合法初始化；
  3. 任何非顶级声明语句中的赋值、语句内的嵌套赋值、或多次赋值操作，一律触发 `ERR_VARIABLE_OVERWRITTEN` 并严格拒绝退出；
  4. 无法证明单一赋值合法来源的嵌套语法一律 fail-closed 拦截。

### 2.3 先 RED 后 GREEN 的回归测试闭环
- **RED 反例固化**：在 `web/tests/harness-capabilities/capability-consumer.spec.ts` 中持久化两项新用例：
  - `RED反例4`：流式 map 转换使用未知或丢弃事实的 Lambda/类型擦除表达式 (`.map(x -> (LearningTaskResponse) null)`)；
  - `RED反例5`：局部变量在返回前于括号或嵌套表达式内被二次赋值/覆写 (`Objects.isNull((result = null))`)。
- **验证历程**：
  - 修复前运行 Vitest：2 项新用例均预期失败（RED 确认，报错 `expected true to be false`）；
  - 修复后运行 Vitest：2 项新用例连同原有 37 项测试全部通过（GREEN，39/39 passed）；
  - 结合 `frontend-baseline.spec.ts`（15 项），前端 Harness 专项用例扩充至 54/54 全量通过。

### 2.4 保留合法控制流与正向机制
- 保留真实业务所需的直接调用返回：`return queryService.currentMap(user.id());` 等；
- 保留项目合法的流式 DTO 工厂方法转换：`return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();`；
- 保留单次初始化且未被篡改的局部变量返回：`var result = queryService.currentMap(user.id()); return result;`；
- 保留全部既有 19 项负例与正例控制（recheck 9/9、extra 5/5、additional 5/5 全部通过）。

---

## 3. 业务能力全量覆盖审计 (Business Coverage Inventory)

### 3.1 前端 31 路由与 33 个公开 Controller 覆盖映射表

前端 31 个具名路由与后端 33 个公开业务 Controller、130 个 HTTP 操作建立清晰双向映射，并在 `h02-business-coverage.json` 中完整入账：
- **认证域**：`AuthenticationController`（4 操作，登录/注册/登出/用户信息，严格用户专属 `AUTH_LOGIN` / `AUTH_REGISTER`）；
- **主门户**：`DashboardController`（1 操作）、`AssistantHealthController`（1 操作）、`UnifiedAssistantFacadeController`（8 操作）、`AgentFacadeController`（18 操作，规划/任务/问答网关门面）；
- **路线核心**：`RoadmapController`（6 操作）、`RoadmapStageGraduationController`（2 操作，阶段结业综合评估）、`RoadmapDiagnosticController`（2 操作，初始路线诊断）、`RoadmapLearningLoopController`（5 操作，打卡总结专属 `CHECKIN_SUMMARY_SUBMIT`）、`RoadmapScheduleController`（2 操作）、`RoadmapUpgradeController`（2 操作）；
- **学习管理**：`LearningGoalController`（3 操作）、`LearningPlanController`（5 操作）、`LearningTaskController`（3 操作）；
- **资料库**：`MaterialController`（6 操作，包含 `POST /api/materials/files`）、`WebSearchResultController`（1 操作）；
- **考核评估**：`QuizController`（2 操作，答题作答专属 `QUIZ_SUBMISSION`）、`QuizAttemptController`（2 操作）、`WrongQuestionController`（2 操作）、`WrongQuestionReviewController`（2 操作）、`MasteryController`（1 操作）；
- **实战工作区**：`ProjectWorkspaceController`（2 操作）、`RoadmapArtifactController`（8 操作，成果验收专属 `ACCEPT_ARTIFACT_SUBMISSION`）、`WorkspaceDeveloperController`（10 操作，本地自动化禁用）、`RunnerController`（5 操作，Runner 禁用）；
- **治理与设置**：`AuditLogController`（1 操作）、`AgentExecutionController`（2 操作）、`AgentGrantController`（2 操作，提权审批专属 `GOVERNANCE_GRANT_APPROVAL`）、`AssistantAutomationController`（7 操作）、`AiCredentialController`（5 操作，凭据录入专属 `AI_CREDENTIAL_CONFIG`）、`UserSettingsController`（2 操作）；
- **历史课程**：`CourseController`（6 操作，未注册 Agent 工具的历史兼容业务）。

### 3.2 65 个工具暴露状态分布与治理归因
- **Allowed (28 个)**：全部副作用均为 READ 或 NAVIGATE（`mutates_business_data: false`）；
- **Disabled (33 个)**：21 个写入工具严格冻结至 H11，12 个本地代码与 Runner 自动化工具（`developer.*` 与 `runner.*`）默认禁用；
- **Pending (4 个)**：如实记录 `governance.health.get`（输出字段未声明）、`schedule.today.get`（边界缺陷）、`assessment.wrong_questions.list`（类型不匹配）与 `artifacts.evaluate`（抛出异常未接入模型）4 项缺陷工具。

---

## 4. 显式跨端契约消费验证与哈希溯源

### 4.1 输入工件与当前真实 HEAD

| 输入工件 | 交付端 | 绝对路径 | 当前 HEAD Commit | SHA-256 指纹 |
| :--- | :--- | :--- | :--- | :--- |
| **Manifest Schema** | MiniMax | `/Users/moxiao/IdeaProjects/project-harness-h02-minimax/contracts/agent-capabilities/manifest.schema.json` | `6f131ec6ca1859031478ad659e5e1fb5d325d1eb` | `73d6b5a3bcefb413f2598db4ec62a39e2357471da00fd83184c7e13fa01159cb` |
| **Compiled Manifest**| MiniMax | `/Users/moxiao/IdeaProjects/project-harness-h02-minimax/contracts/agent-capabilities/generated/manifest.json` | `6f131ec6ca1859031478ad659e5e1fb5d325d1eb` | `f1fe25dfdd90f2b9cb8abd93b7d9eacc7a246c8aa1dd9fa9006df2db4c761d1c` |
| **Descriptors JSON** | MiniMax | `/Users/moxiao/IdeaProjects/project-harness-h02-minimax/contracts/agent-capabilities/generated/descriptors.json` | `6f131ec6ca1859031478ad659e5e1fb5d325d1eb` | `90fa195637ee37c9958d2ccc6d6ab27b6a1dacb22cd8f43c89d014f74502ce9f` |
| **Metadata YAML** | DeepSeek| `/Users/moxiao/IdeaProjects/project-harness-h02-deepseek/contracts/agent-capabilities/metadata.yaml` | `82ec83b0f94a09448b68b5b45c67db59ad7bc9d0` | `0c5f714d0c28c9788c31cf4ba45d0c945f2c52d91c0610fa8a1a0a6b34d4741a` |
| **Semantics Fixture**| DeepSeek| `/Users/moxiao/IdeaProjects/project-harness-h02-deepseek/agent-service/tests/fixtures/capability-semantics.json` | `82ec83b0f94a09448b68b5b45c67db59ad7bc9d0` | `06010a9bfb84f7f848e092816086b39eef3dba7d19add7e388cf7eed34d55a61` |

---

## 5. Codex 独立跨端探针全量实测矩阵 (全量通过)

### 5.1 第十轮 Additional 5 项探针实测结果 (5/5 PASS)
基于 `/Users/moxiao/IdeaProjects/project/docs/verification/harness/h02-codex-zcode-round10-additional.py` 逻辑在隔离临时树内实测：

| 探针名称 | 注入破坏操作 | 预期行为 | 实测行为 | 退出状态 | 判定 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `current exact-source baseline` | 当前最新三端正本输入 | `accept` | `accept` | `exit: 0` | **PASS** |
| `legal local return` | 合法局部变量赋值后直接返回 (`var result = queryService.currentMap(...); return result;`) | `accept` | `accept` | `exit: 0` | **PASS** |
| `local result overwritten before return` | 局部变量赋值后被二次覆盖 (`result = null; return result;`) | `reject` | `reject` | `exit: 1` | **PASS** |
| `conditional unrelated return branch` | 条件三元表达式单分支未证明 (`return user.id() != null ? call() : null;`) | `reject` | `reject` | `exit: 1` | **PASS** |
| `unsupported wrapper consumes fact then returns null` | 包装类消费事实结果后丢弃 (`Optional.map(x -> null).orElse(null)`) | `reject` | `reject` | `exit: 1` | **PASS** |

### 5.2 第九轮 Extra 5 项探针实测结果 (5/5 PASS)
基于 `/Users/moxiao/IdeaProjects/project/docs/verification/harness/h02-codex-zcode-round10-extra.py` 逻辑实测：

| 探针名称 | 注入破坏操作 | 预期行为 | 实测行为 | 退出状态 | 判定 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `current exact-source baseline` | 当前最新三端正本输入 | `accept` | `accept` | `exit: 0` | **PASS** |
| `class-level ignored metric` | 类级增加 `@JsonIgnoreProperties({"completedRequiredNodes"})` | `reject` | `reject` | `exit: 1` | **PASS** |
| `class-level snake case wire names` | 类级增加 `@JsonNaming(PropertyNamingStrategies.SnakeCaseStrategy.class)` | `reject` | `reject` | `exit: 1` | **PASS** |
| `commented delegation is not execution` | 将调用语句改为注释 `// queryService.currentMap(...)` 并 `return null;` | `reject` | `reject` | `exit: 1` | **PASS** |
| `unused call with discarded result is not fact source` | 执行 `queryService.currentMap(...)` 但丢弃其返回值并 `return null;` | `reject` | `reject` | `exit: 1` | **PASS** |

### 5.3 第八/九轮 Recheck 9 项探针实测结果 (9/9 PASS)
基于 `/Users/moxiao/IdeaProjects/project/docs/verification/harness/h02-codex-zcode-round10-recheck.py` 逻辑实测：
- `current exact-source baseline`: `accept` (PASS)
- `old wrong endpoint`: `reject` (PASS)
- `old invented field`: `reject` (PASS)
- `empty authoritative fields`: `reject` (PASS)
- `omitted roadmap fact`: `reject` (PASS)
- `wrong receiver for same method`: `reject` (PASS)
- `generic get bypasses expected delegation`: `reject` (PASS)
- `ignored serialized metric field`: `reject` (PASS)
- `renamed serialized metric field`: `reject` (PASS)

### 5.4 证据边界与非夸大声明
1. **静态解析局限性**：本轮对于 Controller 方法与 DTO 序列化字段的验证，属于基于源码语法子集与正则数据流的离线静态分析，未执行 Java 编译（javac）、JVM 类加载、实际 Jackson 序列化字节流验证或 Spring HTTP 运行时请求调用；
2. **规则范围说明**：本验证器在支持的有限语法子集（直接返回、流式映射转换、合法单次局部变量初始化）以及本轮 19 项定向探针范围内均按预期严格判定，遇到不支持的控制流（分支、循环、异常处理、外层包装器）严格失败关闭；不代表已支持任意通用 Java 程序的完整数据流分析。

---

## 6. 全量验证测试与实测日志

### 6.1 验证命令 1：独立消费侧校验脚本
执行命令：
```bash
node scripts/harness/capability-consumer-verify.mjs
```
实测输出：
```text
=== StudyPilot H02 Capability Consumer Verification (ZCode Owner) ===

--- 1. [DEPENDENCY] Fail-Closed Cross-Contract Input Checks ---
[CROSS_CONTRACT] MiniMax Manifest exists at /Users/moxiao/IdeaProjects/project-harness-h02-minimax/contracts/agent-capabilities/generated/manifest.json (fail-closed, no skip)
[CROSS_CONTRACT] MiniMax Schema exists at /Users/moxiao/IdeaProjects/project-harness-h02-minimax/contracts/agent-capabilities/manifest.schema.json (fail-closed, no skip)
[CROSS_CONTRACT] DeepSeek Metadata exists at /Users/moxiao/IdeaProjects/project-harness-h02-deepseek/contracts/agent-capabilities/metadata.yaml (fail-closed, no skip)
[CROSS_CONTRACT] ZCode Business Coverage exists at /Users/moxiao/IdeaProjects/project-harness-h02-zcode/docs/verification/harness/h02-business-coverage.json (fail-closed, no skip)
[CROSS_CONTRACT] Capability Consumer Fixtures exists at /Users/moxiao/IdeaProjects/project-harness-h02-zcode/scripts/harness/capability-consumer-fixtures.json (fail-closed, no skip)

--- 2. [PROVENANCE] File Hash Fingerprints ---
  MiniMax Manifest SHA-256: f1fe25dfdd90f2b9cb8abd93b7d9eacc7a246c8aa1dd9fa9006df2db4c761d1c
  MiniMax Schema SHA-256:   73d6b5a3bcefb413f2598db4ec62a39e2357471da00fd83184c7e13fa01159cb
  DeepSeek Metadata SHA-256:0c5f714d0c28c9788c31cf4ba45d0c945f2c52d91c0610fa8a1a0a6b34d4741a
  Coverage Audit SHA-256:   e149a11eb4ce9c89fd37817ba60703a1faafe8cf4a3bf825636217595f53f7cd
  Fixtures SHA-256:         c5c536696b384a73b672b5ce71b1b1ca8bd086e368b5260eee08d13a3a5af144
[STRUCTURAL] MiniMax Manifest SHA-256 is valid 64-char hex string
[STRUCTURAL] MiniMax Schema SHA-256 is valid 64-char hex string
[STRUCTURAL] DeepSeek Metadata SHA-256 is valid 64-char hex string

--- 3. [PARSING_AND_UPSTREAM_INTEGRITY] Parse Schema and Metadata ---
[CROSS_CONTRACT] Schema file parsed as valid JSON object
[CROSS_CONTRACT] Metadata parsed as valid YAML with tools array
[CROSS_CONTRACT] Metadata tools array contains all 65 unique registered tools without duplicates or omissions

--- 4. [COVERAGE_INTEGRITY] Validate Coverage Against Real Router & Controllers ---
[STRUCTURAL] Business coverage encompasses all 31 named routes (found: 31)
[STRUCTURAL] Business coverage audits all 65 registered backend tools (found: 65)
[STRUCTURAL] router.ts exists at /Users/moxiao/IdeaProjects/project-harness-h02-zcode/web/src/app/router.ts
[STRUCTURAL] Extracted 31 named routes from router.ts (found: 31)
[STRUCTURAL] All 31 routes in coverage correspond strictly to real router.ts definitions
[STRUCTURAL] Audit table in coverage contains all 65 unique registered tools without duplicates or omissions
[STRUCTURAL] backend java source dir exists at /Users/moxiao/IdeaProjects/project-harness-h02-zcode/backend/src/main/java
[STRUCTURAL] Extracted real controllers from backend sources (found: 52 controllers, 184 endpoints)
[STRUCTURAL] All controller audit entries correspond to real Controller source files, exact endpoint pairing, and bidirectional completeness
[CROSS_CONTRACT] Exact 65 Java handler bindings loaded for receiver/method pairing

--- 5. [MANIFEST_INTEGRITY] Validating Actual Input Manifest ---
[CROSS_CONTRACT] Manifest metadata source hash strictly matches current metadata file SHA-256
[CROSS_CONTRACT] Manifest source commit exists and contains descriptors source artifact
[CROSS_CONTRACT] Manifest descriptors_hash matches real content hash in commit and input files (90fa195637ee37c9958d2ccc6d6ab27b6a1dacb22cd8f43c89d014f74502ce9f)
[CROSS_CONTRACT] Actual input Manifest strictly conforms to Draft 2020-12 manifest.schema.json
[CROSS_CONTRACT] Actual input Manifest strictly passes comprehensive schema, governance, and boundary validation
[STRUCTURAL] Exactly 28 safe read/navigate tools marked 'allowed' (found: 28)
[STRUCTURAL] Exactly 33 write/runner/coding tools marked 'disabled' (found: 33)
[STRUCTURAL] Exactly 4 defective tools marked 'pending' (found: 4)
[STRUCTURAL] All authoritative fact sources correspond to real Java services, verified tool bindings, exact controller method delegation, and DTO keyFields matching

--- 6. [BEHAVIORAL] Negative Control Invariant Assertions ---
[STRUCTURAL] At least 9 negative control test cases defined (found: 9)
  [BEHAVIORAL_REJECTED] NEG-01-MISSING-TOOL (missing registered tool coverage): Rejected as expected with 'ERR_MISSING_REGISTERED_TOOL: Missing required registered tool: ro...'
  [BEHAVIORAL_REJECTED] NEG-02-DUPLICATE-WIRE-NAME (duplicate tool wire name in manifest): Rejected as expected with 'ERR_DUPLICATE_WIRE_NAME: Duplicate tool wire name detected: roadm...'
  [BEHAVIORAL_REJECTED] NEG-03-FICTIONAL-TARGET (fictional tool execution target): Rejected as expected with 'ERR_FICTIONAL_TOOL_TARGET: Fictional tool wire name not in Java r...'
  [BEHAVIORAL_REJECTED] NEG-04-GOVERNANCE-CONFLICT (governance risk and confirmation conflict): Rejected as expected with 'ERR_GOVERNANCE_CONFLICT: Governance conflict: HIGH risk tool cann...'
  [BEHAVIORAL_REJECTED] NEG-05-WRITE-ENABLED-PRE-H11 (write tool exposed as allowed before H11): Rejected as expected with 'ERR_WRITE_TOOL_EXPOSED: WRITE tool roadmap.enroll must be disable...'
  [BEHAVIORAL_REJECTED] NEG-06-ILLEGAL-EXAMPLE-OWNER (example leaks or injects ownerId): Rejected as expected with 'ERR_ILLEGAL_EXAMPLE_OWNER: Security violation: Example input cont...'
  [BEHAVIORAL_REJECTED] NEG-07-USER-EXCLUSIVE-EXPOSED (user exclusive operation exposed as agent tool): Rejected as expected with 'ERR_USER_EXCLUSIVE_EXPOSED: Boundary breach: User-exclusive opera...'
  [BEHAVIORAL_REJECTED] NEG-08-CODING-RUNNER-ENABLED (developer or runner tool incorrectly allowed): Rejected as expected with 'ERR_CODING_RUNNER_EXPOSED: Security violation: Coding/Developer t...'
  [BEHAVIORAL_REJECTED] NEG-09-AUTHORITATIVE-FACT-NO-SOURCE (authoritative metric without registered Java source): Rejected as expected with 'ERR_UNVERIFIED_AUTHORITATIVE_FACT: Authoritative fact 'fabricated...'
[BEHAVIORAL] All 9 negative controls strictly rejected by consumer validator (passed: 9/9)

===============================================================
   All H02 Capability Consumer Checks PASSED! (32/32 checks, 0 failures)
===============================================================
```

### 6.2 验证命令 2：前端 Vitest 专项测试（含 5 项 R-Z16 RED 失败拦截与 3 项正例测试）
执行命令：
```bash
npm --prefix web test -- tests/harness-capabilities/ tests/harness-baseline/ --run
```
实测输出：
```text
 ✓ tests/harness-capabilities/capability-consumer.spec.ts (39 tests) 12ms
 ✓ tests/harness-baseline/frontend-baseline.spec.ts (15 tests) 213ms

 Test Files  2 passed (2)
      Tests  54 passed (54)
   Duration  760ms
```

### 6.3 验证命令 3：前端全量回归测试与 TypeScript 检查
执行命令：
```bash
npm --prefix web test -- --run && npm --prefix web run typecheck
```
实测输出：
```text
 Test Files  37 passed (37)
      Tests  382 passed (382)
   Duration  4.33s

> studypilot-web@0.1.0 typecheck
> vue-tsc --noEmit
# 退出码 0，零错误零警告
```

### 6.4 验证命令 4：Owner 独立整改变异测试 (`capability-consumer-round11-transform.py`)
执行命令：
```bash
python3 scripts/harness/capability-consumer-round11-transform.py
```
实测输出与日志文件 `/tmp/h02-zcode-round11-transform.json`：
```text
[PASS] current exact-source baseline -> expected: accept, actual: accept (exit 0)
[PASS] map discards each fact and returns typed null -> expected: reject, actual: reject (exit 1)
[PASS] local source overwritten inside parenthesized assignment -> expected: reject, actual: reject (exit 1)

Written results to /tmp/h02-zcode-round11-transform.json
```
- **测试 1 (baseline)**：正常正本返回接受，退出码 0。
- **测试 2 (map typed null)**：拦截 `ERR_UNSUPPORTED_MAP_TRANSFORM: Stream map transform is not an approved DTO factory method reference: 'x -> (LearningTaskResponse) null'`，退出码 1。
- **测试 3 (parenthesized assignment)**：拦截 `ERR_VARIABLE_OVERWRITTEN: Local variable 'result' was reassigned or overwritten before return in statement: 'java.util.Objects.isNull((result = null))'`，退出码 1。
- **历史证据只读守则**：严格遵守禁令，未覆盖 Codex 历史 `/Users/moxiao/IdeaProjects/project/docs/verification/harness/h02-codex-zcode-round11-transform.json`，独立脚本日志输出于 `/tmp/h02-zcode-round11-transform.json`。
- **全量 22 项变异控制**：在保持第十一轮既有 `recheck` (9)、`extra` (5)、`additional` (5) 19 项控制全部通过的基础上，新增 `transform` (3) 变异全量通过（22/22 passed）。

---

## 7. 本地提交与所有权清单 (Round 11)

### 7.1 本地提交文件清单（严格限定所有权范围）
- `scripts/harness/capability-consumer-verify.mjs`：升级 R-Z16 校验逻辑，增加流式 map 必须为合法 DTO 工厂方法引用（如 `LearningTaskResponse::from`）的来源强校验，以及全表达式嵌套赋值（`(?<![A-Za-z0-9_$.])\b${varName}\s*=(?!=)`）拦截；
- `scripts/harness/capability-consumer-round11-transform.py`：Owner 范围内的第十一轮变异验证独立脚本，输出至隔离路径 `/tmp/h02-zcode-round11-transform.json`，不覆盖 Codex 原 JSON；
- `web/tests/harness-capabilities/capability-validator.ts`：前端校验引擎同步升级 `isValidTransformChain` 与 `verifyReturnDelegation` 规则；
- `web/tests/harness-capabilities/capability-consumer.spec.ts`：新增 RED反例4（map typed null）与 RED反例5（括号内嵌套赋值覆盖）2 项持久化回归测试（套件扩充至 39 项，专项总计 54 项）；
- `docs/verification/harness/h02-zcode.md`：本专属 H02 Round 11 技术验证证据报告。

### 7.2 限制与未覆盖项声明
1. **未实现 UI 与生产改动**：H02 不包含新悬浮球生产组件开发，未修改 `web/src/**` 生产业务组件，未修改前端路由；
2. **未修改公共 Schema 或元数据**：`contracts/agent-capabilities/**` 归 MiniMax 与 DeepSeek 分管，ZCode 仅做只读跨端消费验证；
3. **未越权开放写操作或代码执行**：21 个写工具与所有开发/Runner 工具严格标记为 `disabled`；
4. **未做真实模型调用**：全部测试均为纯离线测试，零付费模型消耗；
5. **快照工件隔离**：`backend/mvnw.cmd` CRLF 差异保持未暂存、未提交状态；
6. **定时任务保持暂停**：尊重用户与流程设置，定时任务保持暂停；
7. **严格禁止写外部知识库与索引**：未修改 Obsidian 知识库、项目索引或全局偏好，由 Codex 统一归档；
8. **不进入 H03 / M1**：已在验收停点停止，等待 Codex 独立第十一轮技术验收。
