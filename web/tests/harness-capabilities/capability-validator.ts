import { validateFactorySource } from '../../../scripts/harness/capability-consumer-factory-source.mjs';

/**
 * Capability Manifest Consumer Validation Engine (ZCode H02)
 *
 * Implements strict consumer-side checks for tool exposure, governance boundaries,
 * authoritative fact provenance, schema conformity, exact handler pairing, and user-exclusive action isolation.
 */

export const FROZEN_JAVA_REGISTERED_TOOLS = new Set([
  'learning.context.get', 'learning.goals.list', 'learning.plans.list', 'learning.plan.get',
  'roadmap.current.get', 'roadmap.stage.get', 'roadmap.module.get', 'roadmap.node.get',
  'schedule.today.get', 'schedule.unfinished.get', 'assessment.node_quiz_status.get',
  'assessment.quiz.get', 'assessment.attempt.get', 'assessment.wrong_questions.list',
  'assessment.mastery.list', 'materials.list', 'materials.get', 'notifications.list',
  'governance.executions.list', 'governance.audit.list', 'settings.learning.get',
  'settings.ai_status.get', 'automation.settings.get', 'automation.rules.list',
  'workspaces.list', 'artifacts.list', 'artifacts.get', 'artifacts.evaluate',
  'runner.execution.preview', 'developer.file_tree.get', 'developer.file.read',
  'developer.code.search', 'developer.git.status', 'developer.git.diff',
  'developer.git.log', 'developer.patch.preview', 'developer.tests.recommend',
  'developer.git.commit.preview', 'developer.git.push.preview',
  'developer.interface_fallback.preview', 'governance.health.get', 'learning.tasks.list',
  'assessment.wrong_questions.summary', 'navigation.resolve',
  'roadmap.enroll', 'roadmap.upgrade', 'learning.goal.create', 'learning.plan.create',
  'schedule.refresh', 'assessment.node_quiz.generate', 'assessment.wrong_question_review.create',
  'learning.task.update', 'materials.text.import', 'materials.web.import',
  'notifications.mark_read', 'settings.learning.update', 'workspaces.register',
  'artifacts.submit', 'runner.check.run', 'runner.dependencies.prepare',
  'developer.patch.apply', 'developer.git.commit', 'developer.git.push',
  'assessment.node_quiz.retry', 'developer.interface_fallback.execute'
]);

export const WRITE_TOOLS = new Set([
  'roadmap.enroll', 'roadmap.upgrade', 'learning.goal.create', 'learning.plan.create',
  'schedule.refresh', 'assessment.node_quiz.generate', 'assessment.wrong_question_review.create',
  'learning.task.update', 'materials.text.import', 'materials.web.import',
  'notifications.mark_read', 'settings.learning.update', 'workspaces.register',
  'artifacts.submit', 'runner.check.run', 'runner.dependencies.prepare',
  'developer.patch.apply', 'developer.git.commit', 'developer.git.push',
  'assessment.node_quiz.retry', 'developer.interface_fallback.execute'
]);

export const USER_EXCLUSIVE_ACTIONS = [
  'QUIZ_SUBMISSION',
  'CHECKIN_SUMMARY_SUBMIT',
  'ACCEPT_ARTIFACT_SUBMISSION',
  'AUTH_LOGIN',
  'AUTH_REGISTER',
  'GOVERNANCE_GRANT_APPROVAL'
];

export interface UserExclusiveOperationEntry {
  action: string;
  endpoint: string;
  controller: string;
  description?: string;
  defenseMechanism?: string;
  isAgentCallable?: boolean;
}

export const AUTHORITATIVE_USER_EXCLUSIVE_BINDINGS = new Map<string, { controller: string; methodName: string; endpoint: string }>([
  ['QUIZ_SUBMISSION', { controller: 'QuizController', methodName: 'submit', endpoint: 'POST /api/quizzes/{quizId}/attempts' }],
  ['CHECKIN_SUMMARY_SUBMIT', { controller: 'RoadmapLearningLoopController', methodName: 'checkIn', endpoint: 'POST /api/roadmap-nodes/{nodeId}/check-ins' }],
  ['ACCEPT_ARTIFACT_SUBMISSION', { controller: 'RoadmapArtifactController', methodName: 'accept', endpoint: 'POST /api/roadmap-artifacts/{artifactId}/accept' }],
  ['AUTH_LOGIN', { controller: 'AuthenticationController', methodName: 'login', endpoint: 'POST /api/auth/login' }],
  ['AUTH_REGISTER', { controller: 'AuthenticationController', methodName: 'register', endpoint: 'POST /api/auth/register' }],
  ['GOVERNANCE_GRANT_APPROVAL', { controller: 'AgentGrantController', methodName: 'create', endpoint: 'POST /api/agent-grants' }]
]);

