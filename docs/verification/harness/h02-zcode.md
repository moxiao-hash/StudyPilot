# H02 验证证据：最终业务治理覆盖与跨端消费防线 (ZCode) — Final Governance Review (F-G1 & F-G2)

- **执行 Agent**：ZCode
- **执行时间**：2026-10-21 (Asia/Shanghai)
- **工作树路径**：`/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-zcode`
- **关联分支**：`codex/harness-h02-zcode`
- **起点 HEAD**：`751eafa00803b8c7518430af63f0f160bafa9cfe`
- **整改范围**：最终业务治理覆盖 F-G1（日程工具治理消费升级与移除 legacy 28/33/4 允许分支）与 F-G2（六项真实用户专属操作端点/方法/源码防线核验、动作到权威操作强绑定、`coverage_summary` 与 `cross_contract_provenance` 指纹对齐及 `git show` 提交哈希内容检验）。
- **上游依赖状态**：
  - MiniMax Stage 1 Commit: `0bc6b157a3a8494f45d449c0be3646add536c135`（导出规范 descriptors.json，SHA-256: `14471f9e...`）
  - MiniMax Stage 2 Commit: `62a35d47d723fe56020dcadc4b31a12b4aee6e7a`（确定性编译 manifest.json，SHA-256: `0fbdc21c...`）
  - DeepSeek Fixed Commit: `f32942ac005017113c4a25db52824efa7f8b5772`（元数据 metadata.yaml，SHA-256: `10ac20ea...`；语义 semantics，SHA-256: `6c467e69...`）
- **R-Z16 状态**：原 R-Z16 工厂方法来源证明独立通过，完全保留既有 `capability-consumer-factory-source.mjs` 与相关控制，未重写。
- **所有权边界**：仅修改 ZCode Owner 范围文件：`docs/verification/harness/h02-business-coverage.json`、`docs/verification/harness/h02-zcode.md`、`scripts/harness/capability-consumer*`、`web/tests/harness-capabilities/**`。未修改生产代码、公共契约/Schema/metadata、其他端文件、Obsidian 知识库或全局偏好。
- **交付状态**：**READY_FOR_CODEX**

---

## 1. 最终治理审阅问题定位与根因分析

### 1.1 F-G2: 用户专属操作子表真实端点、处理器及防线来源错配与防伪造闭环
- **历史缺陷**：
  1. `CHECKIN_SUMMARY_SUBMIT` 历史登记为 `POST /api/roadmap/nodes/{id}/checkin` 与 `RoadmapLearningLoopController.submitCheckin`，真实源码为 `POST /api/roadmap-nodes/{nodeId}/check-ins` 与 `RoadmapLearningLoopController.checkIn`；
  2. `ACCEPT_ARTIFACT_SUBMISSION` 历史登记为 `acceptArtifact`，真实方法为 `RoadmapArtifactController.accept`，端点为 `POST /api/roadmap-artifacts/{artifactId}/accept`；
  3. `QUIZ_SUBMISSION` 历史登记为 `POST /api/quizzes/{id}/submit` 与 `QuizController.submitQuiz`，真实为 `POST /api/quizzes/{quizId}/attempts` 与 `QuizController.submit`；
  4. `GOVERNANCE_GRANT_APPROVAL` 历史登记为 `POST /api/agent/grants` 与 `AgentGrantController.approveGrant`，真实为 `POST /api/agent-grants` 与 `AgentGrantController.create`；
  5. 校验器先前仅判断 `defenseMechanism` 字段是否存在非空字符串，导致编造的虚假防线文本（如 `magic token bypasses user authentication`）仍被接受，且未比对 Java 源码中实际的安全注解与入参事实；
  6. 先前仅校验端点与处理器的存在性，未将各动作强绑定至其权威操作，导致将 `QUIZ_SUBMISSION` 与 `GOVERNANCE_GRANT_APPROVAL` 对调端点与处理器后仍能逃脱校验。
