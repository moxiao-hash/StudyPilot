# H02 验证证据：前端业务能力覆盖、跨端消费与真实性防线 (ZCode) — Round 10

- **执行 Agent**：ZCode
- **驱动模型标签**：`f535ffb7-ab30-473f-bf6a-477b0323d8a8/gemini-3.8-flash-high`（真实 Provider Model ID：未知）
- **测试等级**：`[OFFLINE_BASELINE]` / `[STRUCTURAL_AUDIT]` / `[BEHAVIORAL_NEGATIVE_TESTS]` / `[CROSS_CONTRACT_VALIDATION]`
- **执行时间**：2026-10-17 (Asia/Shanghai)
- **工作树路径**：`/Users/moxiao/IdeaProjects/project-harness-h02-zcode`
- **关联分支**：`codex/harness-h02-zcode`
- **共同基线 HEAD**：`16b37d34c882a17e7bc45c69c84411f28f52bff8`（Round 10 审查起点：`ea4250ed657de7911a42c58f107726eed16eeb6c`）
- **审查结论整改**：`CHANGES_REQUESTED`（第十轮定向整改闭环：R-Z16 返回值委托链有限语法与数据流覆盖强校验——针对局部变量被覆写、未证明条件分支、包装类消费事实后丢弃返回 null 的 3 项源码变异进行严格失败关闭拦截）
- **所有权边界**：独占 `docs/verification/harness/h02-zcode.md`、`docs/verification/harness/h02-business-coverage.json`、`scripts/harness/capability-consumer*`、`web/tests/harness-capabilities/**`；未实现 UI、未修改生产路由或生产 Web 代码，未触碰公共 Schema/metadata/编译器，未合并 `main`，未启动 Task H03 / M1。
- **交付状态**：**READY_FOR_CODEX ROUND10**（等待 Codex 第十轮独立技术验收）

---

## 1. 开始前环境与基线核对

1. **实际 Workspace / cwd / Branch**：
   - 实际工作树目录：`/Users/moxiao/IdeaProjects/project-harness-h02-zcode`
   - Git 分支：`codex/harness-h02-zcode`
   - 起始基线提交：`16b37d34c882a17e7bc45c69c84411f28f52bff8`
   - 前序审查提交：`ea4250ed657de7911a42c58f107726eed16eeb6c`
   - 本轮整改提交：`0510d4b3b80bb1a1e616623d8d6e5ecbeac59bf8` (或 amend 后对应 HEAD)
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
   - 定时任务保持暂停（PAUSED）。

---

## 2. 第十轮验收意见 (R-Z16 数据流覆盖与有限语法强校验) 深度整改闭环

### 2.1 R-Z16: 局部变量二次赋值/覆写拦截 (`result = null; return result;`)
- **问题根因**：第九轮实现仅通过正则检查是否存在局部变量赋值及 `return <var>` 引用，未追踪该变量在初始化后是否被后续语句覆盖重写，导致 `var result = queryService.currentMap(user.id()); result = null; return result;` 仍被误判为有效数据流来源。
- **整改实现**：
  1. 解析方法体内所有按分号拆分的执行语句；
  2. 提取变量声明并确认其右值表达式（RHS）为合法的目标服务调用；
  3. 统计并追踪该变量名在方法体内所有赋值（`varName = ...`）及复合赋值/递增递减操作（`+=`, `-=`, `++`, `--` 等）；
  4. 一旦发现初始声明赋值之后存在任何二次赋值或变异（`assignmentCount > 1`），立即判定数据流被篡改/覆写，抛出 `ERR_VARIABLE_OVERWRITTEN` 并严格退出；
  5. 若变量从未由合法服务调用初始化，则判定为未验证局部变量（`ERR_UNVERIFIED_LOCAL_VARIABLE`）退出。

### 2.2 R-Z16: 未证明条件分支拦截 (`cond ? call() : null`)
- **问题根因**：原先仅检查 return 表达式文本中是否包含服务调用文本，未对条件分支与控制流做语法边界约束，导致三元条件表达式一分支为服务调用另一分支为 null 时仍被放行。
- **整改实现**：
  1. 确立明确有限的语法支持规则：作为权威事实源的 Controller 处理方法必须为单一明确的数据流委托，不支持无法证明全部分支来源的非线性控制流；
  2. 检测方法体与返回表达式中的三元条件运算符 `?`，一旦出现未证明条件的条件表达式，判定为不支持的分支逻辑（`ERR_UNSUPPORTED_CONDITIONAL_BRANCH`）严格拦截；
  3. 检测方法体中的分支/循环/异常控制关键字（`if`, `switch`, `while`, `for`, `try`, `catch`），若存在则判定为不支持控制流（`ERR_UNSUPPORTED_CONTROL_FLOW`）严格拦截；
  4. 确保只有全部分支严格受控或单一路由的数据流方可作为权威事实源。