export function validateUserExclusiveOperations(
  operations: UserExclusiveOperationEntry[],
  endpointMap?: Map<string, { controller: string; methodName: string; paramString?: string; body?: string }>
): { ok: boolean; count: number } {
  if (!Array.isArray(operations) || operations.length === 0) {
    throw new Error('ERR_EMPTY_USER_EXCLUSIVE_OPERATIONS: user_exclusive_operations in coverage must not be empty');
  }

  const REQUIRED_ACTIONS = new Set(USER_EXCLUSIVE_ACTIONS);
  const seen = new Set<string>();

  const FABRICATED_PATTERNS = [
    /\bmagic\b/i, /\bdummy\b/i, /\bfabricated\b/i, /\bfake\b/i,
    /\btodo\b/i, /\bplaceholder\b/i, /\bnone\b/i, /\bunverified\b/i, /\bbypass\b/i
  ];

  for (const op of operations) {
    if (seen.has(op.action)) {
      throw new Error(`ERR_DUPLICATE_USER_EXCLUSIVE_ACTION: Duplicate user exclusive action '${op.action}' in coverage`);
    }
    seen.add(op.action);

    if (op.isAgentCallable !== false) {
      throw new Error(`ERR_USER_EXCLUSIVE_AGENT_CALLABLE: User exclusive action '${op.action}' must have isAgentCallable strictly set to false`);
    }

    if (!op.defenseMechanism || typeof op.defenseMechanism !== 'string' || op.defenseMechanism.trim().length === 0) {
      throw new Error(`ERR_MISSING_USER_EXCLUSIVE_DEFENSE: User-exclusive operation '${op.action}' must declare defenseMechanism provenance`);
    }

    // Reject fabricated or placeholder defense text
    for (const pat of FABRICATED_PATTERNS) {
      if (pat.test(op.defenseMechanism)) {
        throw new Error(`ERR_FABRICATED_DEFENSE_MECHANISM: User-exclusive operation '${op.action}' contains fabricated or placeholder defense text: '${op.defenseMechanism}'`);
      }
    }

    // Verify specific provenance mechanism citations
    if (['QUIZ_SUBMISSION', 'CHECKIN_SUMMARY_SUBMIT', 'ACCEPT_ARTIFACT_SUBMISSION'].includes(op.action)) {
      const hasGuardRef = op.defenseMechanism.includes('assertAuthenticityGuards') || op.defenseMechanism.includes('uiActionDispatcher');
      const hasPrincipalRef = op.defenseMechanism.includes('@AuthenticationPrincipal') || op.defenseMechanism.includes('AuthenticatedUser') || op.defenseMechanism.includes('本人') || op.defenseMechanism.includes('主权');
      if (!hasGuardRef || !hasPrincipalRef) {
        throw new Error(`ERR_UNPROVEN_DEFENSE_PROVENANCE: User-exclusive operation '${op.action}' defenseMechanism must cite assertAuthenticityGuards and @AuthenticationPrincipal principal binding`);
      }
    } else if (['AUTH_LOGIN', 'AUTH_REGISTER'].includes(op.action)) {
      const hasAuthRef = op.defenseMechanism.includes('/login') || op.defenseMechanism.includes('/register') || op.defenseMechanism.includes('AuthenticationService') || op.defenseMechanism.includes('凭据') || op.defenseMechanism.includes('注册') || op.defenseMechanism.includes('认证');
      if (!hasAuthRef) {
        throw new Error(`ERR_UNPROVEN_DEFENSE_PROVENANCE: User-exclusive operation '${op.action}' defenseMechanism must cite user authentication/registration credential flow`);
      }
    } else if (op.action === 'GOVERNANCE_GRANT_APPROVAL') {
      const hasGrantRef = op.defenseMechanism.includes('WAITING_CONFIRMATION') || op.defenseMechanism.includes('WAITING_AUTHORIZATION') || op.defenseMechanism.includes('@AuthenticationPrincipal') || op.defenseMechanism.includes('授权') || op.defenseMechanism.includes('审批');
      if (!hasGrantRef) {
        throw new Error(`ERR_UNPROVEN_DEFENSE_PROVENANCE: User-exclusive operation '${op.action}' defenseMechanism must cite governance authorization/WAITING_CONFIRMATION mechanism`);
      }
    }

    const parts = (op.controller || '').split('.');
    if (parts.length !== 2) {
      throw new Error(`ERR_INVALID_USER_EXCLUSIVE_CONTROLLER_FORMAT: Controller '${op.controller}' for action '${op.action}' must be in ControllerClass.methodName format`);
    }
    const [ctrlClass, ctrlMethod] = parts;

    if (endpointMap) {
      const ep = endpointMap.get(op.endpoint);
      if (!ep) {
        throw new Error(`ERR_UNVERIFIED_USER_EXCLUSIVE_ENDPOINT: Endpoint '${op.endpoint}' for action '${op.action}' does not exist in backend sources`);
      }
      if (ep.controller !== ctrlClass || ep.methodName !== ctrlMethod) {
        throw new Error(`ERR_USER_EXCLUSIVE_HANDLER_MISMATCH: Declared handler '${op.controller}' does not match real handler '${ep.controller}.${ep.methodName}' for endpoint '${op.endpoint}'`);
      }

      // Check Java defense in endpoint info if provided
      if (['QUIZ_SUBMISSION', 'CHECKIN_SUMMARY_SUBMIT', 'ACCEPT_ARTIFACT_SUBMISSION', 'GOVERNANCE_GRANT_APPROVAL'].includes(op.action) && ep.paramString !== undefined) {
        const hasAuthPrincipal = ep.paramString.includes('@AuthenticationPrincipal') && ep.paramString.includes('AuthenticatedUser');
        if (!hasAuthPrincipal) {
          throw new Error(`ERR_UNPROVEN_DEFENSE_IN_JAVA_SOURCE: Real Java handler '${ep.controller}.${ep.methodName}' does not declare @AuthenticationPrincipal AuthenticatedUser in source parameters for user-exclusive operation '${op.action}'`);
        }
      }
      if (['AUTH_LOGIN', 'AUTH_REGISTER'].includes(op.action) && (ep.paramString !== undefined || ep.body !== undefined)) {
        const hasAuthService = (ep.body || '').includes('authenticationService') || (ep.paramString || '').includes('Request');
        if (!hasAuthService) {
          throw new Error(`ERR_UNPROVEN_DEFENSE_IN_JAVA_SOURCE: Real Java handler '${ep.controller}.${ep.methodName}' does not use AuthenticationService for user-exclusive operation '${op.action}'`);
        }
      }
    }

    // Check authoritative action-to-operation binding (bind each action to its authoritative operation, not just generic handler existence)
    const authBinding = AUTHORITATIVE_USER_EXCLUSIVE_BINDINGS.get(op.action);
    if (!authBinding) {
      throw new Error(`ERR_UNKNOWN_USER_EXCLUSIVE_ACTION: Action '${op.action}' is not an authoritative user-exclusive action`);
    }
    if (op.endpoint !== authBinding.endpoint || ctrlClass !== authBinding.controller || ctrlMethod !== authBinding.methodName) {
      throw new Error(`ERR_USER_EXCLUSIVE_AUTHORITATIVE_BINDING_MISMATCH: User-exclusive action '${op.action}' falsely bound to operation '${op.endpoint}' (${ctrlClass}.${ctrlMethod}); expected authoritative binding '${authBinding.endpoint}' (${authBinding.controller}.${authBinding.methodName})`);
    }

    const forbiddenWireNames = [
      op.action.toLowerCase(),
      op.action.toLowerCase().replace(/_/g, '.'),
      `${ctrlClass}.${ctrlMethod}`.toLowerCase()
    ];
    for (const fwn of forbiddenWireNames) {
      if (FROZEN_JAVA_REGISTERED_TOOLS.has(fwn)) {
        throw new Error(`ERR_USER_EXCLUSIVE_REGISTERED_AS_TOOL: User-exclusive action '${op.action}' matches registered tool '${fwn}'`);
      }
    }
  }

  for (const req of REQUIRED_ACTIONS) {
    if (!seen.has(req)) {
      throw new Error(`ERR_MISSING_REQUIRED_USER_EXCLUSIVE_ACTION: Coverage is missing required user-exclusive action '${req}'`);
    }
  }

  return { ok: true, count: operations.length };
}

export interface CoverageSummary {
  total_frontend_routes?: number;
  total_backend_registered_tools?: number;
  allowed_tools_count?: number;
  disabled_tools_count?: number;
  pending_tools_count?: number;
  user_exclusive_operations_count?: number;
  authoritative_facts_sources_count?: number;
}

export interface CrossContractProvenance {
  minimax?: {
    worktree?: string;
    head_commit?: string;
    descriptor_commit?: string;
    schema_path?: string;
    schema_sha256?: string;
    manifest_path?: string;
    manifest_sha256?: string;
    descriptors_path?: string;
    descriptors_sha256?: string;
  };
  deepseek?: {
    worktree?: string;
    head_commit?: string;
    metadata_path?: string;
    metadata_sha256?: string;
    semantics_path?: string;
    semantics_sha256?: string;
  };
}

export interface BusinessCoverageData {
  coverage_summary?: CoverageSummary;
  cross_contract_provenance?: CrossContractProvenance;
  [key: string]: unknown;
}

function getNodeModules(): { fs: any; path: any; cp?: any; crypto?: any } | null {
  try {
    const proc = (globalThis as any).process;
    if (proc && proc.versions && proc.versions.node) {
      const req = (globalThis as any).require || (typeof eval !== 'undefined' ? eval('require') : null);
      if (typeof req === 'function') {
        return { fs: req('fs'), path: req('path'), cp: req('child_process'), crypto: req('crypto') };
      }
    }
  } catch {
    // fallback
  }
  return null;
}