- **整改实现**：
  1. **覆盖清单完全纠正**：在 `h02-business-coverage.json` 中更正全部 6 条 `user_exclusive_operations` 的真实端点、Controller 类名、HandlerMethod 及防线描述，同步修正路由子表（`node-learning`、`quiz`、`audit`、`workspace-artifacts`）中的 `unregisteredCapabilities`；
  2. **动作至权威操作强绑定**：引入 `AUTHORITATIVE_USER_EXCLUSIVE_BINDINGS` 显式限定每个动作的权威归属，任何对调或错配立即触发 `ERR_USER_EXCLUSIVE_AUTHORITATIVE_BINDING_MISMATCH` 严格拦截；
  3. **Java 源码真实防线核查**：
     - 对 `QUIZ_SUBMISSION`、`CHECKIN_SUMMARY_SUBMIT`、`ACCEPT_ARTIFACT_SUBMISSION`、`GOVERNANCE_GRANT_APPROVAL` 4 项操作，从 Controller 源码提取真实方法签名，强制验证入参声明了 `@AuthenticationPrincipal AuthenticatedUser user`。若源码缺失该注解，立即抛出 `ERR_UNPROVEN_DEFENSE_IN_JAVA_SOURCE` 失败关闭；
     - 对 `AUTH_LOGIN` 与 `AUTH_REGISTER`，核验其实际调用 `AuthenticationService` 与对应 `Request` DTO；
  4. **防线文本防伪校验**：匹配并严禁 `magic`、`dummy`、`fabricated`、`fake`、`todo`、`placeholder`、`none`、`unverified`、`bypass` 等伪造占位词（抛出 `ERR_FABRICATED_DEFENSE_MECHANISM`）；强制校验文本中明确引用代码事实（如 `assertAuthenticityGuards`、`uiActionDispatcher`、`@AuthenticationPrincipal`、`AuthenticationService`、`WAITING_CONFIRMATION` 等），否则抛出 `ERR_UNPROVEN_DEFENSE_PROVENANCE`；
  5. **全端点双向绑定与防工具外溢**：核验全部 6 项操作的端点与方法在公开 Controller 映射中准确存在，`isAgentCallable` 必须为 `false`，且任何别名均不可出现在已注册 Agent 工具中。

### 1.2 F-G1: 日程工具治理状态与移除 legacy 28/33/4 允许分支
- **历史缺陷**：
  1. `schedule.unfinished.get` 因底层 `RoadmapScheduleService.getOrCreate` 为 `@Transactional` 并在无排期行时会调用 `refresh/save` 产生条件写入，正式已被 DeepSeek 标记为 `pending`；
  2. 校验器先前硬编码了旧版 28/33/4，随后添加的兼容分支又允许将 `schedule.unfinished.get` 从 `pending` 改回 `allowed`，未能强制阻断非法改回 `allowed` 的变异。
- **整改实现**：
  1. **移除 legacy 28/33/4 允许分支**：严格要求 `schedule.unfinished.get` 在当前治理下必须为 `pending`。一旦检测到被改回 `allowed`，立即在 Manifest 校验与 CLI 中抛出 `ERR_SCHEDULE_UNFINISHED_EXPOSED` 严格失败关闭；
  2. **当前批准治理矩阵严格校验**：强制校验 Manifest 工具分布严格为 `27 allowed`、`33 disabled`、`5 pending`（总数 65）。21 个写工具与 12 个本地代码/Runner 工具必须全为 `disabled`，4 个契约缺陷工具及 1 个日程条件写入工具必须全为 `pending`；
  3. **上游编译状态严格 fail-closed**：当 Manifest 的 `sources.metadata_hash` 与当前 DeepSeek 元数据哈希不一致时，严格以 `ERR_STALE_SOURCE_HASH` 报错阻断（缺上游明确 BLOCKED），绝不伪造上游编译产物。

### 1.3 覆盖汇总与跨端溯源指纹校验 (Coverage Summary & Provenance Verification)
- **历史缺陷**：
  1. `h02-business-coverage.json` 中的 `coverage_summary` 仍记录旧版 `allowed_tools_count: 28` / `pending_tools_count: 4`；
  2. `cross_contract_provenance` 曾声明 DeepSeek `head_commit=d2511d2`，但该 commit 下 semantics fixture 的真实哈希为 `5d53b2...`，实际采用的 `6c467e...` 源自其后续 commit `f32942a`；且曾使用外部符号链接路径；
  3. CLI 先前未校验 `coverage_summary` 与 `cross_contract_provenance`，即使覆盖表汇总与溯源陈旧，CLI 正向校验仍能通过。
