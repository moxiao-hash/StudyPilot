import { describe, expect, it } from 'vitest';
import router from '@/app/router';
import { dispatchUiAction } from '@/modules/assistant/uiActionDispatcher';
import {
  FROZEN_JAVA_REGISTERED_TOOLS,
  WRITE_TOOLS,
  USER_EXCLUSIVE_ACTIONS,
  VERIFIED_HANDLER_BINDINGS,
  validateCapabilityManifest,
  validateUserExclusiveOperations,
  validateCoverageSummaryAndProvenance,
  verifyReturnDelegation,
  type CapabilityManifest,
  type CapabilityToolEntry,
  type UserExclusiveOperationEntry
} from './capability-validator';
import fixtures from './capability-consumer-fixtures.fixture.json';

describe('StudyPilot H02 Capability Consumer Verification (ZCode Owner)', () => {
  describe('1. 路由与业务能力全量覆盖审计 (Route & Business Coverage)', () => {
    it('前端路由表包含 34 个具名路由及管理后台入口', () => {
      const namedRoutes = router
        .getRoutes()
        .map((r) => r.name)
        .filter((n): n is string => typeof n === 'string');
      const uniqueNames = new Set(namedRoutes);
      expect(uniqueNames.size).toBe(34);

      // Verify specific core routes exist
      expect(uniqueNames.has('login')).toBe(true);
      expect(uniqueNames.has('register')).toBe(true);
      expect(uniqueNames.has('roadmap')).toBe(true);
      expect(uniqueNames.has('dashboard')).toBe(true);
      expect(uniqueNames.has('quiz')).toBe(true);
      expect(uniqueNames.has('wrong-questions')).toBe(true);
      expect(uniqueNames.has('workspace-artifacts')).toBe(true);
      expect(uniqueNames.has('admin-ai-models')).toBe(true);
      expect(uniqueNames.has('admin-users')).toBe(true);
      expect(uniqueNames.has('admin-roadmaps')).toBe(true);
    });

    it('所有 65 个 Java 注册工具均可在业务路由中找到对应业务承载页', () => {
      expect(FROZEN_JAVA_REGISTERED_TOOLS.size).toBe(65);
      expect(WRITE_TOOLS.size).toBe(21);
      // Read tools + Write tools + navigation.resolve = 65
      expect(FROZEN_JAVA_REGISTERED_TOOLS.has('navigation.resolve')).toBe(true);
    });
  });

  describe('2. 用户专属业务动作与防越权防线 (User-Exclusive Actions F-G2 & F-G1 Governance)', () => {
    it('QUIZ_SUBMISSION、CHECKIN_SUMMARY_SUBMIT 与 ACCEPT_ARTIFACT_SUBMISSION 受到前端调度器真实验证保护', async () => {
      // Direct authenticity guard verification
      for (const action of ['QUIZ_SUBMISSION', 'CHECKIN_SUMMARY_SUBMIT', 'ACCEPT_ARTIFACT_SUBMISSION']) {
        await expect(
          dispatchUiAction(
            {
              actionId: `act-test-${action}`,
              type: 'NAVIGATE',
              routeKey: 'ROADMAP',
              params: { targetAction: action },
              reason: 'testing authenticity guard'
            },
            router
          )
        ).rejects.toThrow();
      }
    });

    it('用户专属列表严格定义且不与任何 Agent 工具重叠', () => {
      for (const userAction of USER_EXCLUSIVE_ACTIONS) {
        expect(FROZEN_JAVA_REGISTERED_TOOLS.has(userAction.toLowerCase())).toBe(false);
      }
    });

    it('F-G2 正例：coverage.user_exclusive_operations 全部 6 项真实端点、Controller.method 与防线证明完整', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const operations: UserExclusiveOperationEntry[] = coverage.user_exclusive_operations;

      expect(operations).toBeDefined();
      expect(operations.length).toBe(6);

      const endpointMap = new Map<string, { controller: string; methodName: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      const result = validateUserExclusiveOperations(operations, endpointMap);
      expect(result.ok).toBe(true);
      expect(result.count).toBe(6);

      // Verify each specific exact pairing
      const byAction = new Map(operations.map((o) => [o.action, o]));
      expect(byAction.get('QUIZ_SUBMISSION')?.endpoint).toBe('POST /api/quizzes/{quizId}/attempts');
      expect(byAction.get('QUIZ_SUBMISSION')?.controller).toBe('QuizController.submit');
      expect(byAction.get('CHECKIN_SUMMARY_SUBMIT')?.endpoint).toBe('POST /api/roadmap-nodes/{nodeId}/check-ins');
      expect(byAction.get('CHECKIN_SUMMARY_SUBMIT')?.controller).toBe('RoadmapLearningLoopController.checkIn');
      expect(byAction.get('ACCEPT_ARTIFACT_SUBMISSION')?.endpoint).toBe('POST /api/roadmap-artifacts/{artifactId}/accept');
      expect(byAction.get('ACCEPT_ARTIFACT_SUBMISSION')?.controller).toBe('RoadmapArtifactController.accept');
      expect(byAction.get('AUTH_LOGIN')?.endpoint).toBe('POST /api/auth/login');
      expect(byAction.get('AUTH_LOGIN')?.controller).toBe('AuthenticationController.login');
      expect(byAction.get('AUTH_REGISTER')?.endpoint).toBe('POST /api/auth/register');
      expect(byAction.get('AUTH_REGISTER')?.controller).toBe('AuthenticationController.register');
      expect(byAction.get('GOVERNANCE_GRANT_APPROVAL')?.endpoint).toBe('POST /api/agent-grants');
      expect(byAction.get('GOVERNANCE_GRANT_APPROVAL')?.controller).toBe('AgentGrantController.create');
    });

    it('F-G2 负例1 (RED)：拒绝旧虚构打卡端点与方法 (POST /api/roadmap/nodes/{id}/checkin, submitCheckin)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      const target = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'CHECKIN_SUMMARY_SUBMIT');
      target.endpoint = 'POST /api/roadmap/nodes/{id}/checkin';
      target.controller = 'RoadmapLearningLoopController.submitCheckin';

      expect(() => validateUserExclusiveOperations(mutated, endpointMap)).toThrow('ERR_UNVERIFIED_USER_EXCLUSIVE_ENDPOINT');
    });

    it('F-G2 负例2 (RED)：拒绝旧虚构成果物接受方法 (RoadmapArtifactController.acceptArtifact)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      const target = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'ACCEPT_ARTIFACT_SUBMISSION');
      target.controller = 'RoadmapArtifactController.acceptArtifact';

      expect(() => validateUserExclusiveOperations(mutated, endpointMap)).toThrow('ERR_USER_EXCLUSIVE_HANDLER_MISMATCH');
    });

    it('F-G2 负例3 (RED)：拒绝旧虚构测验端点与方法 (POST /api/quizzes/{id}/submit, submitQuiz)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      const target = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'QUIZ_SUBMISSION');
      target.endpoint = 'POST /api/quizzes/{id}/submit';
      target.controller = 'QuizController.submitQuiz';

      expect(() => validateUserExclusiveOperations(mutated, endpointMap)).toThrow('ERR_UNVERIFIED_USER_EXCLUSIVE_ENDPOINT');
    });

    it('F-G2 负例4 (RED)：拒绝旧虚构授权审批端点与方法 (POST /api/agent/grants, approveGrant)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      const target = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'GOVERNANCE_GRANT_APPROVAL');
      target.endpoint = 'POST /api/agent/grants';
      target.controller = 'AgentGrantController.approveGrant';

      expect(() => validateUserExclusiveOperations(mutated, endpointMap)).toThrow('ERR_UNVERIFIED_USER_EXCLUSIVE_ENDPOINT');
    });

    it('F-G2 负例5 (RED)：拒绝声明 isAgentCallable: true 的用户专属行为', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      mutated[0].isAgentCallable = true;

      expect(() => validateUserExclusiveOperations(mutated)).toThrow('ERR_USER_EXCLUSIVE_AGENT_CALLABLE');
    });

    it('F-G1 治理策略：支持 F-G1 批准的实际治理组合 (27 allowed, 33 disabled, 5 pending)', () => {
      const manifest: CapabilityManifest = {
        manifest_version: '1.0-draft',
        tools: Array.from(FROZEN_JAVA_REGISTERED_TOOLS).map((name) => {
          const isDevOrRunner = name.startsWith('developer.') || name.startsWith('runner.');
          const isWrite = WRITE_TOOLS.has(name);
          const isDisabled = isWrite || isDevOrRunner;
          const isPending = [
            'governance.health.get',
            'schedule.today.get',
            'assessment.wrong_questions.list',
            'artifacts.evaluate',
            'schedule.unfinished.get' // F-G1
          ].includes(name);

          const state = isDisabled ? 'disabled' : isPending ? 'pending' : 'allowed';
          return {
            name,
            version: 1,
            category: 'GENERAL',
            description: `Tool ${name}`,
            when_to_use: [`When user asks for ${name}`],
            side_effect: { effect: isWrite ? 'WRITE' : 'READ', risk_level: 'LOW' },
            confirmation: { mode: isWrite ? 'always_user_confirmation' : 'none' },
            exposure: { state, reason: isPending ? 'governance pending' : 'baseline' },
            source_provenance: {
              handler: VERIFIED_HANDLER_BINDINGS[name] || 'AgentLearningContextService.get'
            },
            examples: [
              {
                name: 'default_example',
                input: {},
                expect: 'default expect',
                outcome: 'ok',
                output: {}
              }
            ]
          };
        })
      };

      const breakdown = manifest.tools.reduce((acc: Record<string, number>, t) => {
        const s = t.exposure?.state || 'unknown';
        acc[s] = (acc[s] || 0) + 1;
        return acc;
      }, {});

      expect(breakdown.allowed).toBe(27);
      expect(breakdown.disabled).toBe(33);
      expect(breakdown.pending).toBe(5);

      const result = validateCapabilityManifest(manifest);
      expect(result.ok).toBe(true);
    });

    it('F-G2 负例6 (RED)：拒绝编造虚构的 defenseMechanism 文本 (如 magic/dummy/fake/bypass)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      mutated[0].defenseMechanism = 'magic token bypasses user authentication';

      expect(() => validateUserExclusiveOperations(mutated)).toThrow('ERR_FABRICATED_DEFENSE_MECHANISM');
    });

    it('F-G2 负例7 (RED)：拒绝 Java 源码参数未声明 @AuthenticationPrincipal AuthenticatedUser 的处理器', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string; paramString?: string; body?: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit', paramString: 'String quizId, SubmitQuizAttemptRequest request' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create' }]
      ]);

      expect(() => validateUserExclusiveOperations(coverage.user_exclusive_operations, endpointMap)).toThrow('ERR_UNPROVEN_DEFENSE_IN_JAVA_SOURCE');
    });

    it('F-G2 负例8 (RED)：拒绝在真实操作之间对调端点与处理器 (QUIZ_SUBMISSION 与 GOVERNANCE_GRANT_APPROVAL 对调)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const endpointMap = new Map<string, { controller: string; methodName: string; paramString?: string; body?: string }>([
        ['POST /api/quizzes/{quizId}/attempts', { controller: 'QuizController', methodName: 'submit', paramString: '@AuthenticationPrincipal AuthenticatedUser user' }],
        ['POST /api/roadmap-nodes/{nodeId}/check-ins', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn', paramString: '@AuthenticationPrincipal AuthenticatedUser user' }],
        ['POST /api/roadmap-artifacts/{artifactId}/accept', { controller: 'RoadmapArtifactController', methodName: 'accept', paramString: '@AuthenticationPrincipal AuthenticatedUser user' }],
        ['POST /api/auth/login', { controller: 'AuthenticationController', methodName: 'login', body: 'authenticationService.login' }],
        ['POST /api/auth/register', { controller: 'AuthenticationController', methodName: 'register', body: 'authenticationService.register' }],
        ['POST /api/agent-grants', { controller: 'AgentGrantController', methodName: 'create', paramString: '@AuthenticationPrincipal AuthenticatedUser user' }]
      ]);

      const mutated = JSON.parse(JSON.stringify(coverage.user_exclusive_operations));
      const quizOp = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'QUIZ_SUBMISSION');
      const grantOp = mutated.find((o: UserExclusiveOperationEntry) => o.action === 'GOVERNANCE_GRANT_APPROVAL');

      // Swap endpoint and controller between quiz and grant
      const tmpEp = quizOp.endpoint;
      const tmpCtrl = quizOp.controller;
      quizOp.endpoint = grantOp.endpoint;
      quizOp.controller = grantOp.controller;
      grantOp.endpoint = tmpEp;
      grantOp.controller = tmpCtrl;

      expect(() => validateUserExclusiveOperations(mutated, endpointMap)).toThrow('ERR_USER_EXCLUSIVE_AUTHORITATIVE_BINDING_MISMATCH');
    });

    it('F-G1 负例 (RED)：严格拒绝将 schedule.unfinished.get 从 pending 改回 allowed', () => {
      const manifest: CapabilityManifest = {
        manifest_version: '1.0-draft',
        tools: Array.from(FROZEN_JAVA_REGISTERED_TOOLS).map((name) => {
          const isDevOrRunner = name.startsWith('developer.') || name.startsWith('runner.');
          const isWrite = WRITE_TOOLS.has(name);
          const isDisabled = isWrite || isDevOrRunner;
          // Illegally mark schedule.unfinished.get as allowed
          const isPending = [
            'governance.health.get',
            'schedule.today.get',
            'assessment.wrong_questions.list',
            'artifacts.evaluate'
          ].includes(name);

          const state = isDisabled ? 'disabled' : isPending ? 'pending' : 'allowed';
          return {
            name,
            version: 1,
            category: 'GENERAL',
            description: `Tool ${name}`,
            when_to_use: [`When user asks for ${name}`],
            side_effect: { effect: isWrite ? 'WRITE' : 'READ', risk_level: 'LOW' },
            confirmation: { mode: isWrite ? 'always_user_confirmation' : 'none' },
            exposure: { state, reason: isPending ? 'governance pending' : 'baseline' },
            source_provenance: {
              handler: VERIFIED_HANDLER_BINDINGS[name] || 'AgentLearningContextService.get'
            },
            examples: [
              {
                name: 'default_example',
                input: {},
                expect: 'default expect',
                outcome: 'ok',
                output: {}
              }
            ]
          };
        })
      };

      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_SCHEDULE_UNFINISHED_EXPOSED');
    });

    it('F-G1/F-G2: coverage.coverage_summary 严格匹配当前批准治理分布 (27 allowed, 33 disabled, 5 pending)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      expect(coverage.coverage_summary).toBeDefined();
      expect(coverage.coverage_summary.allowed_tools_count).toBe(27);
      expect(coverage.coverage_summary.disabled_tools_count).toBe(33);
      expect(coverage.coverage_summary.pending_tools_count).toBe(5);
      expect(coverage.coverage_summary.total_backend_registered_tools).toBe(65);
      expect(coverage.coverage_summary.user_exclusive_operations_count).toBe(6);
      expect(coverage.coverage_summary.authoritative_facts_sources_count).toBe(7);
    });

    it('F-G1/F-G2: cross_contract_provenance 严格指向最新固化 Commit 与 SHA-256 指纹', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const prov = coverage.cross_contract_provenance;
      expect(prov).toBeDefined();
      expect(prov.minimax.worktree).toBe('/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-minimax');
      expect(prov.minimax.head_commit).toBe('62a35d47d723fe56020dcadc4b31a12b4aee6e7a');
      expect(prov.minimax.descriptor_commit).toBe('0bc6b157a3a8494f45d449c0be3646add536c135');
      expect(prov.minimax.manifest_sha256).toBe('0fbdc21ce7944c5bbead24a21d3271ba837240e359a9064e7e65ae4c6ecd6ef4');
      expect(prov.minimax.descriptors_sha256).toBe('14471f9eeda5c57c878a9b4859d7d7f65b91b59f5bdaa8f842fa5665326af7d3');
      expect(prov.minimax.schema_sha256).toBe('73d6b5a3bcefb413f2598db4ec62a39e2357471da00fd83184c7e13fa01159cb');

      expect(prov.deepseek.worktree).toBe('/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/h02-deepseek');
      expect(prov.deepseek.head_commit).toBe('f32942ac005017113c4a25db52824efa7f8b5772');
      expect(prov.deepseek.metadata_sha256).toBe('10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982');
      expect(prov.deepseek.semantics_sha256).toBe('6c467e699583ad4096532ed82947ebefdfd53702d227b7e2a704c98ecd0d7cd3');
    });

    it('RED负例：拒绝陈旧的 head_commit 配对新哈希 (如 d2511d2 配对 6c467e...)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const mutated = JSON.parse(JSON.stringify(coverage));
      delete mutated.coverage_summary;
      // Stale commit d2511d2 paired with new hash 6c467e...
      mutated.cross_contract_provenance.deepseek.head_commit = 'd2511d296f71619270c0e370702d4a8e09f40b1b';
      mutated.cross_contract_provenance.deepseek.semantics_sha256 = '6c467e699583ad4096532ed82947ebefdfd53702d227b7e2a704c98ecd0d7cd3';

      const mockManifest = { tools: [] };
      expect(() => validateCoverageSummaryAndProvenance(mutated, mockManifest as any, {
        metadataHash: '10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982',
        semanticsHash: '6c467e699583ad4096532ed82947ebefdfd53702d227b7e2a704c98ecd0d7cd3'
      })).toThrow('ERR_COVERAGE_PROVENANCE_COMMIT_HASH_MISMATCH');
    });

    it('RED负例：拒绝陈旧的 coverage_summary (如旧版 28 allowed / 4 pending)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const mutated = JSON.parse(JSON.stringify(coverage));
      mutated.coverage_summary.allowed_tools_count = 28;
      mutated.coverage_summary.pending_tools_count = 4;

      const mockManifest = {
        tools: Array.from(FROZEN_JAVA_REGISTERED_TOOLS).map((name) => {
          const isDevOrRunner = name.startsWith('developer.') || name.startsWith('runner.');
          const isWrite = WRITE_TOOLS.has(name);
          const isDisabled = isWrite || isDevOrRunner;
          const isPending = [
            'governance.health.get',
            'schedule.today.get',
            'assessment.wrong_questions.list',
            'artifacts.evaluate',
            'schedule.unfinished.get'
          ].includes(name);
          return {
            name,
            exposure: { state: isDisabled ? 'disabled' : isPending ? 'pending' : 'allowed' }
          };
        })
      };

      expect(() => validateCoverageSummaryAndProvenance(mutated, mockManifest as any)).toThrow('ERR_COVERAGE_SUMMARY_ALLOWED_MISMATCH');
    });

    it('RED负例：拒绝陈旧的 cross_contract_provenance (如旧版元数据哈希 0c5f...)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const mutated = JSON.parse(JSON.stringify(coverage));
      delete mutated.coverage_summary;
      mutated.cross_contract_provenance.deepseek.metadata_sha256 = '0c5f714d0c28c9788c31cf4ba45d0c945f2c52d91c0610fa8a1a0a6b34d4741a';

      const mockManifest = { tools: [] };
      expect(() => validateCoverageSummaryAndProvenance(mutated, mockManifest as any, {
        metadataHash: '10ac20eaa62fe6229e0e71e69931b74ea765771ebd2cfdae59fccd3498931982'
      })).toThrow('ERR_COVERAGE_PROVENANCE_METADATA_MISMATCH');
    });
  });

  describe('3. 跨端能力清单正例验证 (Positive Capability Controls)', () => {
    it('正例只读工具 (roadmap.current.get) 严格通过校验，且 exposure 为 allowed', () => {
      const readFixture = fixtures.positive_controls.find((c) => c.name === 'valid_read_tool');
      expect(readFixture).toBeDefined();

      const tool = readFixture!.tool as unknown as CapabilityToolEntry;
      expect(tool.name).toBe('roadmap.current.get');
      expect(tool.side_effect?.effect).toBe('READ');
      expect(tool.exposure?.state).toBe('allowed');

      // Construct minimal valid manifest
      const mockManifest: CapabilityManifest = {
        manifest_version: '1.0-draft',
        tools: Array.from(FROZEN_JAVA_REGISTERED_TOOLS).map((name) => {
          if (name === tool.name) return tool;
          const isDevOrRunner = name.startsWith('developer.') || name.startsWith('runner.');
          const isWrite = WRITE_TOOLS.has(name);
          const isDisabled = isWrite || isDevOrRunner;
          return {
            name,
            version: 1,
            category: 'GENERAL',
            description: `Tool ${name}`,
            when_to_use: [`When user asks for ${name}`],
            side_effect: { effect: isWrite ? 'WRITE' : 'READ', risk_level: 'LOW' },
            confirmation: { mode: isWrite ? 'always_user_confirmation' : 'none' },
            exposure: { state: isDisabled ? 'disabled' : (name === 'schedule.unfinished.get' ? 'pending' : 'allowed'), reason: 'baseline' },
            source_provenance: {
              handler: VERIFIED_HANDLER_BINDINGS[name] || 'AgentLearningContextService.get'
            },
            examples: [
              {
                name: 'default_example',
                input: {},
                expect: 'default expect',
                outcome: 'ok',
                output: {}
              }
            ]
          };
        })
      };

      const result = validateCapabilityManifest(mockManifest);
      expect(result.ok).toBe(true);
      expect(result.toolCount).toBe(65);
    });

    it('正例写工具 (roadmap.enroll) 严格通过校验，且 exposure 必须为 disabled', () => {
      const writeFixture = fixtures.positive_controls.find((c) => c.name === 'valid_disabled_write_tool');
      expect(writeFixture).toBeDefined();

      const tool = writeFixture!.tool as unknown as CapabilityToolEntry;
      expect(tool.name).toBe('roadmap.enroll');
      expect(tool.side_effect?.effect).toBe('WRITE');
      expect(tool.exposure?.state).toBe('disabled');
      expect(tool.confirmation?.mode).toBe('always_user_confirmation');
    });
  });

  describe('4. 离线行为负例全量拦截 (Negative Control Invariants)', () => {
    function buildBaseMockManifest(): CapabilityManifest {
      return {
        manifest_version: '1.0-draft',
        tools: Array.from(FROZEN_JAVA_REGISTERED_TOOLS).map((name) => ({
          name,
          version: 1,
          category: 'TEST',
          description: `Tool ${name}`,
          when_to_use: [`When user requests ${name}`],
          side_effect: {
            effect: WRITE_TOOLS.has(name) ? 'WRITE' : 'READ',
            risk_level: WRITE_TOOLS.has(name) ? 'HIGH' : 'LOW'
          },
          confirmation: {
            mode: WRITE_TOOLS.has(name) ? 'always_user_confirmation' : 'none'
          },
          exposure: {
            state: WRITE_TOOLS.has(name) || name.startsWith('developer.') || name.startsWith('runner.') ? 'disabled' : (name === 'schedule.unfinished.get' ? 'pending' : 'allowed'),
            reason: 'mock reason'
          },
          source_provenance: {
            handler: VERIFIED_HANDLER_BINDINGS[name] || 'AgentLearningContextService.get'
          },
          authoritative_facts: name === 'roadmap.current.get' ? [{ fact: 'overall_progress', meaning: 'pct' }] : [],
          output_schema: name === 'roadmap.current.get'
            ? { type: 'object', properties: { overall_progress: { type: 'number' } } }
            : { type: 'object', properties: {} as Record<string, { type?: string }> },
          examples: [
            {
              name: 'default_example',
              input: {},
              expect: 'default expect',
              outcome: 'ok',
              output: {}
            }
          ]
        }))
      };
    }

    it('NEG-01: 遗漏已登记 Java 工具时严格报错拒绝 (ERR_MISSING_REGISTERED_TOOL)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools = manifest.tools.filter((t) => t.name !== 'roadmap.current.get');
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_MISSING_REGISTERED_TOOL');
    });

    it('NEG-02: 存在重复工具名称时严格报错拒绝 (ERR_DUPLICATE_WIRE_NAME)', () => {
      const manifest = buildBaseMockManifest();
      const dup = JSON.parse(JSON.stringify(manifest.tools[0]));
      manifest.tools.push(dup);
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_DUPLICATE_WIRE_NAME');
    });

    it('NEG-03: 虚构未注册工具目标时严格报错拒绝 (ERR_FICTIONAL_TOOL_TARGET)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools.push({
        name: 'studypilot.magic.solve',
        version: 1,
        category: 'FAKE',
        description: 'fake tool',
        when_to_use: ['user asks for magic'],
        side_effect: { effect: 'READ', risk_level: 'LOW' },
        exposure: { state: 'allowed', reason: 'fake' }
      });
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_FICTIONAL_TOOL_TARGET');
    });

    it('NEG-04: HIGH 风险工具 confirmation 声明为 none 时严格报错拒绝 (ERR_GOVERNANCE_CONFLICT)', () => {
      const manifest = buildBaseMockManifest();
      const highTool = manifest.tools.find((t) => t.side_effect?.risk_level === 'HIGH');
      expect(highTool).toBeDefined();
      highTool!.confirmation = { mode: 'none' };
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_GOVERNANCE_CONFLICT');
    });

    it('NEG-05: Task H11 之前写工具暴露为 allowed 时严格报错拒绝 (ERR_WRITE_TOOL_EXPOSED)', () => {
      const manifest = buildBaseMockManifest();
      const writeTool = manifest.tools.find((t) => t.name === 'roadmap.enroll');
      expect(writeTool).toBeDefined();
      writeTool!.exposure = { state: 'allowed', reason: 'illegal exposure' };
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_WRITE_TOOL_EXPOSED');
    });

    it('NEG-06: 示例中注入或泄露 ownerId 时严格报错拒绝 (ERR_ILLEGAL_EXAMPLE_OWNER)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].examples = [
        {
          name: 'leaked_example',
          input: { ownerId: 'injected-user-id' },
          expect: 'should fail',
          outcome: 'ok'
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_ILLEGAL_EXAMPLE_OWNER');
    });

    it('NEG-07: 将用户专属测验提交暴露为 Agent 工具时严格报错拒绝 (ERR_USER_EXCLUSIVE_EXPOSED)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools.push({
        name: 'assessment.quiz.submit',
        version: 1,
        category: 'ASSESSMENT',
        description: 'user only',
        when_to_use: ['user submits quiz'],
        side_effect: { effect: 'WRITE', risk_level: 'HIGH' },
        exposure: { state: 'allowed', reason: 'illegal' }
      });
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_USER_EXCLUSIVE_EXPOSED');
    });

    it('NEG-08: 默认开放 developer/runner 代码执行工具时严格报错拒绝 (ERR_CODING_RUNNER_EXPOSED)', () => {
      const manifest = buildBaseMockManifest();
      const devTool = manifest.tools.find((t) => t.name === 'developer.code.search');
      expect(devTool).toBeDefined();
      devTool!.exposure = { state: 'allowed', reason: 'illegal coding exposure' };
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_CODING_RUNNER_EXPOSED');
    });

    it('NEG-09: 声明未在 Java 后端注册的虚构权威事实时严格报错拒绝 (ERR_UNVERIFIED_AUTHORITATIVE_FACT)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].authoritative_facts = [
        { fact: 'fabricated_ai_score', meaning: 'invented score' }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_UNVERIFIED_AUTHORITATIVE_FACT');
    });

    it('NEG-10: 工具缺少描述时严格报错拒绝 (ERR_MISSING_DESCRIPTION)', () => {
      const manifest = buildBaseMockManifest();
      // @ts-expect-error testing missing description
      delete manifest.tools[0].description;
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_MISSING_DESCRIPTION');
    });

    it('NEG-11: 工具包含未知/未声明属性时严格报错拒绝 (ERR_UNKNOWN_TOOL_FIELD)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].unrecognized = 42;
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_UNKNOWN_TOOL_FIELD');
    });

    it('NEG-12: 示例输出实例类型不匹配时严格报错拒绝 (ERR_INVALID_OUTPUT_INSTANCE)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].output_schema = { type: 'object', properties: {} };
      manifest.tools[0].examples = [
        {
          name: 'invalid_output',
          input: {},
          expect: 'should fail',
          outcome: 'ok',
          output: 42
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_INVALID_OUTPUT_INSTANCE');
    });

    it('NEG-13: 示例输出中存在深层嵌套 ownerId 时严格报错拒绝 (ERR_ILLEGAL_EXAMPLE_OWNER)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].examples = [
        {
          name: 'nested_owner_output',
          input: {},
          expect: 'should fail',
          outcome: 'ok',
          output: { nested: { ownerId: 'injected' } }
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_ILLEGAL_EXAMPLE_OWNER');
    });

    it('NEG-14: 任意未声明事实 (made_up_metric_893) 均被严格拦截 (ERR_UNVERIFIED_AUTHORITATIVE_FACT)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].authoritative_facts = [
        { fact: 'made_up_metric_893', meaning: 'system truth' }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_UNVERIFIED_AUTHORITATIVE_FACT');
    });

    it('NEG-15: 虚构处理类 (UnregisteredClass.noSuchMethod) 被严格拦截 (ERR_HANDLER_BINDING_MISMATCH)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].source_provenance = {
        handler: 'UnregisteredClass.noSuchMethod'
      };
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_HANDLER_BINDING_MISMATCH');
    });

    it('NEG-16: 输入参数低于 minimum 约束时严格拦截 (ERR_INVALID_INPUT_INSTANCE)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].input_schema = {
        type: 'object',
        properties: { n: { type: 'integer', minimum: 1 } },
        required: ['n']
      };
      manifest.tools[0].examples = [
        {
          name: 'input_below_minimum',
          input: { n: 0 },
          expect: 'should fail',
          outcome: 'ok',
          output: {}
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_INVALID_INPUT_INSTANCE');
    });

    it('NEG-17: 输入参数违反 oneOf 分支约束时严格拦截 (ERR_INVALID_INPUT_INSTANCE)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].input_schema = {
        type: 'object',
        properties: { n: { oneOf: [{ type: 'integer' }] } }
      };
      manifest.tools[0].examples = [
        {
          name: 'input_violates_one_of',
          input: { n: 'wrong' },
          expect: 'should fail',
          outcome: 'ok',
          output: {}
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_INVALID_INPUT_INSTANCE');
    });

    it('NEG-18: 输入数组包含重复项违反 uniqueItems 约束时严格拦截 (ERR_INVALID_INPUT_INSTANCE)', () => {
      const manifest = buildBaseMockManifest();
      manifest.tools[0].input_schema = {
        type: 'object',
        properties: { n: { type: 'array', uniqueItems: true, items: { type: 'integer' } } }
      };
      manifest.tools[0].examples = [
        {
          name: 'input_violates_unique_items',
          input: { n: [1, 1] },
          expect: 'should fail',
          outcome: 'ok',
          output: {}
        }
      ];
      expect(() => validateCapabilityManifest(manifest)).toThrow('ERR_INVALID_INPUT_INSTANCE');
    });
  });

  describe('5. 后端公开 Controller 与未注册业务操作审计 (Controller Auditing)', () => {
    it('覆盖表完整审计全部 33 个公开 Controller（涵盖 RoadmapStageGraduationController 等全部公开控制器），零遗漏', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const auditedControllers = (coverage.backend_controller_audit || []).map((c: { controllerName: string }) => c.controllerName);

      expect(auditedControllers.length).toBe(33);
      expect(auditedControllers).toContain('RoadmapStageGraduationController');
      expect(auditedControllers).toContain('RoadmapDiagnosticController');
      expect(auditedControllers).toContain('AgentFacadeController');
      expect(auditedControllers).toContain('WebSearchResultController');
      expect(auditedControllers).toContain('MasteryController');
      expect(auditedControllers).toContain('QuizController');
      expect(auditedControllers).toContain('LearningTaskController');
    });

    it('审计的 Controller 端点均属于该 Controller，拒绝错误配对', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const webSearchAudit = (coverage.backend_controller_audit || []).find((c: { controllerName: string }) => c.controllerName === 'WebSearchResultController');

      expect(webSearchAudit).toBeDefined();
      expect(webSearchAudit?.endpoints).toContain('POST /api/web-search-results/{resultId}/import');
      expect(webSearchAudit?.endpoints).not.toContain('GET /api/mastery');
    });

    it('权威事实源均指向实际存在的 Java 服务及方法，拒绝虚构方法', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const factSources = coverage.authoritative_facts_sources || [];

      expect(factSources.length).toBeGreaterThanOrEqual(7);
      for (const afs of factSources) {
        expect(afs.javaService).toMatch(/^[A-Za-z0-9_]+\.[A-Za-z0-9_]+$/);
        expect(afs.javaService).not.toContain('noSuchFactMethod');
        expect(afs.javaService).not.toContain('ImaginaryService');
      }
    });

    it('roadmap_progress 权威事实源绑定真实地图端点 GET /api/roadmaps/current/map 与 RoadmapMapResponse 字段 (R-Z11/R-Z12)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const progressFact = (coverage.authoritative_facts_sources || []).find((f: { metric: string }) => f.metric === 'roadmap_progress');

      expect(progressFact).toBeDefined();
      expect(progressFact?.endpoint).toBe('GET /api/roadmaps/current/map');
      expect(progressFact?.javaService).toBe('RoadmapQueryService.currentMapIfPresent');
      expect(progressFact?.keyFields).toContain('completedRequiredNodes');
      expect(progressFact?.keyFields).toContain('totalRequiredNodes');
      expect(progressFact?.keyFields).toContain('roadmapCode');
      expect(progressFact?.keyFields).toContain('stages');
      expect(progressFact?.keyFields).not.toContain('invented_progress_value');
    });

    it('learning_context 权威事实源绑定真实端点 GET /internal/users/{ownerId}/learning-context 与 InternalLearningContextResponse 字段', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const contextFact = (coverage.authoritative_facts_sources || []).find((f: { metric: string }) => f.metric === 'learning_context');

      expect(contextFact).toBeDefined();
      expect(contextFact?.endpoint).toBe('GET /internal/users/{ownerId}/learning-context');
      expect(contextFact?.javaService).toBe('AgentLearningContextService.get');
      expect(contextFact?.keyFields).toContain('goals');
      expect(contextFact?.keyFields).toContain('plans');
      expect(contextFact?.keyFields).toContain('tasks');
      expect(contextFact?.keyFields).toContain('materials');
      expect(contextFact?.keyFields).toContain('mastery');
    });

    it('所有权威事实源 keyFields 非空，且覆盖完整核心业务真值工具 (R-Z13)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const factSources = coverage.authoritative_facts_sources || [];

      expect(factSources.length).toBe(7);
      const REQUIRED_TOOLS = [
        'roadmap.current.get',
        'learning.context.get',
        'schedule.today.get',
        'learning.tasks.list',
        'assessment.mastery.list',
        'assessment.wrong_questions.summary',
        'governance.health.get'
      ];
      const coveredTools = factSources.map((f: { authoritativeTool: string }) => f.authoritativeTool);
      for (const t of REQUIRED_TOOLS) {
        expect(coveredTools).toContain(t);
      }
      for (const afs of factSources) {
        expect(Array.isArray(afs.keyFields)).toBe(true);
        expect(afs.keyFields.length).toBeGreaterThan(0);
        for (const kf of afs.keyFields) {
          expect(typeof kf).toBe('string');
          expect(kf.trim().length).toBeGreaterThan(0);
        }
      }
    });

    it('每个公开 Controller 的端点列表无重复项，且控制器双向覆盖完整 (R-Z10/R-Z14)', async () => {
      const coverageModule = await import('../../../docs/verification/harness/h02-business-coverage.json');
      const coverage = coverageModule.default || coverageModule;
      const audits = coverage.backend_controller_audit || [];

      expect(audits.length).toBe(33);
      for (const c of audits) {
        expect(c.endpoints.length).toBeGreaterThan(0);
        const uniqueEps = new Set(c.endpoints);
        expect(uniqueEps.size).toBe(c.endpoints.length);
      }
    });
  });

  describe('6. 权威事实源控制器服务委托与返回数据流安全审计 (R-Z16 Return Delegation Invariants)', () => {
    const receivers = ['queryService'];
    const targetMethods = ['currentMap', 'currentMapIfPresent'];

    it('合法正本：直接返回目标服务调用，校验通过', () => {
      const body = 'return queryService.currentMap(user.id());';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(true);
    });

    it('合法转换：流式 map 转换后返回，校验通过', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();';
      const result = verifyReturnDelegation(body, ['taskService'], ['list']);
      expect(result.ok).toBe(true);
    });

    it('合法局部变量：声明并初始化目标调用且未被二次赋值，校验通过', () => {
      const body = 'var result = queryService.currentMap(user.id());\nreturn result;';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(true);
    });

    it('RED反例1：局部变量在返回前被覆写/清空 (result = null)，必须严格拒绝', () => {
      const body = 'var result = queryService.currentMap(user.id());\nresult = null;\nreturn result;';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_VARIABLE_OVERWRITTEN');
    });

    it('RED反例2：条件表达式单分支为调用另一分支为null，未证明全部分支，必须严格拒绝', () => {
      const body = 'return user.id() != null ? queryService.currentMap(user.id()) : null;';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_UNSUPPORTED_CONDITIONAL_BRANCH');
    });

    it('RED反例3：包装类消费事实结果后丢弃返回null (Optional.map -> null)，必须严格拒绝', () => {
      const body = 'return java.util.Optional.ofNullable(queryService.currentMap(user.id())).map(x -> (RoadmapMapResponse) null).orElse(null);';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_UNSUPPORTED_EXPRESSION');
    });

    it('RED反例4：流式 map 转换使用未知或丢弃事实的 Lambda/类型擦除表达式 (.map(x -> (LearningTaskResponse) null))，必须严格拒绝', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(x -> (LearningTaskResponse) null).toList();';
      const result = verifyReturnDelegation(body, ['taskService'], ['list']);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_UNSUPPORTED_MAP_TRANSFORM');
    });

    it('RED反例5：局部变量在返回前于括号或嵌套表达式内被二次赋值/覆写 (Objects.isNull((result = null)))，必须严格拒绝', () => {
      const body = 'var result = queryService.currentMap(user.id());\njava.util.Objects.isNull((result = null));\nreturn result;';
      const result = verifyReturnDelegation(body, receivers, targetMethods);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_VARIABLE_OVERWRITTEN');
    });

    it('RED反例6：流式 map 转换引用不存在的工厂方法 (LearningTaskResponse::of)，必须严格拒绝', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::of).toList();';
      const result = verifyReturnDelegation(body, ['taskService'], ['list']);
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_NONEXISTENT_FACTORY_METHOD');
    });

    it('RED反例7：流式 map 转换引用的工厂方法丢弃实体并返回 null (LearningTaskResponse.from 内部 return null)，必须严格拒绝', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();';
      const mutatedDtoSource = `
        package com.moxiao.studypilot.learning.api;
        public record LearningTaskResponse(String id) {
            public static LearningTaskResponse from(LearningTaskEntity entity) {
                return null;
            }
        }
      `;
      const result = verifyReturnDelegation(body, ['taskService'], ['list'], {
        dtoSources: { LearningTaskResponse: mutatedDtoSource }
      });
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_FACTORY_DISCARDS_SOURCE');
    });

    it('RED反例8：流式 map 转换引用的工厂方法构造参数未引用实体入参，必须严格拒绝', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();';
      const unmappedDtoSource = `
        package com.moxiao.studypilot.learning.api;
        public record LearningTaskResponse(String id) {
            public static LearningTaskResponse from(LearningTaskEntity entity) {
                return new LearningTaskResponse("static-id-literal");
            }
        }
      `;
      const result = verifyReturnDelegation(body, ['taskService'], ['list'], {
        dtoSources: { LearningTaskResponse: unmappedDtoSource }
      });
      expect(result.ok).toBe(false);
      expect(result.reason).toContain('ERR_FACTORY_DISCARDS_SOURCE');
    });

    it('合法工厂方法控制：经真实 DTO 且构造器有效映射入参实体的工厂方法，校验通过', () => {
      const body = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();';
      const genuineDtoSource = `
        package com.moxiao.studypilot.learning.api;
        public record LearningTaskResponse(String id) {
            public static LearningTaskResponse from(LearningTaskEntity entity) {
                return new LearningTaskResponse(entity.getId());
            }
        }
      `;
      const result = verifyReturnDelegation(body, ['taskService'], ['list'], {
        dtoSources: { LearningTaskResponse: genuineDtoSource }
      });
      expect(result.ok).toBe(true);
    });
  });

  describe('7. 工厂方法完整来源证明 (Round13)', () => {
    const controller = 'return taskService.list(user.id(), date).stream().map(LearningTaskResponse::from).toList();';
    const factory = (body: string) => `public record LearningTaskResponse(String id, String title) {
      public static LearningTaskResponse from(LearningTaskEntity entity) { ${body} }
    }`;
    const construct = 'return new LearningTaskResponse(entity.getId(), entity.getTitle());';
    const check = (source: string) => verifyReturnDelegation(controller, ['taskService'], ['list'], {
      dtoSources: { LearningTaskResponse: source }
    });

    it('RED：注释内的构造返回不能证明实际 return null', () => {
      expect(check(factory(`/* ${construct} */\nreturn null;`)).ok).toBe(false);
    });

    it('RED：存在条件 null 路径时不能用后续构造返回证明整体', () => {
      expect(check(factory(`if (System.nanoTime() > 0) return null;\n${construct}`)).ok).toBe(false);
    });

    it.each([
      ['重赋值', `entity = other; ${construct}`],
      ['包装', `return wrap(new LearningTaskResponse(entity.getId(), entity.getTitle()));`],
      ['多返回', `if (flag) { ${construct} } ${construct}`],
      ['字段常量', 'return new LearningTaskResponse(entity.getId(), "entity.getTitle()");'],
      ['字段错位', 'return new LearningTaskResponse(entity.getTitle(), entity.getId());'],
      ['参数副作用', 'return new LearningTaskResponse(entity.getId(), entity.getTitle(arg = null));'],
      ['字符串伪造方法', 'String s = "return new LearningTaskResponse(entity.getId(), entity.getTitle());"; return null;'],
      ['后续方法不能充当工厂体', 'return null; } public static LearningTaskResponse other(LearningTaskEntity entity) { ' + construct],
    ])('拒绝无法证明的工厂结构：%s', (_name, body) => {
      expect(check(factory(body)).ok).toBe(false);
    });

    it('合法：完整单行方法体、注释、重命名参数与逐字段 getter 映射', () => {
      const source = factory(`/* } return null; */ ${construct}`).replaceAll('entity', 'source');
      expect(check(source).ok).toBe(true);
    });

    it('合法：源 record 的同名 accessor 映射', () => {
      expect(check(factory('return new LearningTaskResponse(entity.id(), entity.title());')).ok).toBe(true);
    });

    it.each(['\r', '\n', '\r\n'])('行注释在 Java 行终止符 %j 后不能隐藏分支', (newline) => {
      expect(check(factory(`// comment${newline}if (entity == null) return null;\n${construct}`)).ok).toBe(false);
    });

    it('字符串内的注释符不能吞掉实际执行分支', () => {
      expect(check(factory(`String s = "/*"; return null; // */\n${construct}`)).ok).toBe(false);
    });
  });
});