export function validateCoverageSummaryAndProvenance(
  coverage: BusinessCoverageData,
  manifest: CapabilityManifest,
  hashes?: {
    manifestHash?: string;
    schemaHash?: string;
    metadataHash?: string;
    descriptorsHash?: string;
    semanticsHash?: string;
  },
  options?: {
    skipGitCommitCheck?: boolean;
  }
): { ok: boolean } {
  if (coverage.coverage_summary) {
    const cs = coverage.coverage_summary;
    const exposureBreakdown = manifest.tools.reduce((acc: Record<string, number>, t) => {
      const s = t.exposure?.state || 'unknown';
      acc[s] = (acc[s] || 0) + 1;
      return acc;
    }, {});

    if (cs.total_backend_registered_tools !== undefined && cs.total_backend_registered_tools !== manifest.tools.length) {
      throw new Error(`ERR_COVERAGE_SUMMARY_TOOL_COUNT_MISMATCH: coverage_summary total_backend_registered_tools (${cs.total_backend_registered_tools}) does not match manifest tool count (${manifest.tools.length})`);
    }
    if (cs.allowed_tools_count !== undefined && cs.allowed_tools_count !== exposureBreakdown.allowed) {
      throw new Error(`ERR_COVERAGE_SUMMARY_ALLOWED_MISMATCH: coverage_summary allowed_tools_count (${cs.allowed_tools_count}) does not match manifest allowed tools (${exposureBreakdown.allowed})`);
    }
    if (cs.disabled_tools_count !== undefined && cs.disabled_tools_count !== exposureBreakdown.disabled) {
      throw new Error(`ERR_COVERAGE_SUMMARY_DISABLED_MISMATCH: coverage_summary disabled_tools_count (${cs.disabled_tools_count}) does not match manifest disabled tools (${exposureBreakdown.disabled})`);
    }
    if (cs.pending_tools_count !== undefined && cs.pending_tools_count !== exposureBreakdown.pending) {
      throw new Error(`ERR_COVERAGE_SUMMARY_PENDING_MISMATCH: coverage_summary pending_tools_count (${cs.pending_tools_count}) does not match manifest pending tools (${exposureBreakdown.pending})`);
    }
  }

  if (coverage.cross_contract_provenance && hashes) {
    const prov = coverage.cross_contract_provenance;
    if (prov.minimax) {
      if (hashes.manifestHash && prov.minimax.manifest_sha256 && prov.minimax.manifest_sha256 !== hashes.manifestHash) {
        throw new Error(`ERR_COVERAGE_PROVENANCE_MANIFEST_MISMATCH: coverage cross_contract_provenance minimax.manifest_sha256 (${prov.minimax.manifest_sha256}) does not match manifest file SHA-256 (${hashes.manifestHash})`);
      }
      if (hashes.schemaHash && prov.minimax.schema_sha256 && prov.minimax.schema_sha256 !== hashes.schemaHash) {
        throw new Error(`ERR_COVERAGE_PROVENANCE_SCHEMA_MISMATCH: coverage cross_contract_provenance minimax.schema_sha256 (${prov.minimax.schema_sha256}) does not match schema file SHA-256 (${hashes.schemaHash})`);
      }
      if (hashes.descriptorsHash && prov.minimax.descriptors_sha256 && prov.minimax.descriptors_sha256 !== hashes.descriptorsHash) {
        throw new Error(`ERR_COVERAGE_PROVENANCE_DESCRIPTORS_MISMATCH: coverage cross_contract_provenance minimax.descriptors_sha256 (${prov.minimax.descriptors_sha256}) does not match descriptors SHA-256 (${hashes.descriptorsHash})`);
      }
    }
    if (prov.deepseek) {
      if (hashes.metadataHash && prov.deepseek.metadata_sha256 && prov.deepseek.metadata_sha256 !== hashes.metadataHash) {
        throw new Error(`ERR_COVERAGE_PROVENANCE_METADATA_MISMATCH: coverage cross_contract_provenance deepseek.metadata_sha256 (${prov.deepseek.metadata_sha256}) does not match metadata file SHA-256 (${hashes.metadataHash})`);
      }
      if (hashes.semanticsHash && prov.deepseek.semantics_sha256 && prov.deepseek.semantics_sha256 !== hashes.semanticsHash) {
        throw new Error(`ERR_COVERAGE_PROVENANCE_SEMANTICS_MISMATCH: coverage cross_contract_provenance deepseek.semantics_sha256 (${prov.deepseek.semantics_sha256}) does not match semantics file SHA-256 (${hashes.semanticsHash})`);
      }
    }

    const nodeMods = getNodeModules();
    if (nodeMods && nodeMods.cp && nodeMods.crypto && !options?.skipGitCommitCheck) {
      const checkCommitArtifact = (commit: string, relPath: string, expectedHash: string, sourceName: string) => {
        try {
          const proc = (globalThis as any).process;
          const cwd = proc?.cwd?.() || '';
          const gitCwd = (prov[sourceName as 'minimax' | 'deepseek']?.worktree && nodeMods.fs.existsSync(prov[sourceName as 'minimax' | 'deepseek']!.worktree!))
            ? prov[sourceName as 'minimax' | 'deepseek']!.worktree!
            : cwd;
          const content = nodeMods.cp.execFileSync('git', ['show', `${commit}:${relPath}`], { encoding: 'utf8', cwd: gitCwd });
          const actualHash = nodeMods.crypto.createHash('sha256').update(content).digest('hex');
          if (actualHash !== expectedHash) {
            throw new Error(`ERR_COVERAGE_PROVENANCE_COMMIT_HASH_MISMATCH: Declared commit '${commit}' for ${sourceName} contains '${relPath}' with SHA-256 '${actualHash}', which does not match declared '${expectedHash}'`);
          }
        } catch (err: any) {
          if (err.message?.includes('ERR_COVERAGE_PROVENANCE_COMMIT_HASH_MISMATCH')) {
            throw err;
          }
          throw new Error(`ERR_COVERAGE_PROVENANCE_COMMIT_NOT_FOUND: Failed to read '${relPath}' from commit '${commit}' in ${sourceName}: ${err.message}`);
        }
      };

      if (prov.deepseek?.head_commit) {
        if (prov.deepseek.metadata_path && prov.deepseek.metadata_sha256) {
          checkCommitArtifact(prov.deepseek.head_commit, prov.deepseek.metadata_path, prov.deepseek.metadata_sha256, 'deepseek');
        }
        if (prov.deepseek.semantics_path && prov.deepseek.semantics_sha256) {
          checkCommitArtifact(prov.deepseek.head_commit, prov.deepseek.semantics_path, prov.deepseek.semantics_sha256, 'deepseek');
        }
      }

      if (prov.minimax?.head_commit) {
        if (prov.minimax.manifest_path && prov.minimax.manifest_sha256) {
          checkCommitArtifact(prov.minimax.head_commit, prov.minimax.manifest_path, prov.minimax.manifest_sha256, 'minimax');
        }
        if (prov.minimax.schema_path && prov.minimax.schema_sha256) {
          checkCommitArtifact(prov.minimax.head_commit, prov.minimax.schema_path, prov.minimax.schema_sha256, 'minimax');
        }
      }

      const descCommit = prov.minimax?.descriptor_commit || prov.minimax?.head_commit;
      if (descCommit && prov.minimax?.descriptors_path && prov.minimax?.descriptors_sha256) {
        checkCommitArtifact(descCommit, prov.minimax.descriptors_path, prov.minimax.descriptors_sha256, 'minimax');
      }
    }
  }

  return { ok: true };
}

export const KNOWN_TOOL_KEYS = new Set([
  'name', 'version', 'category', 'description',
  'when_to_use', 'when_not_to_use',
  'input_schema', 'output_schema',
  'side_effect', 'permission', 'confirmation', 'idempotency',
  'timeout_ms', 'error_contract', 'cost_hint', 'exposure',
  'authoritative_facts', 'examples', 'source_provenance'
]);