- **整改实现**：
  1. **静态覆盖表全面刷新**：更新 `h02-business-coverage.json` 的 `coverage_summary` 为 `27 allowed, 33 disabled, 5 pending`；刷新 `cross_contract_provenance` 为工程规范的本地工作树路径 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-*`；将 DeepSeek `head_commit` 修正为包含该哈希的真实 commit `f32942ac005017113c4a25db52824efa7f8b5772`；
  2. **校验器新增 git show 提交哈希强校验**：`capability-consumer-verify.mjs` 与 `capability-validator.ts` 强制校验 `coverage_summary` 与 Manifest 实际分布一致，通过 `git show <commit>:<path>` 递归核验声明的 commit 必须真实包含声明的产物内容 SHA-256 哈希，任何陈旧 commit 配对新哈希（如 `d2511d2` 配对 `6c467e...`）立即抛出 `ERR_COVERAGE_PROVENANCE_COMMIT_HASH_MISMATCH` 严格报错。

---

## 2. 全部六项用户专属操作真实证明矩阵

| 业务动作标识 | 真实 HTTP 端点 | 真实 Controller.method | Java 源码防线事实 | 前端与治理防线机制 | isAgentCallable |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `QUIZ_SUBMISSION` | `POST /api/quizzes/{quizId}/attempts` | `QuizController.submit` | `@AuthenticationPrincipal AuthenticatedUser user`, `@Valid @RequestBody SubmitQuizAttemptRequest request` | 前端 `uiActionDispatcher.ts` 的 `assertAuthenticityGuards` 显式拦截；无 Agent 工具注册（规则 2.5 禁绝 `quiz.submit`）。 | `false` |
| `CHECKIN_SUMMARY_SUBMIT` | `POST /api/roadmap-nodes/{nodeId}/check-ins` | `RoadmapLearningLoopController.checkIn` | `@AuthenticationPrincipal AuthenticatedUser user`, `@PathVariable String nodeId`, `@Valid @RequestBody CreateRoadmapNodeCheckInRequest request` | 前端 `assertAuthenticityGuards` 显式拦截；学习者本人真实验收与记录；无 Agent 工具。 | `false` |
| `ACCEPT_ARTIFACT_SUBMISSION` | `POST /api/roadmap-artifacts/{artifactId}/accept` | `RoadmapArtifactController.accept` | `@AuthenticationPrincipal AuthenticatedUser user`, `@PathVariable String artifactId` | 前端 `assertAuthenticityGuards` 显式拦截；实战成果验收属于用户主权，后端校验属主所有权；无 Agent 工具。 | `false` |
| `AUTH_LOGIN` | `POST /api/auth/login` | `AuthenticationController.login` | `@Valid @RequestBody LoginRequest request`, 调用 `authenticationService.login` | 用户专属身份认证行为，无 Agent 工具；路由未认证拦截至 `/login`，凭据由用户交互录入。 | `false` |
| `AUTH_REGISTER` | `POST /api/auth/register` | `AuthenticationController.register` | `@Valid @RequestBody RegisterRequest request`, 调用 `authenticationService.register` | 用户专属账户建立，无 Agent 工具；注册页面用户主动发起，后端校验密码哈希与邮箱唯一性。 | `false` |
| `GOVERNANCE_GRANT_APPROVAL` | `POST /api/agent-grants` | `AgentGrantController.create` | `@AuthenticationPrincipal AuthenticatedUser user`, `@Valid @RequestBody CreateAgentGrantRequest request` | 后端治理状态机要求 `WAITING_CONFIRMATION` / `WAITING_AUTHORIZATION` 仅由用户本人主动签发凭据；Agent 无法自我提权。 | `false` |

---

## 3. 跨端契约指纹核对

| 输入工件 | 交付端 | 源码仓库相对路径 | 最终固定 Commit | 权威 SHA-256 指纹 |
| :--- | :--- | :--- | :--- | :--- |
| **Manifest Schema** | MiniMax | `contracts/agent-capabilities/manifest.schema.json` | `62a35d47d723fe56020dcadc4b31a12b4aee6e7a` | `73d6b5a3bcefb413f2598db4ec62a39e2357471da00fd83184c7e13fa01159cb` |
| **Descriptors JSON** | MiniMax | `contracts/agent-capabilities/generated/descriptors.json` | `0bc6b157a3a8494f45d449c0be3646add536c135` | `14471f9eeda5c57c878a9b4859d7d7f65b91b59f5bdaa8f842fa5665326af7d3` |
| **Compiled Manifest** | MiniMax | `contracts/agent-capabilities/generated/manifest.json` | `62a35d47d723fe56020dcadc4b31a12b4aee6e7a` | `0fbdc21ce7944c5bbead24a21d3271ba837240e359a9064e7e65ae4c6ecd6ef4` |
| **Metadata YAML** | DeepSeek | `contracts/agent-capabilities/metadata.yaml` | `f32942ac005017113c4a25db52824efa7f8b5772` | `10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982` |
| **Semantics Fixture** | DeepSeek | `agent-service/tests/fixtures/capability-semantics.json` | `f32942ac005017113c4a25db52824efa7f8b5772` | `6c467e699583ad4096532ed82947ebefdfd53702d227b7e2a704c98ecd0d7cd3` |

---

## 4. RED → GREEN 测试与静态证据

### 4.1 前端 Vitest 专项与回归测试
- **专项测试** (`web/tests/harness-capabilities/capability-consumer.spec.ts` & `frontend-baseline.spec.ts`)：
  - 包含 F-G2 全部 6 项真实端点/方法/源码防线正例验证；
  - 包含 8 项 F-G2 负例（虚构打卡端点/方法、虚构成果物接受方法、虚构测验端点/方法、虚构授权端点/方法、`isAgentCallable: true`、编造 `defenseMechanism` 文本、Java 源码缺失 `@AuthenticationPrincipal`、真实操作之间对调端点与处理器）；
  - 包含 F-G1 治理正例（27/33/5 组合通过）与 F-G1 负例（将 `schedule.unfinished.get` 改回 `allowed` 严格抛错）；
  - 包含 `coverage_summary` 与 `cross_contract_provenance` 匹配正例，以及陈旧汇总 (28/4)、陈旧元数据哈希、陈旧 Commit 配对新哈希的 3 项 RED 拦截负例；
  - 保持既有全部 R-Z16 工厂方法证明测试；
  - 实测输出：**90 passed (90)**（75 capability + 15 baseline），零失败。
- **全量前端回归**：
  - `npm --prefix web test`：**37 test files, 418 passed (418)**，退出码 0。
- **TypeScript 严格检查**：
  - `npm --prefix web run typecheck`（`vue-tsc --noEmit`）：退出码 0，零错误。

### 4.2 直连已提交上游工件正向 CLI 实测
直接运行 `scripts/harness/capability-consumer-verify.mjs`，默认指向规范工作树 `/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/` 下的各端文件：
```text
=== StudyPilot H02 Capability Consumer Verification (ZCode Owner) ===