### 2.3 R-Z16: 外部包装类丢弃事实结果拦截 (`Optional.map(x -> null).orElse(null)`)
- **问题根因**：原实现仅使用 `includes` / `test` 匹配服务调用字符串，导致服务调用作为参数被嵌套在外层包装类调用（如 `java.util.Optional.ofNullable(...).map(...).orElse(...)`）中时被误判为直接委托。
- **整改实现**：
  1. 采用严格前缀与括号配对解析（`extractCallAndRest`）：直接返回表达式必须严格以 `[this.]<receiver>.<method>(` 开头，杜绝任何外层函数/包装器包裹；
  2. 对服务调用之后的调用链（`rest`）实施有限白名单校验：仅允许项目实际存在的合法 DTO 流式映射（`.stream().map(...).toList()`），拒绝任意第三方包装类或可能丢弃事实结果的链式调用（如 `.map(x -> null)`）；
  3. 凡未以目标服务调用开头、且非合法单个局部变量标识符的复杂表达式，统一判定为不支持表达式（`ERR_UNSUPPORTED_EXPRESSION`）严格拒绝。

### 2.4 保留合法控制流与正向机制
- 保留真实业务所需的直接调用返回：`return queryService.currentMap(user.id());` 等；
- 保留项目必要的流式 DTO 转换：`return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();`；
- 保留单次初始化且未被修改的局部变量返回：`var result = queryService.currentMap(user.id()); return result;`；
- 保留 R-Z17 类级 `@JsonIgnoreProperties` 与 `@JsonNaming(SnakeCaseStrategy)` 识别机制。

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

### 6.2 验证命令 2：前端 Vitest 专项测试（含 6 项 R-Z16 数据流测试）
执行命令：
```bash
npm --prefix web test -- tests/harness-capabilities/ tests/harness-baseline/ --run
```
实测输出：
```text
 ✓ tests/harness-capabilities/capability-consumer.spec.ts (37 tests) 12ms
 ✓ tests/harness-baseline/frontend-baseline.spec.ts (15 tests) 211ms

 Test Files  2 passed (2)
      Tests  52 passed (52)
   Duration  813ms
```

### 6.3 验证命令 3：前端全量回归测试与 TypeScript 检查
执行命令：
```bash
npm --prefix web test -- --run && npm --prefix web run typecheck
```
实测输出：
```text
 Test Files  37 passed (37)
      Tests  380 passed (380)
   Duration  3.25s

> studypilot-web@0.1.0 typecheck
> vue-tsc --noEmit
# 退出码 0，零错误零警告
```

---

## 7. 本地提交与所有权清单 (Round 10)

### 7.1 本地提交文件清单（严格限定所有权范围）
- `scripts/harness/capability-consumer-verify.mjs`：升级 R-Z16 返回值委托链有限语法与数据流覆盖强校验（拦截局部变量覆写、拦截未证明条件分支、拦截外层包装器丢弃调用结果，支持直接调用、流式 DTO 映射及单次赋值局部变量）；
- `web/tests/harness-capabilities/capability-validator.ts`：前端校验引擎同步升级 `verifyReturnDelegation` 逻辑，支持前缀解析、括号匹配、语句序列赋值分析与失败关闭；
- `web/tests/harness-capabilities/capability-consumer.spec.ts`：扩充套件至 37 项测试，新增 R-Z16 专属套件（固化 3 项 RED/GREEN 失败拦截用例与 3 项合法控制用例）；
- `docs/verification/harness/h02-zcode.md`：本专属 H02 Round 10 技术验证证据报告。

### 7.2 限制与未覆盖项声明
1. **未实现 UI 与生产改动**：H02 不包含新悬浮球生产组件开发，未修改 `web/src/**` 生产业务组件，未修改前端路由；
2. **未修改公共 Schema 或元数据**：`contracts/agent-capabilities/**` 归 MiniMax 与 DeepSeek 分管，ZCode 仅做只读跨端消费验证；
3. **未越权开放写操作或代码执行**：21 个写工具与所有开发/Runner 工具严格标记为 `disabled`；
4. **未做真实模型调用**：全部测试均为纯离线测试，零付费模型消耗；
5. **快照工件隔离**：`backend/mvnw.cmd` CRLF 差异保持未暂存状态；
6. **定时任务保持暂停**：尊重用户与流程设置，定时任务保持暂停；
7. **不进入 H03 / M1**：已在验收停点停止，等待 Codex 独立第十轮技术验收。