export const VERIFIED_HANDLER_BINDINGS: Record<string, string> = {
  'artifacts.evaluate': 'RoadmapArtifactService.evaluate',
  'artifacts.get': 'RoadmapArtifactService.artifact',
  'artifacts.list': 'RoadmapArtifactService.artifacts',
  'artifacts.submit': 'RoadmapArtifactService.submit',
  'assessment.attempt.get': 'QuizService.getAttempt',
  'assessment.mastery.list': 'QuizService.listMastery',
  'assessment.node_quiz.generate': 'RoadmapLearningLoopService.retryQuiz',
  'assessment.node_quiz.retry': 'RoadmapLearningLoopService.retryQuiz',
  'assessment.node_quiz_status.get': 'RoadmapLearningLoopService.quiz',
  'assessment.quiz.get': 'QuizService.get',
  'assessment.wrong_question_review.create': 'WrongQuestionReviewService.create',
  'assessment.wrong_questions.list': 'WrongQuestionService.list',
  'assessment.wrong_questions.summary': 'WrongQuestionService.summary',
  'automation.rules.list': 'AssistantAutomationService.list',
  'automation.settings.get': 'AssistantAutomationService.settings',
  'developer.code.search': 'WorkspaceDeveloperService.searchCode',
  'developer.file.read': 'WorkspaceDeveloperService.readFile',
  'developer.file_tree.get': 'WorkspaceDeveloperService.getFileTree',
  'developer.git.commit': 'WorkspaceDeveloperService.commitConfirmed',
  'developer.git.commit.preview': 'WorkspaceDeveloperService.previewGitCommit',
  'developer.git.diff': 'WorkspaceDeveloperService.getGitDiff',
  'developer.git.log': 'WorkspaceDeveloperService.getGitLog',
  'developer.git.push': 'WorkspaceDeveloperService.pushConfirmed',
  'developer.git.push.preview': 'WorkspaceDeveloperService.previewGitPush',
  'developer.git.status': 'WorkspaceDeveloperService.getGitStatus',
  'developer.interface_fallback.execute': 'LocalInterfaceFallbackService.execute',
  'developer.interface_fallback.preview': 'InterfaceFallbackPolicy.preview',
  'developer.patch.apply': 'WorkspaceDeveloperService.applyConfirmedPatch',
  'developer.patch.preview': 'WorkspaceDeveloperService.previewPatch',
  'developer.tests.recommend': 'WorkspaceDeveloperService.recommendTests',
  'governance.audit.list': 'AgentGovernanceService.listAuditLogs',
  'governance.executions.list': 'AgentGovernanceService.listExecutions',
  'governance.health.get': 'AssistantHealthService.summarize',
  'learning.context.get': 'AgentLearningContextService.get',
  'learning.goal.create': 'CreateLearningGoalService.create',
  'learning.goals.list': 'CreateLearningGoalService.list',
  'learning.plan.create': 'LearningPlanService.create',
  'learning.plan.get': 'LearningPlanService.requireOwnedPlan',
  'learning.plans.list': 'LearningPlanService.list',
  'learning.task.update': 'LearningTaskService.changeStatusIdempotently',
  'learning.tasks.list': 'LearningTaskService.list',
  'materials.get': 'MaterialService.get',
  'materials.list': 'MaterialService.list',
  'materials.text.import': 'MaterialService.createText',
  'materials.web.import': 'MaterialService.createWeb',
  'navigation.resolve': 'NavigationToolHandler.invoke',
  'notifications.list': 'NotificationService.list',
  'notifications.mark_read': 'NotificationService.markRead',
  'roadmap.current.get': 'RoadmapQueryService.currentMapIfPresent',
  'roadmap.enroll': 'RoadmapEnrollmentService.enroll',
  'roadmap.module.get': 'RoadmapQueryService.currentModule',
  'roadmap.node.get': 'RoadmapQueryService.currentNode',
  'roadmap.stage.get': 'RoadmapQueryService.currentStage',
  'roadmap.upgrade': 'RoadmapUpgradeService.confirm',
  'runner.check.run': 'RunnerGovernanceService.submitExecution',
  'runner.dependencies.prepare': 'RunnerGovernanceService.submitExecution',
  'runner.execution.preview': 'RunnerGovernanceService.preview',
  'schedule.refresh': 'RoadmapScheduleService.refresh',
  'schedule.today.get': 'RoadmapScheduleService.getOrCreate',
  'schedule.unfinished.get': 'RoadmapScheduleService.getOrCreate',
  'settings.ai_status.get': 'AiCredentialService.settings',
  'settings.learning.get': 'UserSettingsService.get',
  'settings.learning.update': 'UserSettingsService.save',
  'workspaces.list': 'RoadmapArtifactService.workspaces',
  'workspaces.register': 'RoadmapArtifactService.createWorkspace'
};

export const ROUTE_PATH_MAP: Record<string, string> = {
  login: '/login',
  register: '/register',
  'not-found': '/:pathMatch(.*)*',
  assistant: '/',
  dashboard: '/dashboard',
  roadmap: '/roadmap',
  'roadmap-stage': '/roadmap/stages/:id',
  'roadmap-module': '/roadmap/modules/:id',
  'roadmap-node': '/roadmap/nodes/:id',
  goals: '/goals',
  plans: '/plans',
  'plan-detail': '/plans/:id',
  today: '/today',
  materials: '/materials',
  'material-detail': '/materials/:id',
  quiz: '/quizzes/:id',
  attempt: '/attempts/:id',
  'wrong-questions': '/wrong-questions',
  mastery: '/mastery',
  courses: '/courses',
  'course-detail': '/courses/:slug',
  lesson: '/lessons/:lessonId',
  knowledge: '/knowledge',
  'agent-plan': '/agent/plan',
  'agent-tasks': '/agent/tasks',
  activity: '/activity',
  'assistant-health': '/assistant/health',
  notifications: '/notifications',
  settings: '/settings',
  'settings-ai': '/settings/ai',
  'workspace-artifacts': '/workspaces'
};

export interface CapabilityToolEntry {
  name: string;
  version: number;
  category: string;
  description: string;
  when_to_use?: string[];
  when_not_to_use?: string[];
  input_schema?: Record<string, unknown>;
  output_schema?: {
    type?: string;
    required?: string[];
    properties?: Record<string, { type?: string; [key: string]: unknown }>;
    items?: {
      type?: string;
      properties?: Record<string, unknown>;
    };
    [key: string]: unknown;
  };
  side_effect?: {
    effect: 'READ' | 'NAVIGATE' | 'WRITE' | 'LOCAL';
    risk_level: 'NONE' | 'LOW' | 'HIGH';
    mutates_business_data?: boolean;
  };
  permission?: {
    required_scope?: string | null;
  };
  confirmation?: {
    mode: 'none' | 'always_user_confirmation' | 'conditional_scope_grant';
    waiting_status?: string | null;
    notes?: string;
  };
  idempotency?: {
    required: boolean;
  };
  timeout_ms?: number;
  cost_hint?: {
    local?: boolean;
    external_dependency?: string | null;
    notes?: string;
    [key: string]: unknown;
  };
  exposure?: {
    state: 'allowed' | 'disabled' | 'pending';
    reason: string;
  };
  authoritative_facts?: Array<{ fact: string; meaning: string }>;
  examples?: Array<{
    name: string;
    input?: Record<string, unknown>;
    expect: string;
    outcome: string;
    output?: unknown;
    fixture_kind?: string;
    [key: string]: unknown;
  }>;
  source_provenance?: {
    registration?: string;
    handler?: string;
    output_schema?: string;
  };
  [key: string]: unknown;
}