--- 1. [DEPENDENCY] Fail-Closed Cross-Contract Input Checks ---
[CROSS_CONTRACT] MiniMax Manifest exists at .../.worktrees/h02-minimax/contracts/agent-capabilities/generated/manifest.json (fail-closed, no skip)
[CROSS_CONTRACT] MiniMax Schema exists at .../.worktrees/h02-minimax/contracts/agent-capabilities/manifest.schema.json (fail-closed, no skip)
[CROSS_CONTRACT] DeepSeek Metadata exists at .../.worktrees/h02-deepseek/contracts/agent-capabilities/metadata.yaml (fail-closed, no skip)
[CROSS_CONTRACT] ZCode Business Coverage exists at .../.worktrees/h02-zcode/docs/verification/harness/h02-business-coverage.json (fail-closed, no skip)
[CROSS_CONTRACT] Capability Consumer Fixtures exists at .../.worktrees/h02-zcode/scripts/harness/capability-consumer-fixtures.json (fail-closed, no skip)

--- 2. [PROVENANCE] File Hash Fingerprints ---
  MiniMax Manifest SHA-256: 0fbdc21ce7944c5bbead24a21d3271ba837240e359a9064e7e65ae4c6ecd6ef4
  MiniMax Schema SHA-256:   73d6b5a3bcefb413f2598db4ec62a39e2357471da00fd83184c7e13fa01159cb
  DeepSeek Metadata SHA-256:10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982
  Coverage Audit SHA-256:   1cd873b194a062d3e45fdb32ec4044da882fb6efeeb815322d3e9acf6fe9e377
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
[STRUCTURAL] router.ts exists at .../.worktrees/h02-zcode/web/src/app/router.ts
[STRUCTURAL] Extracted 31 named routes from router.ts (found: 31)
[STRUCTURAL] All 31 routes in coverage correspond strictly to real router.ts definitions
[STRUCTURAL] Audit table in coverage contains all 65 unique registered tools without duplicates or omissions
[STRUCTURAL] backend java source dir exists at .../.worktrees/h02-zcode/backend/src/main/java
[STRUCTURAL] Extracted real controllers from backend sources (found: 52 controllers, 184 endpoints)
[STRUCTURAL] All controller audit entries correspond to real Controller source files, exact endpoint pairing, and bidirectional completeness
[CROSS_CONTRACT] Exact 65 Java handler bindings loaded for receiver/method pairing

--- 5. [MANIFEST_INTEGRITY] Validating Actual Input Manifest ---
[CROSS_CONTRACT] Manifest metadata source hash strictly matches current metadata file SHA-256
[CROSS_CONTRACT] Manifest source commit exists and contains descriptors source artifact
[CROSS_CONTRACT] Manifest descriptors_hash matches real content hash in commit and input files (14471f9eeda5c57c878a9b4859d7d7f65b91b59f5bdaa8f842fa5665326af7d3)
[CROSS_CONTRACT] Actual input Manifest strictly conforms to Draft 2020-12 manifest.schema.json
[CROSS_CONTRACT] Actual input Manifest strictly passes comprehensive schema, governance, and boundary validation
[STRUCTURAL] Exactly 33 write/runner/coding tools marked 'disabled' (found: 33)
[STRUCTURAL] Defective tool schedule.today.get marked 'pending'
[STRUCTURAL] Tool schedule.unfinished.get strictly marked 'pending' under approved F-G1 governance
[STRUCTURAL] Current approved F-G1 governance matrix strictly validated: exactly 27 allowed, 33 disabled, 5 pending (found: allowed=27, disabled=33, pending=5)
[STRUCTURAL] Coverage summary strictly matches manifest exposure breakdown (allowed: 27, disabled: 33, pending: 5)
[CROSS_CONTRACT] Coverage cross_contract_provenance hashes strictly match explicit manifest, schema, descriptors, and metadata
[CROSS_CONTRACT] Declared commits in cross_contract_provenance strictly contain declared artifact content hashes
[STRUCTURAL] All authoritative fact sources correspond to real Java services, verified tool bindings, exact controller method delegation, and DTO keyFields matching
[STRUCTURAL] All 6 user-exclusive operations strictly map to real backend Controller endpoints, exact handler methods, and non-callable defense provenance

--- 6. [BEHAVIORAL] Negative Control Invariant Assertions ---
[STRUCTURAL] At least 9 negative control test cases defined (found: 9)
  [BEHAVIORAL_REJECTED] NEG-01-MISSING-TOOL (missing registered tool coverage): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-02-DUPLICATE-WIRE-NAME (duplicate tool wire name in manifest): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-03-FICTIONAL-TARGET (fictional tool execution target): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-04-GOVERNANCE-CONFLICT (governance risk and confirmation conflict): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-05-WRITE-ENABLED-PRE-H11 (write tool exposed as allowed before H11): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-06-ILLEGAL-EXAMPLE-OWNER (example leaks or injects ownerId): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-07-USER-EXCLUSIVE-EXPOSED (user exclusive operation exposed as agent tool): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-08-CODING-RUNNER-ENABLED (developer or runner tool incorrectly allowed): Rejected as expected
  [BEHAVIORAL_REJECTED] NEG-09-AUTHORITATIVE-FACT-NO-SOURCE (authoritative metric without registered Java source): Rejected as expected
[BEHAVIORAL] All 9 negative controls strictly rejected by consumer validator (passed: 9/9)