export interface CapabilityManifest {
  manifest_version: string;
  generated_at?: string;
  sources?: {
    descriptor_count?: number;
    descriptors_hash?: string;
    metadata_hash?: string;
    commit?: string;
    [key: string]: unknown;
  };
  tools: CapabilityToolEntry[];
  [key: string]: unknown;
}

export function findForbiddenField(
  obj: unknown,
  forbidden: Set<string> = new Set(['ownerId', 'token', 'password', 'secret', 'credential'])
): string | null {
  if (!obj || typeof obj !== 'object') return null;
  for (const [k, v] of Object.entries(obj)) {
    if (forbidden.has(k)) return k;
    if (typeof v === 'object' && v !== null) {
      const nested = findForbiddenField(v, forbidden);
      if (nested) return nested;
    }
  }
  return null;
}

export function fieldInSchema(schema: unknown, fieldName: string): boolean {
  if (!schema || typeof schema !== 'object') return false;
  const s = schema as Record<string, unknown>;
  if (s.properties && typeof s.properties === 'object' && fieldName in (s.properties as Record<string, unknown>)) return true;
  if (s.items && fieldInSchema(s.items, fieldName)) return true;
  if (s.properties && typeof s.properties === 'object') {
    for (const sub of Object.values(s.properties as Record<string, unknown>)) {
      if (fieldInSchema(sub, fieldName)) return true;
    }
  }
  return false;
}

/* ------------------------------------------------------------------ *
 * Recursive JSON Schema Validator (Draft 2020-12 subset)
 * ------------------------------------------------------------------ */
function resolveRef(root: Record<string, unknown>, ref: string): Record<string, unknown> {
  if (!ref.startsWith('#/')) throw new Error(`Only local $ref supported: ${ref}`);
  let current: unknown = root;
  for (const part of ref.slice(2).split('/')) {
    current = (current as Record<string, unknown>)?.[part];
    if (current === undefined) throw new Error(`Unresolvable $ref: ${ref}`);
  }
  return current as Record<string, unknown>;
}

function typeOf(value: unknown): string {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  if (Number.isInteger(value)) return 'integer';
  if (typeof value === 'number') return 'number';
  return typeof value;
}

function matchesType(value: unknown, expected: string, allowPlaceholder = false): boolean {
  if (allowPlaceholder && value === '<shape-placeholder>') return true;
  const actual = typeOf(value);
  if (expected === 'number') return actual === 'number' || actual === 'integer';
  return actual === expected;
}

export function validateNodeAgainstSchema(
  rootSchema: Record<string, unknown>,
  schema: Record<string, unknown>,
  value: unknown,
  path = '$',
  errors: string[] = [],
  allowShapePlaceholder = false
): void {
  if (!schema || typeof schema !== 'object') return;

  if (schema.$ref && typeof schema.$ref === 'string') {
    validateNodeAgainstSchema(rootSchema, resolveRef(rootSchema, schema.$ref), value, path, errors, allowShapePlaceholder);
    return;
  }

  // allOf
  if (Array.isArray(schema.allOf)) {
    for (const sub of schema.allOf) {
      validateNodeAgainstSchema(rootSchema, sub as Record<string, unknown>, value, path, errors, allowShapePlaceholder);
    }
  }

  // anyOf
  if (Array.isArray(schema.anyOf)) {
    let matchCount = 0;
    for (const sub of schema.anyOf) {
      const subErrors: string[] = [];
      validateNodeAgainstSchema(rootSchema, sub as Record<string, unknown>, value, path, subErrors, allowShapePlaceholder);
      if (subErrors.length === 0) matchCount++;
    }
    if (matchCount === 0) {
      errors.push(`SCHEMA: ${path} must match at least one anyOf branch`);
    }
  }

  // oneOf
  if (Array.isArray(schema.oneOf)) {
    let matchCount = 0;
    for (const sub of schema.oneOf) {
      const subErrors: string[] = [];
      validateNodeAgainstSchema(rootSchema, sub as Record<string, unknown>, value, path, subErrors, allowShapePlaceholder);
      if (subErrors.length === 0) matchCount++;
    }
    if (matchCount !== 1) {
      errors.push(`SCHEMA: ${path} must match exactly one oneOf branch, matched ${matchCount}`);
    }
  }

  if (schema.const !== undefined && value !== schema.const) {
    errors.push(`SCHEMA: ${path} must equal ${JSON.stringify(schema.const)}`);
  }
  if (Array.isArray(schema.enum) && !schema.enum.includes(value)) {
    errors.push(`SCHEMA: ${path} value ${JSON.stringify(value)} not in allowed enum [${schema.enum.join(', ')}]`);
  }

  if (schema.type !== undefined) {
    const expected = Array.isArray(schema.type) ? (schema.type as string[]) : [schema.type as string];
    if (!expected.some((one) => matchesType(value, one, allowShapePlaceholder))) {
      errors.push(`SCHEMA: ${path} type must be ${expected.join('|')}, got ${typeOf(value)}`);
      return;
    }
  }

  if (typeof value === 'number') {
    if (typeof schema.minimum === 'number' && value < schema.minimum) {
      errors.push(`SCHEMA: ${path} value (${value}) < minimum (${schema.minimum})`);
    }
    if (typeof schema.maximum === 'number' && value > schema.maximum) {
      errors.push(`SCHEMA: ${path} value (${value}) > maximum (${schema.maximum})`);
    }
    if (typeof schema.exclusiveMinimum === 'number' && value <= schema.exclusiveMinimum) {
      errors.push(`SCHEMA: ${path} value (${value}) <= exclusiveMinimum (${schema.exclusiveMinimum})`);
    }
    if (typeof schema.exclusiveMaximum === 'number' && value >= schema.exclusiveMaximum) {
      errors.push(`SCHEMA: ${path} value (${value}) >= exclusiveMaximum (${schema.exclusiveMaximum})`);
    }
  }

  if (typeof value === 'string') {
    if (typeof schema.minLength === 'number' && value.length < schema.minLength) {
      errors.push(`SCHEMA: ${path} length < ${schema.minLength}`);
    }
    if (typeof schema.maxLength === 'number' && value.length > schema.maxLength) {
      errors.push(`SCHEMA: ${path} length > ${schema.maxLength}`);
    }
    if (typeof schema.pattern === 'string' && !new RegExp(schema.pattern).test(value)) {
      errors.push(`SCHEMA: ${path} does not match pattern ${schema.pattern}`);
    }
  }

  if (Array.isArray(value)) {
    if (typeof schema.minItems === 'number' && value.length < schema.minItems) {
      errors.push(`SCHEMA: ${path} items count (${value.length}) < ${schema.minItems}`);
    }
    if (typeof schema.maxItems === 'number' && value.length > schema.maxItems) {
      errors.push(`SCHEMA: ${path} items count (${value.length}) > ${schema.maxItems}`);
    }
    if (schema.uniqueItems === true) {
      const seen = new Set<string>();
      for (const item of value) {
        const repr = JSON.stringify(item);
        if (seen.has(repr)) {
          errors.push(`SCHEMA: ${path} contains duplicate items with uniqueItems: true (${repr})`);
          break;
        }
        seen.add(repr);
      }
    }
    if (schema.items && typeof schema.items === 'object') {
      value.forEach((item, idx) => {
        validateNodeAgainstSchema(rootSchema, schema.items as Record<string, unknown>, item, `${path}[${idx}]`, errors, allowShapePlaceholder);
      });
    }
  }

  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    const obj = value as Record<string, unknown>;
    if (Array.isArray(schema.required)) {
      for (const req of schema.required as string[]) {
        if (!Object.prototype.hasOwnProperty.call(obj, req)) {
          errors.push(`SCHEMA: ${path} missing required property '${req}'`);
        }
      }
    }
    if (schema.additionalProperties === false && schema.properties) {
      const allowedProps = new Set(Object.keys(schema.properties as Record<string, unknown>));
      for (const k of Object.keys(obj)) {
        if (!allowedProps.has(k)) {
          errors.push(`SCHEMA: ${path} contains unexpected property '${k}'`);
        }
      }
    }
    if (schema.properties && typeof schema.properties === 'object') {
      for (const [k, propSchema] of Object.entries(schema.properties as Record<string, unknown>)) {
        if (Object.prototype.hasOwnProperty.call(obj, k)) {
          validateNodeAgainstSchema(rootSchema, propSchema as Record<string, unknown>, obj[k], `${path}.${k}`, errors, allowShapePlaceholder);
        }
      }
    }
  }
}

export function validateCapabilityManifest(
  doc: CapabilityManifest,
  registeredToolsSet: Set<string> = FROZEN_JAVA_REGISTERED_TOOLS,
  verifiedBindings: Record<string, string> = VERIFIED_HANDLER_BINDINGS
): { ok: boolean; toolCount: number } {
  if (!doc || typeof doc !== 'object') {
    throw new Error('Manifest must be a non-null object');
  }
  if (doc.manifest_version !== '1.0-draft') {
    throw new Error(`Invalid manifest_version: expected '1.0-draft', got '${doc.manifest_version}'`);
  }

  // Root closedness check
  const KNOWN_ROOT_KEYS = new Set(['manifest_version', 'generated_at', 'sources', 'tools']);
  for (const k of Object.keys(doc)) {
    if (!KNOWN_ROOT_KEYS.has(k)) {
      throw new Error(`ERR_UNKNOWN_ROOT_FIELD: Manifest contains unrecognized root property: '${k}'`);
    }
  }

  if (!Array.isArray(doc.tools)) {
    throw new Error('Manifest tools must be an array');
  }

  // 1. Tool count and duplicate check
  const toolNames = doc.tools.map((t) => t.name);
  const seenNames = new Set<string>();
  for (const name of toolNames) {
    if (seenNames.has(name)) {
      throw new Error(`ERR_DUPLICATE_WIRE_NAME: Duplicate tool wire name detected: ${name}`);
    }
    seenNames.add(name);
  }

  // Omission check
  for (const registeredName of registeredToolsSet) {
    if (!seenNames.has(registeredName)) {
      throw new Error(`ERR_MISSING_REGISTERED_TOOL: Missing required registered tool: ${registeredName}`);
    }
  }

  // 2. Individual tool invariant checks
  for (const t of doc.tools) {
    // 2.1 Description check
    if (!t.description || typeof t.description !== 'string' || t.description.trim().length === 0) {
      throw new Error(`ERR_MISSING_DESCRIPTION: Tool ${t.name} is missing a non-empty string description`);
    }

    // 2.2 Unknown tool fields check
    for (const key of Object.keys(t)) {
      if (!KNOWN_TOOL_KEYS.has(key)) {
        throw new Error(`ERR_UNKNOWN_TOOL_FIELD: Tool ${t.name} contains unrecognized property: ${key}`);
      }
    }

    // 2.3 when_to_use check
    if (!Array.isArray(t.when_to_use) || t.when_to_use.length === 0) {
      throw new Error(`ERR_MISSING_WHEN_TO_USE: Tool ${t.name} is missing when_to_use array or has 0 items`);
    }

    // 2.4 cost_hint closedness check
    if (t.cost_hint && typeof t.cost_hint === 'object') {
      const KNOWN_COST_KEYS = new Set(['local', 'external_dependency', 'notes']);
      for (const ck of Object.keys(t.cost_hint)) {
        if (!KNOWN_COST_KEYS.has(ck)) {
          throw new Error(`ERR_UNKNOWN_COST_FIELD: Tool ${t.name} cost_hint contains unrecognized property: '${ck}'`);
        }
      }
    }

    // 2.5 User-exclusive operation check (checked before registry)
    if (
      t.name.includes('quiz.submit') ||
      t.name.includes('checkin.submit') ||
      t.name.includes('artifact.accept') ||
      t.name.includes('grant.approve') ||
      t.name === 'assessment.quiz.submit' ||
      t.name === 'auth.login' ||
      t.name === 'auth.register' ||
      t.name === 'governance.grant.approval' ||
      USER_EXCLUSIVE_ACTIONS.some((a) => t.name === a.toLowerCase() || t.name === a.toLowerCase().replace(/_/g, '.'))
    ) {
      throw new Error(`ERR_USER_EXCLUSIVE_EXPOSED: Boundary breach: User-exclusive operation ${t.name} cannot be exposed as an agent tool`);
    }

    // 2.6 Fictional wire name check
    if (!registeredToolsSet.has(t.name)) {
      throw new Error(`ERR_FICTIONAL_TOOL_TARGET: Fictional tool wire name not in Java registry: ${t.name}`);
    }

    // 2.7 Exact handler pairing check against verified Java registrations
    const expectedBinding = verifiedBindings[t.name];
    if (!expectedBinding) {
      throw new Error(`ERR_UNREGISTERED_TOOL_BINDING: No registered Java handler binding for tool '${t.name}'`);
    }
    const declaredHandler = t.source_provenance?.handler || '';
    if (!declaredHandler.includes(expectedBinding)) {
      throw new Error(`ERR_HANDLER_BINDING_MISMATCH: Tool '${t.name}' declared handler '${declaredHandler}' does not match registered receiver/method '${expectedBinding}'`);
    }

    // 2.8 Confirmation mode validation
    const mode = t.confirmation?.mode;
    const ALLOWED_CONFIRMATION_MODES = new Set(['none', 'always_user_confirmation', 'conditional_scope_grant']);
    if (!mode || !ALLOWED_CONFIRMATION_MODES.has(mode)) {
      throw new Error(`ERR_INVALID_CONFIRMATION_MODE: Tool ${t.name} confirmation mode '${mode}' is invalid`);
    }

    // Governance conflict check: HIGH risk cannot have confirmation mode none
    if (t.side_effect?.risk_level === 'HIGH' && mode === 'none') {
      throw new Error(`ERR_GOVERNANCE_CONFLICT: Governance conflict: HIGH risk tool cannot have confirmation mode 'none' (tool: ${t.name})`);
    }

    // 2.9 Write tools must be disabled prior to H11
    if (WRITE_TOOLS.has(t.name) && t.exposure?.state === 'allowed') {
      throw new Error(`ERR_WRITE_TOOL_EXPOSED: WRITE tool ${t.name} must be disabled prior to Task H11`);
    }

    // 2.9.1 F-G1: schedule.unfinished.get must not be allowed
    if (t.name === 'schedule.unfinished.get' && t.exposure?.state === 'allowed') {
      throw new Error(`ERR_SCHEDULE_UNFINISHED_EXPOSED: Boundary breach: Tool schedule.unfinished.get cannot be marked 'allowed'; must be 'pending' due to conditional transactional write in getOrCreate`);
    }

    // 2.10 Coding / developer tools must be disabled
    if ((t.name.startsWith('developer.') || t.name.startsWith('runner.')) && t.exposure?.state === 'allowed') {
      throw new Error(`ERR_CODING_RUNNER_EXPOSED: Security violation: Coding/Developer tool ${t.name} must be disabled by default`);
    }

    // 2.11 Examples validation: minItems, required output, full schema matching, forbidden security fields
    if (!Array.isArray(t.examples) || t.examples.length === 0) {
      throw new Error(`ERR_EMPTY_EXAMPLES: Tool ${t.name} must contain at least 1 example`);
    }

    for (const ex of t.examples) {
      const forbiddenInput = findForbiddenField(ex.input);
      if (forbiddenInput) {
        throw new Error(`ERR_ILLEGAL_EXAMPLE_OWNER: Security violation: Example input contains forbidden '${forbiddenInput}' parameter in tool ${t.name}`);
      }
      const forbiddenOutput = findForbiddenField(ex.output);
      if (forbiddenOutput) {
        throw new Error(`ERR_ILLEGAL_EXAMPLE_OWNER: Security violation: Example output contains forbidden '${forbiddenOutput}' parameter in tool ${t.name}`);
      }

      // Input schema full validation
      if (t.input_schema && ex.input !== undefined) {
        const inputErrors: string[] = [];
        validateNodeAgainstSchema(
          t.input_schema as Record<string, unknown>,
          t.input_schema as Record<string, unknown>,
          ex.input,
          `${t.name}.examples[${ex.name}].input`,
          inputErrors
        );
        if (inputErrors.length > 0) {
          throw new Error(`ERR_INVALID_INPUT_INSTANCE: Tool ${t.name} example '${ex.name}' input violates schema: ${inputErrors[0]}`);
        }
      }

      // Output validation
      if (ex.outcome === 'ok') {
        if (!Object.prototype.hasOwnProperty.call(ex, 'output') || ex.output === undefined) {
          throw new Error(`ERR_MISSING_SUCCESSFUL_OUTPUT: Example '${ex.name}' in tool ${t.name} with outcome 'ok' must provide an output field`);
        }

        if (t.output_schema && ex.output !== null && ex.output !== undefined) {
          const outputErrors: string[] = [];
          validateNodeAgainstSchema(
            t.output_schema as Record<string, unknown>,
            t.output_schema as Record<string, unknown>,
            ex.output,
            `${t.name}.examples[${ex.name}].output`,
            outputErrors,
            ex.fixture_kind === 'shape_placeholder'
          );
          if (outputErrors.length > 0) {
            throw new Error(`ERR_INVALID_OUTPUT_INSTANCE: Tool ${t.name} example '${ex.name}' output violates schema: ${outputErrors[0]}`);
          }
        }
      }
    }

    // 2.12 Authoritative facts verification against tool output_schema
    for (const fact of t.authoritative_facts || []) {
      if (!fieldInSchema(t.output_schema, fact.fact)) {
        throw new Error(`ERR_UNVERIFIED_AUTHORITATIVE_FACT: Authoritative fact '${fact.fact}' has no declared source in tool ${t.name} output schema`);
      }
    }
  }

  return { ok: true, toolCount: doc.tools.length };
}