===============================================================
   All H02 Capability Consumer Checks PASSED! (37/37 checks, 0 failures)
===============================================================
```

### 4.3 Owner 隔离变异控制实测 (`capability-consumer-final-governance.py`)
在 Owner 范围内编写独立测试脚本 `scripts/harness/capability-consumer-final-governance.py`，日志输出至隔离路径 `scripts/harness/capability-consumer-final-governance.results.json`：

| 探针编号 | 测试控制名称 | 预期行为 | 实测行为 | 退出状态 | 判定 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `current exact-source baseline with committed MiniMax and DeepSeek files` | `accept` | `accept` | `exit: 0` | **PASS** |
| 2 | `mismatched checkin endpoint (old fictional POST /api/roadmap/nodes/{id}/checkin)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 3 | `mismatched checkin handler (old fictional submitCheckin)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 4 | `mismatched artifact accept handler (old fictional acceptArtifact)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 5 | `mismatched quiz endpoint (old fictional POST /api/quizzes/{id}/submit)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 6 | `mismatched quiz handler (old fictional submitQuiz)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 7 | `mismatched grant endpoint (old fictional POST /api/agent/grants)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 8 | `mismatched grant handler (old fictional approveGrant)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 9 | `user-exclusive action marked isAgentCallable: true` | `reject` | `reject` | `exit: 1` | **PASS** |
| 10| `omitted user-exclusive operation` | `reject` | `reject` | `exit: 1` | **PASS** |
| 11| `user-exclusive action declares fabricated defense text` | `reject` | `reject` | `exit: 1` | **PASS** |
| 12| `handler missing @AuthenticationPrincipal in Java source` | `reject` | `reject` | `exit: 1` | **PASS** |
| 13| `swapped endpoint and controller between QUIZ_SUBMISSION and GOVERNANCE_GRANT_APPROVAL` | `reject` | `reject` | `exit: 1` | **PASS** |
| 14| `schedule.unfinished.get changed from pending to allowed (legacy 28/33/4 rejected)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 15| `stale coverage_summary allowed_tools_count (28 instead of 27)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 16| `stale coverage_summary pending_tools_count (4 instead of 5)` | `reject` | `reject` | `exit: 1` | **PASS** |
| 17| `stale cross_contract_provenance deepseek metadata_sha256` | `reject` | `reject` | `exit: 1` | **PASS** |
| 18| `stale cross_contract_provenance minimax manifest_sha256` | `reject` | `reject` | `exit: 1` | **PASS** |
| 19| `stale cross_contract_provenance minimax descriptors_sha256` | `reject` | `reject` | `exit: 1` | **PASS** |
| 20| `stale manifest sources.metadata_hash blocked with ERR_STALE_SOURCE_HASH` | `reject` | `reject` | `exit: 1` | **PASS** |
| 21| `stale head_commit with new hash rejected (d2511d2 with 6c467e...)` | `reject` | `reject` | `exit: 1` | **PASS** |

实测结果：**21/21 全量通过**。

---

## 5. 证明范围与局限性声明

1. **静态代码与元数据证明**：本验证器核验的是 Java 源码方法签名、注解、请求体结构、前端 Dispatcher 守卫以及 Capability Manifest 的离线静态治理与跨端消费契约；
2. **非真实运行时证明**：本轮未启动 Spring Boot 服务、未调用真实数据库、未发起真实 HTTP 请求，未执行真实付费大模型调用；
3. **已知快照工件说明**：工作区中 `backend/mvnw.cmd` 的换行符差异属于检出环境已知快照工件，执行 Agent 未修改、未暂存、未提交该文件。

---

## 6. 操作禁令遵守与停点声明

- 未执行 `git push`、`git merge`、`deploy`；
- 未修改生产 Java 代码、生产 Web 组件或生产前端路由；
- 未触碰公共 Schema、公共元数据或公共编译器；
- 未写入 Obsidian 知识库、项目索引或全局偏好文件，由 Codex 统一归档；
- 未清理或移动目录，未改模型配置与密钥，未重启服务或安装依赖；
- 定时任务保持暂停（PAUSED），不进入 Task H03 / M1；
- 交付状态：**READY_FOR_CODEX**，本地提交后停止，等待独立技术验收。