function stripOuterParentheses(str: string): string {
  let s = str.trim();
  while (s.startsWith('(') && s.endsWith(')')) {
    let depth = 0;
    let matching = true;
    for (let i = 0; i < s.length - 1; i++) {
      if (s[i] === '(') depth++;
      else if (s[i] === ')') depth--;
      if (depth === 0) {
        matching = false;
        break;
      }
    }
    if (matching) {
      s = s.slice(1, -1).trim();
    } else {
      break;
    }
  }
  return s;
}

function extractCallAndRest(
  expr: string,
  rVar: string,
  tMethod: string
): { callPart: string; rest: string } | null {
  const prefixRegex = new RegExp(`^(?:this\\.)?\\b${rVar}\\s*\\.\\s*${tMethod}\\s*\\(`);
  const match = expr.match(prefixRegex);
  if (!match) return null;

  const openParenIndex = match[0].length - 1;
  let depth = 1;
  let i = openParenIndex + 1;
  while (i < expr.length && depth > 0) {
    const ch = expr[i];
    if (ch === '(') depth++;
    else if (ch === ')') depth--;
    i++;
  }
  if (depth !== 0) return null;

  const callPart = expr.slice(0, i);
  const rest = expr.slice(i).trim();
  return { callPart, rest };
}

export interface DelegationVerifyOptions {
  backendJavaDir?: string;
  dtoSources?: Record<string, string>;
}

function findJavaFilesInDir(fs: any, path: any, dir: string, filter: (name: string) => boolean): string[] {
  let results: string[] = [];
  if (!fs.existsSync(dir)) return results;
  try {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        results = results.concat(findJavaFilesInDir(fs, path, full, filter));
      } else if (filter(entry.name)) {
        results.push(full);
      }
    }
  } catch {
    // ignore
  }
  return results;
}

function verifyDtoFactorySource(
  dtoClass: string,
  methodName: string,
  options?: DelegationVerifyOptions
): { ok: boolean; reason?: string } {
  let dtoSource: string | null = null;

  // 1. Check if provided directly in dtoSources option
  if (options?.dtoSources && options.dtoSources[dtoClass]) {
    dtoSource = options.dtoSources[dtoClass];
  } else {
    // 2. Try to read from filesystem if in Node/Vitest
    const nodeMods = getNodeModules();
    if (nodeMods) {
      const proc = (globalThis as any).process;
      const cwd = proc?.cwd?.() || '';
      const dirs = options?.backendJavaDir ? [options.backendJavaDir] : [
        nodeMods.path.resolve(cwd, 'backend/src/main/java'),
        nodeMods.path.resolve(cwd, '../backend/src/main/java')
      ];

      for (const d of dirs) {
        if (nodeMods.fs.existsSync(d)) {
          const files = findJavaFilesInDir(nodeMods.fs, nodeMods.path, d, (n: string) => n === `${dtoClass}.java`);
          if (files.length === 1) {
            try {
              dtoSource = nodeMods.fs.readFileSync(files[0], 'utf8');
              break;
            } catch {
              // ignore
            }
          }
        }
      }
    }
  }

  if (dtoSource === null) {
    return {
      ok: false,
      reason: `ERR_UNPROVEN_DTO_CLASS: Referenced DTO class '${dtoClass}' does not exist or source could not be loaded`
    };
  }

  return validateFactorySource(dtoClass, methodName, dtoSource);
}

function isValidTransformChain(
  rest: string,
  options?: DelegationVerifyOptions
): { ok: boolean; reason?: string } {
  if (!rest) return { ok: true };
  // Bounded supported transforms on service call results:
  // e.g. .stream().map(...).toList() or .stream().map(...).collect(Collectors.toList())
  const streamMapPrefix = rest.match(/^\.stream\s*\(\s*\)\s*\.map\s*\(/);
  if (!streamMapPrefix) {
    return { ok: false, reason: 'ERR_UNSUPPORTED_TRANSFORM: Transform chain must start with .stream().map(...)' };
  }

  const openIndex = streamMapPrefix[0].length - 1;
  let depth = 1;
  let i = openIndex + 1;
  while (i < rest.length && depth > 0) {
    if (rest[i] === '(') depth++;
    else if (rest[i] === ')') depth--;
    i++;
  }
  if (depth !== 0) {
    return { ok: false, reason: 'ERR_UNSUPPORTED_TRANSFORM: Malformed parentheses in stream transform' };
  }

  const mapArg = stripOuterParentheses(rest.slice(openIndex + 1, i - 1).trim());

  // Strict check on mapArg: Must be an approved DTO method reference, e.g. TargetDto::from
  // Lambdas, expressions returning null, casts, or arbitrary functions are rejected fail-closed.
  const methodRefMatch = mapArg.match(/^([A-Z][A-Za-z0-9_]*)::([A-Za-z0-9_]+)$/);
  if (!methodRefMatch) {
    return {
      ok: false,
      reason: `ERR_UNSUPPORTED_MAP_TRANSFORM: Stream map transform is not an approved DTO factory method reference: '${mapArg}'`
    };
  }

  const dtoClass = methodRefMatch[1];
  const dtoMethod = methodRefMatch[2];

  const factoryCheck = verifyDtoFactorySource(dtoClass, dtoMethod, options);
  if (!factoryCheck.ok) {
    return factoryCheck;
  }

  const afterMap = rest.slice(i).trim();
  const isTerminalList =
    /^\.toList\s*\(\s*\)$/.test(afterMap) ||
    /^\.collect\s*\(\s*(?:Collectors\.)?toList\s*\(\s*\)\s*\)$/.test(afterMap);
  if (!isTerminalList) {
    return {
      ok: false,
      reason: `ERR_UNSUPPORTED_TRANSFORM: Stream pipeline must terminate with .toList() or .collect(toList()): '${afterMap}'`
    };
  }

  return { ok: true };
}

function checkDirectCall(
  expr: string,
  receiverVars: string[],
  targetMethods: string[],
  options?: DelegationVerifyOptions
): { ok: boolean; reason?: string } {
  const unwrapped = stripOuterParentheses(expr);
  let lastTransformError: string | undefined;

  for (const rVar of receiverVars) {
    for (const tMethod of targetMethods) {
      const extracted = extractCallAndRest(unwrapped, rVar, tMethod);
      if (extracted) {
        const transformCheck = isValidTransformChain(extracted.rest, options);
        if (transformCheck.ok) {
          return { ok: true };
        } else {
          lastTransformError = transformCheck.reason;
        }
      }
    }
  }
  return {
    ok: false,
    reason: lastTransformError || 'Expression is not a direct service call or approved transform'
  };
}

export function verifyReturnDelegation(
  cleanBody: string,
  receiverVars: string[],
  targetMethods: string[],
  options?: DelegationVerifyOptions
): { ok: boolean; reason?: string } {
  // Strip comments and replace string literals with empty placeholders
  const stripped = cleanBody.replace(
    /("([^"\\]|\\.)*")|('([^'\\]|\\.)*')|(\/\*[\s\S]*?\*\/)|(\/\/[^\n]*)/g,
    (_match, dStr, _1, sStr) => {
      if (dStr) return '""';
      if (sStr) return "''";
      return ' ';
    }
  );

  // Unsupported control flow checks (fail-closed)
  if (/\?/.test(stripped)) {
    return {
      ok: false,
      reason: 'ERR_UNSUPPORTED_CONDITIONAL_BRANCH: Return expression or method body contains conditional ternary branch'
    };
  }
  if (/\b(if|switch|while|for|try|catch)\b/.test(stripped)) {
    return {
      ok: false,
      reason: 'ERR_UNSUPPORTED_CONTROL_FLOW: Branching, looping, or exception control flow is not supported for authoritative fact return delegation'
    };
  }

  const returnRegex = /\breturn\s+([^;]+);/g;
  const returnExprs: string[] = [];
  let m: RegExpExecArray | null;
  while ((m = returnRegex.exec(stripped)) !== null) {
    returnExprs.push(m[1].trim());
  }

  if (returnExprs.length === 0) {
    return { ok: false, reason: 'ERR_NO_RETURN: No return statement found' };
  }
  if (returnExprs.length > 1) {
    return { ok: false, reason: 'ERR_UNSUPPORTED_CONTROL_FLOW: Multiple return statements found' };
  }

  const rawExpr = returnExprs[0];
  const expr = stripOuterParentheses(rawExpr);

  if (expr === 'null') {
    return { ok: false, reason: 'ERR_RETURN_LITERAL_NULL: Return expression is literal null' };
  }

  // Check Pattern 1: Direct return of service call or approved transform
  const directCheck = checkDirectCall(expr, receiverVars, targetMethods, options);
  if (directCheck.ok) {
    return { ok: true };
  }

  // Check Pattern 2: Local variable assignment and return
  const isIdentifier = /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(expr);
  if (!isIdentifier) {
    return {
      ok: false,
      reason: directCheck.reason && directCheck.reason.startsWith('ERR_')
        ? directCheck.reason
        : `ERR_UNSUPPORTED_EXPRESSION: Return expression is not a direct service call or valid local variable: '${expr}'`
    };
  }

  const varName = expr;

  // Split into statements
  const statements = stripped
    .split(';')
    .map((s) => s.trim())
    .filter(Boolean);

  let initializedFromCall = false;
  let assignmentCount = 0;

  for (const stmt of statements) {
    // Check compound mutation: +=, -=, ++, --, etc.
    const compoundRegex = new RegExp(`(?<![A-Za-z0-9_$.])\\b${varName}\\s*(?:\\+=|-=|\\*=|/=|%=|&=|\\|=|\\^=|\\+\\+|--)`);
    const preIncRegex = new RegExp(`(?:\\+\\+|--)\\s*\\b${varName}\\b`);
    if (compoundRegex.test(stmt) || preIncRegex.test(stmt)) {
      return {
        ok: false,
        reason: `ERR_VARIABLE_OVERWRITTEN: Local variable '${varName}' was mutated via compound assignment or increment`
      };
    }

    // Match all direct or nested assignments to varName in this statement
    const assignPattern = new RegExp(`(?<![A-Za-z0-9_$.])\\b${varName}\\s*=(?!=)`, 'g');
    const matches = stmt.match(assignPattern) || [];

    if (matches.length > 0) {
      assignmentCount += matches.length;

      // Only a single top-level variable declaration is allowed to assign to varName
      const declRegex = new RegExp(`^(?:final\\s+)?(?:var|[A-Za-z0-9_<>\\[\\], ]+)\\s+\\b${varName}\\s*=\\s*(.+)$`);
      const declMatch = stmt.match(declRegex);

      if (declMatch && matches.length === 1 && !initializedFromCall) {
        const rhs = stripOuterParentheses(declMatch[1].trim());
        const rhsCallCheck = checkDirectCall(rhs, receiverVars, targetMethods, options);
        if (rhsCallCheck.ok) {
          initializedFromCall = true;
        } else {
          return {
            ok: false,
            reason: rhsCallCheck.reason && rhsCallCheck.reason.startsWith('ERR_')
              ? rhsCallCheck.reason
              : `ERR_UNVERIFIED_LOCAL_VARIABLE: Local variable '${varName}' initialized with unapproved expression: '${rhs}'`
          };
        }
      } else {
        // Any nested assignment, reassignment, or multiple assignments in the statement
        return {
          ok: false,
          reason: `ERR_VARIABLE_OVERWRITTEN: Local variable '${varName}' was reassigned or overwritten before return in statement: '${stmt}'`
        };
      }
    }
  }

  if (assignmentCount > 1) {
    return {
      ok: false,
      reason: `ERR_VARIABLE_OVERWRITTEN: Local variable '${varName}' was reassigned or overwritten before return (${assignmentCount} assignments found)`
    };
  }

  if (!initializedFromCall) {
    return {
      ok: false,
      reason: `ERR_UNVERIFIED_LOCAL_VARIABLE: Local variable '${varName}' was not initialized from expected service call`
    };
  }

  return { ok: true };
}
