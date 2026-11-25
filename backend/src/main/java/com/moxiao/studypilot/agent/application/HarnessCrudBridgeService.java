package com.moxiao.studypilot.agent.application;

import com.moxiao.studypilot.agent.api.CreateAgentExecutionRequest;
import com.moxiao.studypilot.agent.api.UpdateAgentExecutionRequest;
import com.moxiao.studypilot.agent.automation.AssistantAutomationRuleEntity;
import com.moxiao.studypilot.agent.automation.AssistantAutomationService;
import com.moxiao.studypilot.agent.automation.AssistantAutomationSettingsEntity;
import com.moxiao.studypilot.agent.automation.AutomationRuleResponse;
import com.moxiao.studypilot.agent.automation.AutomationRuleStatus;
import com.moxiao.studypilot.agent.automation.AutomationRuleType;
import com.moxiao.studypilot.agent.automation.AutomationSettingsResponse;
import com.moxiao.studypilot.agent.automation.CreateAutomationRuleRequest;
import com.moxiao.studypilot.agent.automation.UpdateAutomationRuleRequest;
import com.moxiao.studypilot.agent.domain.AgentScope;
import com.moxiao.studypilot.agent.domain.ExecutionStatus;
import com.moxiao.studypilot.agent.domain.ExecutionType;
import com.moxiao.studypilot.agent.domain.RiskLevel;
import com.moxiao.studypilot.agent.domain.TriggerType;
import com.moxiao.studypilot.agent.infrastructure.AgentExecutionEntity;
import com.moxiao.studypilot.agent.tool.AgentToolActionEntity;
import com.moxiao.studypilot.agent.tool.AgentToolActionJpaRepository;
import com.moxiao.studypilot.agent.tool.AgentToolActionStatus;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationResponse;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.agent.tool.AgentToolRiskLevel;
import com.moxiao.studypilot.assessment.api.CreateWrongQuestionReviewRequest;
import com.moxiao.studypilot.assessment.api.WrongQuestionResponse;
import com.moxiao.studypilot.assessment.application.WrongQuestionReviewService;
import com.moxiao.studypilot.assessment.application.WrongQuestionService;
import com.moxiao.studypilot.learning.api.CreateLearningPlanRequest;
import com.moxiao.studypilot.learning.api.CreateLearningTaskRequest;
import com.moxiao.studypilot.learning.api.InternalChangeTaskStatusRequest;
import com.moxiao.studypilot.learning.api.LearningGoalResponse;
import com.moxiao.studypilot.learning.api.LearningPlanResponse;
import com.moxiao.studypilot.learning.api.LearningTaskResponse;
import com.moxiao.studypilot.learning.application.CreateLearningGoalService;
import com.moxiao.studypilot.learning.application.LearningPlanService;
import com.moxiao.studypilot.learning.application.LearningTaskService;
import com.moxiao.studypilot.learning.domain.LearningGoal;
import com.moxiao.studypilot.learning.domain.LearningPlanStatus;
import com.moxiao.studypilot.learning.domain.LearningTaskStatus;
import com.moxiao.studypilot.learning.infrastructure.LearningPlanEntity;
import com.moxiao.studypilot.learning.infrastructure.LearningTaskEntity;
import com.moxiao.studypilot.material.api.CreateTextMaterialRequest;
import com.moxiao.studypilot.material.api.CreateWebMaterialRequest;
import com.moxiao.studypilot.material.api.MaterialResponse;
import com.moxiao.studypilot.material.application.MaterialService;
import com.moxiao.studypilot.material.domain.MaterialCategory;
import com.moxiao.studypilot.material.infrastructure.MaterialEntity;
import com.moxiao.studypilot.notification.api.CreateNotificationRequest;
import com.moxiao.studypilot.notification.api.NotificationResponse;
import com.moxiao.studypilot.notification.application.NotificationService;
import com.moxiao.studypilot.notification.domain.NotificationType;
import com.moxiao.studypilot.roadmap.api.CreateProjectWorkspaceRequest;
import com.moxiao.studypilot.roadmap.api.ProjectWorkspaceResponse;
import com.moxiao.studypilot.roadmap.api.RetryRoadmapQuizRequest;
import com.moxiao.studypilot.roadmap.application.RoadmapArtifactService;
import com.moxiao.studypilot.roadmap.application.RoadmapEnrollmentService;
import com.moxiao.studypilot.roadmap.application.RoadmapLearningLoopService;
import com.moxiao.studypilot.roadmap.application.RoadmapScheduleService;
import com.moxiao.studypilot.roadmap.application.RoadmapUpgradeService;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import com.moxiao.studypilot.user.api.AvailabilitySlotRequest;
import com.moxiao.studypilot.user.api.UpdateUserSettingsRequest;
import com.moxiao.studypilot.user.api.UserSettingsResponse;
import com.moxiao.studypilot.user.application.UserSettingsService;
import com.moxiao.studypilot.user.domain.PrivacyLevel;
import com.moxiao.studypilot.user.domain.WeekendPreference;
import com.moxiao.studypilot.user.infrastructure.UserSettingsEntity;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.time.DayOfWeek;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/**
 * M5 全站 CRUD 双轨权限治理与「说人话」审批桥接服务。
 *
 * <p>权限准则：
 * <ul>
 *   <li>查（READ / NAVIGATE）与增（CREATE）：免审批直通，直接执行并记录审计日志；</li>
 *   <li>改（UPDATE）与删（DELETE）：生成通俗易懂的「说人话」确认卡（零 UUID、零乐观锁版本号、零英文枚举），
 *       用户在卡片点击确认即完成显式授权与落库。</li>
 * </ul>
 */
@Service
public class HarnessCrudBridgeService {

    private static final Duration CONFIRMATION_TTL = Duration.ofMinutes(15);

    public static final Set<String> DIRECT_READ_TOOLS = Set.of(
            "learning.context.get",
            "learning.goals.list",
            "learning.plans.list",
            "learning.plan.get",
            "learning.tasks.list",
            "roadmap.current.get",
            "roadmap.stage.get",
            "roadmap.module.get",
            "roadmap.node.get",
            "schedule.today.get",
            "schedule.unfinished.get",
            "assessment.mastery.list",
            "assessment.wrong_questions.summary",
            "assessment.wrong_questions.list",
            "assessment.node_quiz_status.get",
            "assessment.quiz.get",
            "assessment.attempt.get",
            "materials.list",
            "materials.get",
            "settings.learning.get",
            "automation.settings.get",
            "automation.rules.list",
            "workspaces.list",
            "notifications.list",
            "navigation.resolve"
    );

    public static final Set<String> DIRECT_CREATE_TOOLS = Set.of(
            "learning.goal.create",
            "learning.plan.create",
            "learning.plan.confirm",
            "learning.task.create",
            "roadmap.enroll",
            "assessment.node_quiz.generate",
            "assessment.node_quiz.retry",
            "assessment.task_quiz.generate",
            "assessment.wrong_question_review.create",
            "materials.text.import",
            "materials.web.import",
            "workspaces.register",
            "notifications.mark_read",
            "automation.rule.create"
    );

    public static final Set<String> GOVERNED_UPDATE_TOOLS = Set.of(
            "learning.goal.update",
            "learning.plan.update",
            "learning.task.update",
            "roadmap.upgrade",
            "schedule.refresh",
            "materials.update",
            "settings.learning.update",
            "automation.rule.update",
            "automation.settings.update"
    );

    public static final Set<String> GOVERNED_DELETE_TOOLS = Set.of(
            "learning.goal.delete",
            "learning.plan.delete",
            "learning.task.delete",
            "materials.delete",
            "assessment.wrong_question.delete",
            "automation.rule.delete",
            "workspaces.delete"
    );

    private final AgentToolRegistry registry;
    private final AgentGovernanceService governanceService;
    private final AgentToolActionJpaRepository actionRepository;
    private final CreateLearningGoalService goalService;
    private final LearningPlanService planService;
    private final LearningTaskService taskService;
    private final RoadmapEnrollmentService roadmapEnrollmentService;
    private final RoadmapUpgradeService roadmapUpgradeService;
    private final RoadmapScheduleService roadmapScheduleService;
    private final RoadmapLearningLoopService roadmapLoopService;
    private final RoadmapArtifactService workspaceService;
    private final WrongQuestionService wrongQuestionService;
    private final WrongQuestionReviewService wrongQuestionReviewService;
    private final MaterialService materialService;
    private final NotificationService notificationService;
    private final UserSettingsService userSettingsService;
    private final AssistantAutomationService automationService;
    private final AgentGatewayService agentGatewayService;
    private final ObjectMapper objectMapper;

    public HarnessCrudBridgeService(
            AgentToolRegistry registry,
            AgentGovernanceService governanceService,
            AgentToolActionJpaRepository actionRepository,
            CreateLearningGoalService goalService,
            LearningPlanService planService,
            LearningTaskService taskService,
            RoadmapEnrollmentService roadmapEnrollmentService,
            RoadmapUpgradeService roadmapUpgradeService,
            RoadmapScheduleService roadmapScheduleService,
            RoadmapLearningLoopService roadmapLoopService,
            RoadmapArtifactService workspaceService,
            WrongQuestionService wrongQuestionService,
            WrongQuestionReviewService wrongQuestionReviewService,
            MaterialService materialService,
            NotificationService notificationService,
            UserSettingsService userSettingsService,
            AssistantAutomationService automationService,
            AgentGatewayService agentGatewayService,
            ObjectMapper objectMapper
    ) {
        this.registry = registry;
        this.governanceService = governanceService;
        this.actionRepository = actionRepository;
        this.goalService = goalService;
        this.planService = planService;
        this.taskService = taskService;
        this.roadmapEnrollmentService = roadmapEnrollmentService;
        this.roadmapUpgradeService = roadmapUpgradeService;
        this.roadmapScheduleService = roadmapScheduleService;
        this.roadmapLoopService = roadmapLoopService;
        this.workspaceService = workspaceService;
        this.wrongQuestionService = wrongQuestionService;
        this.wrongQuestionReviewService = wrongQuestionReviewService;
        this.materialService = materialService;
        this.notificationService = notificationService;
        this.userSettingsService = userSettingsService;
        this.automationService = automationService;
        this.agentGatewayService = agentGatewayService;
        this.objectMapper = objectMapper;
    }

    public boolean isDirectTool(String toolName) {
        return DIRECT_READ_TOOLS.contains(toolName) || DIRECT_CREATE_TOOLS.contains(toolName);
    }

    public boolean isGovernedTool(String toolName) {
        return GOVERNED_UPDATE_TOOLS.contains(toolName) || GOVERNED_DELETE_TOOLS.contains(toolName);
    }

    /**
     * 执行「查（READ/NAVIGATE）」与「增（CREATE）」免审批直通工具。
     */
    @Transactional
    public AgentToolInvocationResponse invokeDirect(
            String ownerId,
            String toolName,
            JsonNode rawArguments
    ) {
        JsonNode arguments = rawArguments != null && rawArguments.isObject()
                ? rawArguments : objectMapper.createObjectNode();

        if (DIRECT_READ_TOOLS.contains(toolName)) {
            return registry.invoke(toolName, new AgentToolInvocationRequest(ownerId, null, arguments));
        }

        if (!DIRECT_CREATE_TOOLS.contains(toolName)) {
            throw new IllegalArgumentException("不支持直通调用该工具: " + toolName);
        }

        String idempotencyKey = "m5-create:" + toolName + ":" + UUID.randomUUID();
        Object resultObj = executeCreateTool(ownerId, toolName, arguments, idempotencyKey);
        String summary = buildCreateSummary(toolName, arguments);
        recordDirectCreateAudit(ownerId, toolName, idempotencyKey, summary);
        JsonNode data = objectMapper.valueToTree(resultObj);
        return new AgentToolInvocationResponse(toolName, 1, data, false, null);
    }

    /**
     * 为「改（UPDATE）」与「删（DELETE）」生成通俗化（说人话）预览卡片。
     */
    @Transactional
    public ObjectNode previewGovernedAction(
            String ownerId,
            String toolName,
            String idempotencyKey,
            JsonNode rawArguments
    ) {
        if (!isGovernedTool(toolName)) {
            throw new IllegalArgumentException("该工具不属于需要审批的修改/删除操作: " + toolName);
        }
        JsonNode arguments = rawArguments != null && rawArguments.isObject()
                ? rawArguments : objectMapper.createObjectNode();

        AgentToolActionEntity existing = actionRepository
                .findByOwnerIdAndIdempotencyKey(ownerId, idempotencyKey)
                .orElse(null);
        if (existing != null) {
            if (!existing.getToolName().equals(toolName)) {
                throw new ConflictException("幂等键已被其他操作占用");
            }
            return toHumanActionNode(existing);
        }

        HumanPreviewSpec spec = buildHumanPreview(ownerId, toolName, arguments);
        Instant now = Instant.now();

        AgentExecutionEntity execution = governanceService.createExecution(new CreateAgentExecutionRequest(
                ownerId,
                "crud-action:" + idempotencyKey,
                spec.executionType(),
                TriggerType.USER_REQUEST,
                RiskLevel.HIGH,
                spec.scope(),
                spec.summary()
        ));

        ObjectNode storedArgs = spec.normalizedArguments().deepCopy();
        ObjectNode displayMeta = storedArgs.putObject("_display");
        displayMeta.put("actionKind", spec.actionKind());
        displayMeta.put("cardTitle", spec.cardTitle());
        displayMeta.put("targetTitle", spec.targetTitle());
        displayMeta.put("summary", spec.summary());
        displayMeta.put("confirmText", "DELETE".equals(spec.actionKind()) ? "确认删除" : "确认修改");
        displayMeta.put("rejectText", "取消");
        ArrayNode changesArray = displayMeta.putArray("displayChanges");
        for (DisplayChange change : spec.displayChanges()) {
            ObjectNode row = changesArray.addObject();
            row.put("label", change.label());
            if (change.before() != null && !change.before().isBlank()) {
                row.put("before", change.before());
            }
            row.put("after", change.after());
        }

        AgentToolActionEntity action = actionRepository.save(new AgentToolActionEntity(
                UUID.randomUUID().toString(),
                ownerId,
                execution.getId(),
                idempotencyKey,
                toolName,
                1,
                AgentToolRiskLevel.HIGH,
                AgentToolActionStatus.WAITING_CONFIRMATION,
                spec.summary(),
                objectMapper.writeValueAsString(storedArgs),
                now.plus(CONFIRMATION_TTL),
                now
        ));

        notificationService.create(new CreateNotificationRequest(
                ownerId,
                NotificationType.AGENT_ACTION_READY,
                spec.cardTitle() + "等待确认",
                spec.summary()
        ));

        return toHumanActionNode(action);
    }

    @Transactional(readOnly = true)
    public ObjectNode getGovernedAction(String ownerId, String actionId) {
        AgentToolActionEntity action = actionRepository.findByIdAndOwnerId(actionId, ownerId)
                .orElseThrow(() -> new ResourceNotFoundException("待确认操作不存在"));
        return toHumanActionNode(action);
    }

    @Transactional
    public ObjectNode confirmGovernedAction(String ownerId, String actionId) {
        AgentToolActionEntity action = actionRepository.findOwnedForUpdate(actionId, ownerId)
                .orElseThrow(() -> new ResourceNotFoundException("待确认操作不存在"));
        if (action.getStatus() == AgentToolActionStatus.SUCCEEDED
                || action.getStatus() == AgentToolActionStatus.FAILED) {
            return toHumanActionNode(action);
        }
        if (action.getStatus() != AgentToolActionStatus.WAITING_CONFIRMATION
                && action.getStatus() != AgentToolActionStatus.WAITING_AUTHORIZATION) {
            throw new ConflictException("当前操作状态不支持确认");
        }
        Instant now = Instant.now();
        if (now.isAfter(action.getExpiresAt())) {
            throw new ConflictException("该确认卡片已过期，请让助手重新发起");
        }

        governanceService.confirm(ownerId, action.getExecutionId());
        action.startAttempt(UUID.randomUUID().toString(), now.plus(Duration.ofMinutes(5)), now);
        governanceService.update(action.getExecutionId(), new UpdateAgentExecutionRequest(
                ExecutionStatus.RUNNING, null, null, null, null, null, null, null));

        JsonNode storedArgs = objectMapper.readTree(action.getArgumentsJson());
        try {
            Object resultObj = executeGovernedTool(
                    ownerId,
                    action.getToolName(),
                    storedArgs,
                    action.getIdempotencyKey()
            );
            String resultJson = objectMapper.writeValueAsString(resultObj);
            action.succeed(resultJson, Instant.now());
            actionRepository.save(action);
            governanceService.update(action.getExecutionId(), new UpdateAgentExecutionRequest(
                    ExecutionStatus.SUCCEEDED, action.getSummary(), null, null, null, null, null, null));
            notificationService.create(new CreateNotificationRequest(
                    ownerId,
                    NotificationType.AGENT_ACTION_COMPLETED,
                    "操作已生效",
                    action.getSummary()
            ));
        } catch (RuntimeException exc) {
            String message = exc.getMessage() != null && !exc.getMessage().isBlank()
                    ? exc.getMessage() : "操作执行失败";
            action.fail(message, Instant.now());
            actionRepository.save(action);
            governanceService.update(action.getExecutionId(), new UpdateAgentExecutionRequest(
                    ExecutionStatus.FAILED, null, message, null, null, null, null, null));
        }
        return toHumanActionNode(action);
    }

    @Transactional
    public ObjectNode rejectGovernedAction(String ownerId, String actionId) {
        AgentToolActionEntity action = actionRepository.findOwnedForUpdate(actionId, ownerId)
                .orElseThrow(() -> new ResourceNotFoundException("待确认操作不存在"));
        if (action.getStatus() == AgentToolActionStatus.REJECTED) {
            return toHumanActionNode(action);
        }
        if (action.getStatus() != AgentToolActionStatus.WAITING_CONFIRMATION
                && action.getStatus() != AgentToolActionStatus.WAITING_AUTHORIZATION) {
            throw new ConflictException("当前操作状态不能取消");
        }
        governanceService.reject(ownerId, action.getExecutionId());
        action.reject(Instant.now());
        actionRepository.save(action);
        return toHumanActionNode(action);
    }

    // =========================================================================
    // 「增（CREATE）」直通执行器
    // =========================================================================

    private Object executeCreateTool(
            String ownerId,
            String toolName,
            JsonNode args,
            String idempotencyKey
    ) {
        return switch (toolName) {
            case "learning.goal.create" -> {
                String title = requireText(args, "title");
                LocalDate targetDate = args.hasNonNull("targetDate")
                        ? LocalDate.parse(args.get("targetDate").asText())
                        : LocalDate.now().plusMonths(1);
                if (!targetDate.isAfter(LocalDate.now())) {
                    targetDate = LocalDate.now().plusDays(7);
                }
                int weeklyHours = args.hasNonNull("weeklyStudyHours")
                        ? Math.max(1, Math.min(40, args.get("weeklyStudyHours").asInt(8)))
                        : 8;
                yield LearningGoalResponse.from(goalService.create(ownerId, title, targetDate, weeklyHours));
            }
            case "learning.plan.create" -> {
                String goalId = optionalText(args, "goalId");
                if (goalId == null || goalId.isBlank()) {
                    List<LearningGoal> goals = goalService.list(ownerId);
                    if (goals.isEmpty()) {
                        LearningGoal defaultGoal = goalService.create(
                                ownerId,
                                requireText(args, "title") + "关联目标",
                                LocalDate.now().plusMonths(1),
                                8
                        );
                        goalId = defaultGoal.id().toString();
                    } else {
                        goalId = goals.get(0).id().toString();
                    }
                }
                String title = requireText(args, "title");
                LocalDate startDate = args.hasNonNull("startDate")
                        ? LocalDate.parse(args.get("startDate").asText())
                        : LocalDate.now();
                LocalDate endDate = args.hasNonNull("endDate")
                        ? LocalDate.parse(args.get("endDate").asText())
                        : startDate.plusDays(14);
                if (endDate.isBefore(startDate)) {
                    endDate = startDate.plusDays(7);
                }
                LearningPlanEntity plan = planService.create(
                        ownerId,
                        new CreateLearningPlanRequest(goalId, title, startDate, endDate)
                );
                boolean autoConfirm = !args.has("autoConfirm") || args.get("autoConfirm").asBoolean(true);
                if (autoConfirm && plan.getStatus() == LearningPlanStatus.DRAFT) {
                    plan = planService.confirm(ownerId, plan.getId());
                }
                yield LearningPlanResponse.from(plan);
            }
            case "learning.plan.confirm" -> {
                String planId = requireText(args, "planId");
                LearningPlanEntity plan = planService.requireOwnedPlan(ownerId, planId);
                if (plan.getStatus() == LearningPlanStatus.DRAFT) {
                    plan = planService.confirm(ownerId, planId);
                }
                yield LearningPlanResponse.from(plan);
            }
            case "learning.task.create" -> {
                String planId = optionalText(args, "planId");
                if (planId == null || planId.isBlank()) {
                    planId = ensureConfirmedPlanId(ownerId);
                } else {
                    LearningPlanEntity plan = planService.requireOwnedPlan(ownerId, planId);
                    if (plan.getStatus() == LearningPlanStatus.DRAFT) {
                        planService.confirm(ownerId, planId);
                    }
                }
                String title = requireText(args, "title");
                LocalDate scheduledDate = args.hasNonNull("scheduledDate")
                        ? LocalDate.parse(args.get("scheduledDate").asText())
                        : LocalDate.now();
                int estimatedMinutes = args.hasNonNull("estimatedMinutes")
                        ? Math.max(5, Math.min(480, args.get("estimatedMinutes").asInt(30)))
                        : 30;
                LearningTaskEntity created = taskService.create(
                        ownerId,
                        planId,
                        new CreateLearningTaskRequest(title, scheduledDate, estimatedMinutes)
                );
                String kp = optionalText(args, "knowledgePoint");
                if (kp != null && !kp.isBlank()) {
                    created = taskService.updateDetails(ownerId, created.getId(), null, null, null, kp);
                }
                yield LearningTaskResponse.from(created);
            }
            case "roadmap.enroll" -> {
                String roadmapCode = args.hasNonNull("roadmapCode")
                        ? args.get("roadmapCode").asText() : "studypilot-java-ai";
                int templateVersion = args.hasNonNull("templateVersion")
                        ? args.get("templateVersion").asInt(2) : 2;
                yield roadmapEnrollmentService.enroll(ownerId, roadmapCode, templateVersion);
            }
            case "assessment.node_quiz.generate", "assessment.node_quiz.retry" -> {
                String nodeId = requireText(args, "nodeId");
                yield roadmapLoopService.retryQuiz(ownerId, nodeId, new RetryRoadmapQuizRequest(idempotencyKey));
            }
            case "assessment.task_quiz.generate" -> {
                String taskId = requireText(args, "taskId");
                ObjectNode body = objectMapper.createObjectNode();
                body.put("taskId", taskId);
                body.put("webSearch", args.hasNonNull("webSearch") ? args.get("webSearch").asText() : "DISABLED");
                yield agentGatewayService.generateQuiz(body, ownerId).body();
            }
            case "assessment.wrong_question_review.create" -> {
                String chapterKey = optionalText(args, "chapterKey");
                yield wrongQuestionReviewService.create(
                        ownerId,
                        new CreateWrongQuestionReviewRequest(chapterKey, idempotencyKey)
                );
            }
            case "materials.text.import" -> {
                String title = requireText(args, "title");
                String content = requireText(args, "content");
                MaterialCategory category = parseMaterialCategory(optionalText(args, "category"));
                PrivacyLevel privacy = parsePrivacyLevel(optionalText(args, "privacyLevel"));
                yield MaterialResponse.from(materialService.createText(
                        ownerId,
                        new CreateTextMaterialRequest(title, content, category, privacy)
                ));
            }
            case "materials.web.import" -> {
                String title = requireText(args, "title");
                String url = args.hasNonNull("sourceUrl")
                        ? args.get("sourceUrl").asText()
                        : requireText(args, "url");
                MaterialCategory category = parseMaterialCategory(optionalText(args, "category"));
                PrivacyLevel privacy = parsePrivacyLevel(optionalText(args, "privacyLevel"));
                yield MaterialResponse.from(materialService.createWeb(
                        ownerId,
                        new CreateWebMaterialRequest(title, url, category, privacy)
                ));
            }
            case "workspaces.register" -> {
                String name = requireText(args, "name");
                String rootPath = requireText(args, "rootPath");
                yield workspaceService.createWorkspace(ownerId, new CreateProjectWorkspaceRequest(name, rootPath));
            }
            case "notifications.mark_read" -> {
                String notificationId = requireText(args, "notificationId");
                if ("ALL".equalsIgnoreCase(notificationId)) {
                    var marked = notificationService.list(ownerId).stream()
                            .map(n -> NotificationResponse.from(notificationService.markRead(ownerId, n.getId())))
                            .toList();
                    yield Map.of("markedCount", marked.size(), "items", marked);
                }
                yield NotificationResponse.from(notificationService.markRead(ownerId, notificationId));
            }
            case "automation.rule.create" -> {
                AutomationRuleType type = AutomationRuleType.valueOf(requireText(args, "type"));
                boolean enabled = !args.has("enabled") || args.get("enabled").asBoolean(true);
                String timezone = args.hasNonNull("timezone") ? args.get("timezone").asText() : "Asia/Shanghai";
                LocalTime localTime = args.hasNonNull("localTime")
                        ? LocalTime.parse(args.get("localTime").asText())
                        : LocalTime.of(20, 0);
                yield AutomationRuleResponse.from(automationService.create(
                        ownerId,
                        new CreateAutomationRuleRequest(type, timezone, localTime, enabled)
                ));
            }
            default -> throw new IllegalArgumentException("未知的创建工具: " + toolName);
        };
    }

    private String ensureConfirmedPlanId(String ownerId) {
        List<LearningPlanEntity> plans = planService.list(ownerId);
        for (LearningPlanEntity plan : plans) {
            if (plan.getStatus() == LearningPlanStatus.CONFIRMED) {
                return plan.getId();
            }
        }
        if (!plans.isEmpty()) {
            return planService.confirm(ownerId, plans.get(0).getId()).getId();
        }
        List<LearningGoal> goals = goalService.list(ownerId);
        String goalId = goals.isEmpty()
                ? goalService.create(ownerId, "默认学习目标", LocalDate.now().plusMonths(2), 8).id().toString()
                : goals.get(0).id().toString();
        LearningPlanEntity draft = planService.create(
                ownerId,
                new CreateLearningPlanRequest(goalId, "默认学习计划", LocalDate.now(), LocalDate.now().plusMonths(1))
        );
        return planService.confirm(ownerId, draft.getId()).getId();
    }

    // =========================================================================
    // 「改（UPDATE）」与「删（DELETE）」人话预览生成器
    // =========================================================================

    private HumanPreviewSpec buildHumanPreview(String ownerId, String toolName, JsonNode args) {
        ObjectNode normalized = args.isObject() ? (ObjectNode) args.deepCopy() : objectMapper.createObjectNode();
        List<DisplayChange> changes = new ArrayList<>();

        return switch (toolName) {
            case "learning.goal.update" -> {
                String goalId = requireText(args, "goalId");
                LearningGoal existing = goalService.get(ownerId, goalId);
                String newTitle = optionalText(args, "title");
                LocalDate newDate = optionalDate(args, "targetDate");
                Integer newHours = optionalInt(args, "weeklyStudyHours");
                if (newTitle != null && !newTitle.equals(existing.title())) {
                    changes.add(new DisplayChange("目标名称", existing.title(), newTitle));
                }
                if (newDate != null && !newDate.equals(existing.targetDate())) {
                    changes.add(new DisplayChange("目标完成日期", existing.targetDate().toString(), newDate.toString()));
                }
                if (newHours != null && newHours != existing.weeklyStudyHours()) {
                    changes.add(new DisplayChange("每周学习时长", existing.weeklyStudyHours() + " 小时", newHours + " 小时"));
                }
                if (changes.isEmpty()) {
                    changes.add(new DisplayChange("学习目标", existing.title(), "保持当前设置并保存"));
                }
                String summary = "修改学习目标《" + existing.title() + "》";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改学习目标", existing.title(), summary, changes,
                        normalized, ExecutionType.LEARNING_GOAL_CHANGE, AgentScope.LEARNING_MANAGEMENT
                );
            }
            case "learning.goal.delete" -> {
                String goalId = requireText(args, "goalId");
                LearningGoal existing = goalService.get(ownerId, goalId);
                changes.add(new DisplayChange("目标名称", existing.title(), "将被永久移除"));
                changes.add(new DisplayChange("原定完成日期", existing.targetDate().toString(), "—"));
                String summary = "删除学习目标《" + existing.title() + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "删除学习目标", existing.title(), summary, changes,
                        normalized, ExecutionType.LEARNING_GOAL_CHANGE, AgentScope.LEARNING_MANAGEMENT
                );
            }
            case "learning.plan.update" -> {
                String planId = requireText(args, "planId");
                LearningPlanEntity existing = planService.requireOwnedPlan(ownerId, planId);
                String newTitle = optionalText(args, "title");
                LocalDate newStart = optionalDate(args, "startDate");
                LocalDate newEnd = optionalDate(args, "endDate");
                if (newTitle != null && !newTitle.equals(existing.getTitle())) {
                    changes.add(new DisplayChange("计划名称", existing.getTitle(), newTitle));
                }
                if (newStart != null && !newStart.equals(existing.getStartDate())) {
                    changes.add(new DisplayChange("开始日期", existing.getStartDate().toString(), newStart.toString()));
                }
                if (newEnd != null && !newEnd.equals(existing.getEndDate())) {
                    changes.add(new DisplayChange("结束日期", existing.getEndDate().toString(), newEnd.toString()));
                }
                if (changes.isEmpty()) {
                    changes.add(new DisplayChange("学习计划", existing.getTitle(), "更新计划信息"));
                }
                String summary = "修改学习计划《" + existing.getTitle() + "》";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改学习计划", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.PLAN_ADJUSTMENT, AgentScope.LEARNING_MANAGEMENT
                );
            }
            case "learning.plan.delete" -> {
                String planId = requireText(args, "planId");
                LearningPlanEntity existing = planService.requireOwnedPlan(ownerId, planId);
                changes.add(new DisplayChange("计划名称", existing.getTitle(), "将被永久移除"));
                changes.add(new DisplayChange("起止日期", existing.getStartDate() + " 至 " + existing.getEndDate(), "—"));
                String summary = "删除学习计划《" + existing.getTitle() + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "删除学习计划", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.PLAN_ADJUSTMENT, AgentScope.LEARNING_MANAGEMENT
                );
            }
            case "learning.task.update" -> {
                String taskId = requireText(args, "taskId");
                LearningTaskEntity existing = taskService.get(ownerId, taskId);
                if (!normalized.hasNonNull("expectedVersion")) {
                    normalized.put("expectedVersion", existing.getVersion());
                }
                String statusRaw = optionalText(args, "status");
                String newTitle = optionalText(args, "title");
                LocalDate newDate = optionalDate(args, "scheduledDate");
                Integer newEst = optionalInt(args, "estimatedMinutes");
                Integer actualMin = optionalInt(args, "actualMinutes");
                String newKp = optionalText(args, "knowledgePoint");
                String reason = optionalText(args, "reason");

                if (statusRaw != null) {
                    LearningTaskStatus targetStatus = LearningTaskStatus.valueOf(statusRaw);
                    changes.add(new DisplayChange(
                            "任务状态",
                            translateTaskStatus(existing.getStatus()),
                            translateTaskStatus(targetStatus)
                    ));
                }
                if (newTitle != null && !newTitle.equals(existing.getTitle())) {
                    changes.add(new DisplayChange("任务名称", existing.getTitle(), newTitle));
                }
                if (newDate != null && !newDate.equals(existing.getScheduledDate())) {
                    changes.add(new DisplayChange("计划日期", existing.getScheduledDate().toString(), newDate.toString()));
                }
                if (newEst != null && newEst != existing.getEstimatedMinutes()) {
                    changes.add(new DisplayChange("预估时长", existing.getEstimatedMinutes() + " 分钟", newEst + " 分钟"));
                }
                if (actualMin != null) {
                    changes.add(new DisplayChange("实际用时", existing.getActualMinutes() == null ? "未记录" : existing.getActualMinutes() + " 分钟", actualMin + " 分钟"));
                }
                if (newKp != null && !newKp.equals(existing.getKnowledgePoint())) {
                    changes.add(new DisplayChange("关联知识点", existing.getKnowledgePoint() == null ? "无" : existing.getKnowledgePoint(), newKp));
                }
                if (reason != null && !reason.isBlank()) {
                    changes.add(new DisplayChange("备注说明", null, reason));
                }

                String summary = buildHumanTaskUpdateSummary(existing, statusRaw, newTitle, newDate, actualMin);
                yield new HumanPreviewSpec(
                        "UPDATE", "修改学习任务", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.TASK_STATUS_CHANGE, AgentScope.TASK_MANAGEMENT
                );
            }
            case "learning.task.delete" -> {
                String taskId = requireText(args, "taskId");
                LearningTaskEntity existing = taskService.get(ownerId, taskId);
                changes.add(new DisplayChange("任务名称", existing.getTitle(), "将被永久移除"));
                changes.add(new DisplayChange("计划日期", existing.getScheduledDate().toString(), "—"));
                changes.add(new DisplayChange("当前状态", translateTaskStatus(existing.getStatus()), "—"));
                String summary = "删除学习任务《" + existing.getTitle() + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "删除学习任务", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.TASK_STATUS_CHANGE, AgentScope.TASK_MANAGEMENT
                );
            }
            case "roadmap.upgrade" -> {
                String upgradeId = requireText(args, "upgradeId");
                changes.add(new DisplayChange("升级内容", "当前学习路线", "升级到最新路线版本（保留已学进度）"));
                String summary = "将当前学习路线升级到最新版本";
                yield new HumanPreviewSpec(
                        "UPDATE", "升级学习路线", "当前学习路线（" + upgradeId + "）", summary, changes,
                        normalized, ExecutionType.ROADMAP_CHANGE, AgentScope.ROADMAP_MANAGEMENT
                );
            }
            case "schedule.refresh" -> {
                LocalDate from = args.hasNonNull("from") ? LocalDate.parse(args.get("from").asText()) : LocalDate.now();
                LocalDate to = args.hasNonNull("to") ? LocalDate.parse(args.get("to").asText()) : from.plusDays(6);
                normalized.put("from", from.toString());
                normalized.put("to", to.toString());
                changes.add(new DisplayChange("重排日期范围", "原日程安排", from + " 至 " + to));
                String summary = "重新编排 " + from + " 至 " + to + " 的学习路线日程";
                yield new HumanPreviewSpec(
                        "UPDATE", "重排学习日程", from + " 至 " + to + " 日程", summary, changes,
                        normalized, ExecutionType.PLAN_ADJUSTMENT, AgentScope.SMALL_PLAN_ADJUSTMENT
                );
            }
            case "materials.update" -> {
                String materialId = requireText(args, "materialId");
                MaterialEntity existing = materialService.get(ownerId, materialId);
                String newTitle = optionalText(args, "title");
                String newCat = optionalText(args, "category");
                String newPriv = optionalText(args, "privacyLevel");
                if (newTitle != null && !newTitle.equals(existing.getTitle())) {
                    changes.add(new DisplayChange("资料标题", existing.getTitle(), newTitle));
                }
                if (newCat != null) {
                    MaterialCategory cat = parseMaterialCategory(newCat);
                    changes.add(new DisplayChange("资料分类", translateMaterialCategory(existing.getCategory()), translateMaterialCategory(cat)));
                }
                if (newPriv != null) {
                    PrivacyLevel priv = parsePrivacyLevel(newPriv);
                    changes.add(new DisplayChange("隐私级别", translatePrivacyLevel(existing.getPrivacyLevel()), translatePrivacyLevel(priv)));
                }
                if (changes.isEmpty()) {
                    changes.add(new DisplayChange("学习资料", existing.getTitle(), "保存最新设置"));
                }
                String summary = "修改学习资料《" + existing.getTitle() + "》的信息";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改学习资料", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.MATERIAL_PROCESSING, AgentScope.MATERIAL_PROCESSING
                );
            }
            case "materials.delete" -> {
                String materialId = requireText(args, "materialId");
                MaterialEntity existing = materialService.get(ownerId, materialId);
                changes.add(new DisplayChange("资料标题", existing.getTitle(), "将被永久移除"));
                changes.add(new DisplayChange("资料分类", translateMaterialCategory(existing.getCategory()), "—"));
                String summary = "删除学习资料《" + existing.getTitle() + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "删除学习资料", existing.getTitle(), summary, changes,
                        normalized, ExecutionType.MATERIAL_PROCESSING, AgentScope.MATERIAL_PROCESSING
                );
            }
            case "assessment.wrong_question.delete" -> {
                String wrongQuestionId = requireText(args, "wrongQuestionId");
                WrongQuestionResponse existing = wrongQuestionService.get(ownerId, wrongQuestionId);
                String title = existing.knowledgePoint() != null && !existing.knowledgePoint().isBlank()
                        ? existing.knowledgePoint() : existing.chapterTitle();
                changes.add(new DisplayChange("所属章节/知识点", title, "从错题集中移除"));
                changes.add(new DisplayChange("题目摘要", truncateText(existing.questionText(), 40), "—"));
                String summary = "从错题集中移除《" + title + "》相关错题";
                yield new HumanPreviewSpec(
                        "DELETE", "移除错题记录", title, summary, changes,
                        normalized, ExecutionType.QUIZ_GENERATION, AgentScope.QUIZ_GENERATION
                );
            }
            case "settings.learning.update" -> {
                UserSettingsSnapshot current = loadSettingsOrDefault(ownerId);
                Integer newDaily = optionalInt(args, "dailyStudyLimitMinutes");
                String newTz = optionalText(args, "timeZone");
                String newWeekend = optionalText(args, "weekendPreference");
                String newPrivacy = optionalText(args, "defaultPrivacyLevel");

                if (newDaily != null && newDaily != current.dailyStudyLimitMinutes()) {
                    changes.add(new DisplayChange("每日学习时长上限", current.dailyStudyLimitMinutes() + " 分钟", newDaily + " 分钟"));
                }
                if (newWeekend != null) {
                    WeekendPreference wp = WeekendPreference.valueOf(newWeekend);
                    changes.add(new DisplayChange("周末学习安排", translateWeekend(current.weekendPreference()), translateWeekend(wp)));
                }
                if (newPrivacy != null) {
                    PrivacyLevel pl = parsePrivacyLevel(newPrivacy);
                    changes.add(new DisplayChange("默认资料隐私级别", translatePrivacyLevel(current.defaultPrivacyLevel()), translatePrivacyLevel(pl)));
                }
                if (newTz != null && !newTz.equals(current.timeZone())) {
                    changes.add(new DisplayChange("所在时区", current.timeZone(), newTz));
                }
                if (changes.isEmpty()) {
                    changes.add(new DisplayChange("每日学习时长上限", current.dailyStudyLimitMinutes() + " 分钟",
                            (newDaily != null ? newDaily : current.dailyStudyLimitMinutes()) + " 分钟"));
                }
                String summary = newDaily != null
                        ? "将每日学习时长调整为 " + newDaily + " 分钟"
                        : "更新个人学习偏好设置";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改学习偏好设置", "个人学习偏好", summary, changes,
                        normalized, ExecutionType.USER_SETTINGS_CHANGE, AgentScope.SETTINGS_MANAGEMENT
                );
            }
            case "automation.rule.update" -> {
                String ruleId = requireText(args, "ruleId");
                AssistantAutomationRuleEntity existing = automationService.get(ownerId, ruleId);
                String ruleLabel = translateAutomationType(existing.getType());
                if (args.hasNonNull("enabled")) {
                    boolean en = args.get("enabled").asBoolean();
                    changes.add(new DisplayChange(
                            "规则状态",
                            existing.getStatus() == AutomationRuleStatus.ACTIVE ? "已启用" : "已暂停",
                            en ? "已启用" : "已暂停"
                    ));
                }
                String newTime = optionalText(args, "localTime");
                if (newTime != null) {
                    changes.add(new DisplayChange("执行时间", existing.getLocalTime().toString(), newTime));
                }
                String summary = "修改自动化规则《" + ruleLabel + "》";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改自动化规则", ruleLabel, summary, changes,
                        normalized, ExecutionType.USER_SETTINGS_CHANGE, AgentScope.SETTINGS_MANAGEMENT
                );
            }
            case "automation.rule.delete" -> {
                String ruleId = requireText(args, "ruleId");
                AssistantAutomationRuleEntity existing = automationService.get(ownerId, ruleId);
                String ruleLabel = translateAutomationType(existing.getType());
                changes.add(new DisplayChange("自动化规则", ruleLabel, "将被永久移除"));
                changes.add(new DisplayChange("原定执行时间", existing.getLocalTime().toString(), "—"));
                String summary = "删除自动化规则《" + ruleLabel + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "删除自动化规则", ruleLabel, summary, changes,
                        normalized, ExecutionType.USER_SETTINGS_CHANGE, AgentScope.SETTINGS_MANAGEMENT
                );
            }
            case "automation.settings.update" -> {
                AssistantAutomationSettingsEntity existing = automationService.settings(ownerId);
                boolean paused = args.path("paused").asBoolean(false);
                changes.add(new DisplayChange(
                        "全局主动自动化",
                        existing.isPaused() ? "已暂停" : "运行中",
                        paused ? "已暂停" : "运行中"
                ));
                String summary = paused ? "暂停全局主动学习自动化任务" : "开启全局主动学习自动化任务";
                yield new HumanPreviewSpec(
                        "UPDATE", "修改自动化总开关", "全局主动自动化", summary, changes,
                        normalized, ExecutionType.USER_SETTINGS_CHANGE, AgentScope.SETTINGS_MANAGEMENT
                );
            }
            case "workspaces.delete" -> {
                String workspaceId = requireText(args, "workspaceId");
                ProjectWorkspaceResponse existing = workspaceService.getWorkspace(ownerId, workspaceId);
                changes.add(new DisplayChange("工作区名称", existing.name(), "解除绑定并移除"));
                changes.add(new DisplayChange("本地路径", existing.rootPath(), "（磁盘原文件不受影响）"));
                String summary = "移除代码工作区《" + existing.name() + "》";
                yield new HumanPreviewSpec(
                        "DELETE", "移除代码工作区", existing.name(), summary, changes,
                        normalized, ExecutionType.WORKSPACE_REGISTRATION, AgentScope.WORKSPACE_MANAGEMENT
                );
            }
            default -> throw new IllegalArgumentException("不支持生成预览的工具: " + toolName);
        };
    }

    // =========================================================================
    // 「改（UPDATE）」与「删（DELETE）」确认后真实执行器
    // =========================================================================

    private Object executeGovernedTool(
            String ownerId,
            String toolName,
            JsonNode args,
            String idempotencyKey
    ) {
        return switch (toolName) {
            case "learning.goal.update" -> {
                String goalId = requireText(args, "goalId");
                yield LearningGoalResponse.from(goalService.updatePartial(
                        ownerId,
                        goalId,
                        optionalText(args, "title"),
                        optionalDate(args, "targetDate"),
                        optionalInt(args, "weeklyStudyHours")
                ));
            }
            case "learning.goal.delete" -> {
                String goalId = requireText(args, "goalId");
                LearningGoal existing = goalService.get(ownerId, goalId);
                goalService.delete(ownerId, goalId);
                yield Map.of("id", goalId, "title", existing.title(), "deleted", true);
            }
            case "learning.plan.update" -> {
                String planId = requireText(args, "planId");
                yield LearningPlanResponse.from(planService.update(
                        ownerId,
                        planId,
                        optionalText(args, "title"),
                        optionalDate(args, "startDate"),
                        optionalDate(args, "endDate")
                ));
            }
            case "learning.plan.delete" -> {
                String planId = requireText(args, "planId");
                LearningPlanEntity existing = planService.requireOwnedPlan(ownerId, planId);
                planService.delete(ownerId, planId);
                yield Map.of("id", planId, "title", existing.getTitle(), "deleted", true);
            }
            case "learning.task.update" -> {
                String taskId = requireText(args, "taskId");
                LearningTaskEntity task = taskService.get(ownerId, taskId);
                String newTitle = optionalText(args, "title");
                LocalDate newDate = optionalDate(args, "scheduledDate");
                Integer newEst = optionalInt(args, "estimatedMinutes");
                String newKp = optionalText(args, "knowledgePoint");
                String statusRaw = optionalText(args, "status");

                if (newTitle != null || newEst != null || newKp != null
                        || (newDate != null && (statusRaw == null || !"DEFERRED".equals(statusRaw)))) {
                    task = taskService.updateDetails(
                            ownerId, taskId, newTitle,
                            (statusRaw != null && "DEFERRED".equals(statusRaw)) ? null : newDate,
                            newEst, newKp
                    );
                }
                if (statusRaw != null) {
                    LearningTaskStatus targetStatus = LearningTaskStatus.valueOf(statusRaw);
                    LocalDate deferDate = targetStatus == LearningTaskStatus.DEFERRED
                            ? (newDate != null ? newDate : LocalDate.now().plusDays(1))
                            : null;
                    String reason = optionalText(args, "reason");
                    if ((targetStatus == LearningTaskStatus.DEFERRED || targetStatus == LearningTaskStatus.SKIPPED)
                            && (reason == null || reason.isBlank())) {
                        reason = "用户通过智能助手确认调整";
                    }
                    task = taskService.changeStatusIdempotently(
                            taskId,
                            new InternalChangeTaskStatusRequest(
                                    ownerId,
                                    idempotencyKey,
                                    task.getVersion(),
                                    targetStatus,
                                    deferDate,
                                    reason,
                                    optionalInt(args, "actualMinutes")
                            )
                    );
                }
                yield LearningTaskResponse.from(task);
            }
            case "learning.task.delete" -> {
                String taskId = requireText(args, "taskId");
                LearningTaskEntity existing = taskService.get(ownerId, taskId);
                taskService.delete(ownerId, taskId);
                yield Map.of("id", taskId, "title", existing.getTitle(), "deleted", true);
            }
            case "roadmap.upgrade" -> {
                String upgradeId = requireText(args, "upgradeId");
                yield roadmapUpgradeService.confirm(ownerId, upgradeId);
            }
            case "schedule.refresh" -> {
                LocalDate from = args.hasNonNull("from") ? LocalDate.parse(args.get("from").asText()) : LocalDate.now();
                LocalDate to = args.hasNonNull("to") ? LocalDate.parse(args.get("to").asText()) : from.plusDays(6);
                yield roadmapScheduleService.refresh(ownerId, from, to);
            }
            case "materials.update" -> {
                String materialId = requireText(args, "materialId");
                String title = optionalText(args, "title");
                MaterialCategory cat = args.hasNonNull("category")
                        ? parseMaterialCategory(args.get("category").asText()) : null;
                PrivacyLevel priv = args.hasNonNull("privacyLevel")
                        ? parsePrivacyLevel(args.get("privacyLevel").asText()) : null;
                yield MaterialResponse.from(materialService.updateMetadata(ownerId, materialId, title, cat, priv));
            }
            case "materials.delete" -> {
                String materialId = requireText(args, "materialId");
                MaterialEntity existing = materialService.get(ownerId, materialId);
                materialService.delete(ownerId, materialId);
                yield Map.of("id", materialId, "title", existing.getTitle(), "deleted", true);
            }
            case "assessment.wrong_question.delete" -> {
                String wrongQuestionId = requireText(args, "wrongQuestionId");
                WrongQuestionResponse existing = wrongQuestionService.get(ownerId, wrongQuestionId);
                wrongQuestionService.delete(ownerId, wrongQuestionId);
                yield Map.of("id", wrongQuestionId, "title", existing.chapterTitle(), "deleted", true);
            }
            case "settings.learning.update" -> {
                UserSettingsSnapshot current = loadSettingsOrDefault(ownerId);
                String tz = args.hasNonNull("timeZone") ? args.get("timeZone").asText() : current.timeZone();
                int daily = args.hasNonNull("dailyStudyLimitMinutes")
                        ? Math.max(15, Math.min(720, args.get("dailyStudyLimitMinutes").asInt()))
                        : current.dailyStudyLimitMinutes();
                WeekendPreference wp = args.hasNonNull("weekendPreference")
                        ? WeekendPreference.valueOf(args.get("weekendPreference").asText())
                        : current.weekendPreference();
                PrivacyLevel pl = args.hasNonNull("defaultPrivacyLevel")
                        ? parsePrivacyLevel(args.get("defaultPrivacyLevel").asText())
                        : current.defaultPrivacyLevel();
                yield UserSettingsResponse.from(userSettingsService.save(
                        ownerId,
                        new UpdateUserSettingsRequest(tz, daily, wp, pl, current.slots())
                ));
            }
            case "automation.rule.update" -> {
                String ruleId = requireText(args, "ruleId");
                Boolean enabled = args.hasNonNull("enabled") ? args.get("enabled").asBoolean() : null;
                String tz = optionalText(args, "timezone");
                LocalTime lt = args.hasNonNull("localTime") ? LocalTime.parse(args.get("localTime").asText()) : null;
                yield AutomationRuleResponse.from(automationService.update(
                        ownerId, ruleId, new UpdateAutomationRuleRequest(enabled, tz, lt)
                ));
            }
            case "automation.rule.delete" -> {
                String ruleId = requireText(args, "ruleId");
                AssistantAutomationRuleEntity existing = automationService.get(ownerId, ruleId);
                automationService.delete(ownerId, ruleId);
                yield Map.of("id", ruleId, "title", translateAutomationType(existing.getType()), "deleted", true);
            }
            case "automation.settings.update" -> {
                boolean paused = args.path("paused").asBoolean(false);
                yield AutomationSettingsResponse.from(automationService.updateSettings(ownerId, paused));
            }
            case "workspaces.delete" -> {
                String workspaceId = requireText(args, "workspaceId");
                ProjectWorkspaceResponse existing = workspaceService.getWorkspace(ownerId, workspaceId);
                workspaceService.deleteWorkspace(ownerId, workspaceId);
                yield Map.of("id", workspaceId, "title", existing.name(), "deleted", true);
            }
            default -> throw new IllegalArgumentException("未知的审批执行工具: " + toolName);
        };
    }

    // =========================================================================
    // 辅助格式化与人话翻译
    // =========================================================================

    public ObjectNode toHumanActionNode(AgentToolActionEntity action) {
        ObjectNode out = objectMapper.createObjectNode();
        out.put("actionId", action.getId());
        out.put("executionId", action.getExecutionId());
        out.put("toolName", action.getToolName());
        out.put("toolVersion", action.getToolVersion());
        out.put("riskLevel", action.getRiskLevel().name());
        out.put("status", action.getStatus().name());
        out.put("summary", action.getSummary());
        out.put("expiresAt", action.getExpiresAt().toString());

        JsonNode storedArgs = objectMapper.readTree(action.getArgumentsJson());
        ObjectNode cleanArgs = objectMapper.createObjectNode();
        if (storedArgs.isObject()) {
            storedArgs.properties().forEach(entry -> {
                if (!"_display".equals(entry.getKey())) {
                    cleanArgs.set(entry.getKey(), entry.getValue());
                }
            });
        }
        out.set("arguments", cleanArgs);

        JsonNode display = storedArgs.path("_display");
        if (display.isObject()) {
            out.put("actionKind", display.path("actionKind").asText("UPDATE"));
            out.put("cardTitle", display.path("cardTitle").asText("操作确认"));
            out.put("targetTitle", display.path("targetTitle").asText(""));
            out.put("confirmText", display.path("confirmText").asText("确认修改"));
            out.put("rejectText", display.path("rejectText").asText("取消"));
            if (display.has("displayChanges")) {
                out.set("displayChanges", display.get("displayChanges"));
            }
        } else {
            boolean isDelete = action.getToolName().endsWith(".delete");
            out.put("actionKind", isDelete ? "DELETE" : "UPDATE");
            out.put("cardTitle", isDelete ? "删除确认" : "修改确认");
            out.put("confirmText", isDelete ? "确认删除" : "确认修改");
            out.put("rejectText", "取消");
        }

        if (action.getResultJson() != null) {
            out.set("result", objectMapper.readTree(action.getResultJson()));
        } else {
            out.putNull("result");
        }
        if (action.getErrorMessage() != null) {
            out.put("error", action.getErrorMessage());
        } else {
            out.putNull("error");
        }
        return out;
    }

    private void recordDirectCreateAudit(
            String ownerId,
            String toolName,
            String idempotencyKey,
            String summary
    ) {
        ExecutionType execType = switch (toolName) {
            case "learning.goal.create" -> ExecutionType.LEARNING_GOAL_CHANGE;
            case "learning.plan.create", "learning.plan.confirm" -> ExecutionType.PLAN_GENERATION;
            case "learning.task.create" -> ExecutionType.TASK_STATUS_CHANGE;
            case "roadmap.enroll" -> ExecutionType.ROADMAP_CHANGE;
            case "assessment.node_quiz.generate", "assessment.node_quiz.retry",
                 "assessment.task_quiz.generate", "assessment.wrong_question_review.create" ->
                    ExecutionType.QUIZ_GENERATION;
            case "materials.text.import", "materials.web.import" -> ExecutionType.MATERIAL_PROCESSING;
            case "workspaces.register" -> ExecutionType.WORKSPACE_REGISTRATION;
            case "notifications.mark_read" -> ExecutionType.NOTIFICATION_CHANGE;
            default -> ExecutionType.USER_SETTINGS_CHANGE;
        };
        AgentScope scope = switch (toolName) {
            case "learning.goal.create" -> AgentScope.LEARNING_MANAGEMENT;
            case "learning.plan.create", "learning.plan.confirm" -> AgentScope.PLAN_GENERATION;
            case "learning.task.create" -> AgentScope.TASK_MANAGEMENT;
            case "roadmap.enroll" -> AgentScope.ROADMAP_MANAGEMENT;
            case "assessment.node_quiz.generate", "assessment.node_quiz.retry",
                 "assessment.task_quiz.generate", "assessment.wrong_question_review.create" ->
                    AgentScope.QUIZ_GENERATION;
            case "materials.text.import", "materials.web.import" -> AgentScope.MATERIAL_PROCESSING;
            case "workspaces.register" -> AgentScope.WORKSPACE_MANAGEMENT;
            case "notifications.mark_read" -> AgentScope.NOTIFICATION_MANAGEMENT;
            default -> AgentScope.SETTINGS_MANAGEMENT;
        };
        AgentExecutionEntity exec = governanceService.createExecution(new CreateAgentExecutionRequest(
                ownerId,
                idempotencyKey,
                execType,
                TriggerType.USER_REQUEST,
                RiskLevel.LOW,
                scope,
                summary
        ));
        governanceService.update(exec.getId(), new UpdateAgentExecutionRequest(
                ExecutionStatus.SUCCEEDED, summary + "（免审批直接完成）", null, null, null, null, null, null
        ));
    }

    private String buildCreateSummary(String toolName, JsonNode args) {
        return switch (toolName) {
            case "learning.goal.create" -> "创建学习目标《" + args.path("title").asText("新目标") + "》";
            case "learning.plan.create" -> "创建学习计划《" + args.path("title").asText("新计划") + "》";
            case "learning.plan.confirm" -> "激活并确认学习计划";
            case "learning.task.create" -> "添加学习任务《" + args.path("title").asText("新任务") + "》";
            case "roadmap.enroll" -> "报名开启学习路线";
            case "assessment.node_quiz.generate", "assessment.node_quiz.retry" -> "生成路线节点测验";
            case "assessment.task_quiz.generate" -> "生成学习任务测验";
            case "assessment.wrong_question_review.create" -> "创建错题重做练习批次";
            case "materials.text.import" -> "导入文本学习资料《" + args.path("title").asText("新资料") + "》";
            case "materials.web.import" -> "导入网页学习资料《" + args.path("title").asText("新资料") + "》";
            case "workspaces.register" -> "注册代码工作区《" + args.path("name").asText("新工作区") + "》";
            case "notifications.mark_read" -> "将通知标记为已读";
            case "automation.rule.create" -> "创建自动化学习规则";
            default -> "执行新增操作 " + toolName;
        };
    }

    private String buildHumanTaskUpdateSummary(
            LearningTaskEntity task,
            String statusRaw,
            String newTitle,
            LocalDate newDate,
            Integer actualMinutes
    ) {
        String title = task.getTitle();
        if ("COMPLETED".equals(statusRaw)) {
            return actualMinutes != null
                    ? "把任务《" + title + "》标记为已完成（用时 " + actualMinutes + " 分钟）"
                    : "把任务《" + title + "》标记为已完成";
        }
        if ("DEFERRED".equals(statusRaw)) {
            return newDate != null
                    ? "把任务《" + title + "》延期到 " + newDate
                    : "把任务《" + title + "》延期";
        }
        if ("SKIPPED".equals(statusRaw)) {
            return "跳过学习任务《" + title + "》";
        }
        if (newTitle != null && !newTitle.equals(title)) {
            return "将学习任务《" + title + "》重命名为《" + newTitle + "》";
        }
        return "修改学习任务《" + title + "》";
    }

    private UserSettingsSnapshot loadSettingsOrDefault(String ownerId) {
        UserSettingsEntity entity = userSettingsService.findOptional(ownerId).orElse(null);
        if (entity != null) {
            List<AvailabilitySlotRequest> slots = entity.getWeeklyAvailability().stream()
                    .map(s -> new AvailabilitySlotRequest(s.getDayOfWeek(), s.getStartTime(), s.getEndTime()))
                    .toList();
            if (slots.isEmpty()) {
                slots = List.of(new AvailabilitySlotRequest(DayOfWeek.MONDAY, LocalTime.of(19, 0), LocalTime.of(21, 0)));
            }
            return new UserSettingsSnapshot(
                    entity.getTimeZone(),
                    entity.getDailyStudyLimitMinutes(),
                    entity.getWeekendPreference(),
                    entity.getDefaultPrivacyLevel(),
                    slots
            );
        }
        return new UserSettingsSnapshot(
                "Asia/Shanghai",
                60,
                WeekendPreference.SAME,
                PrivacyLevel.NORMAL,
                List.of(new AvailabilitySlotRequest(DayOfWeek.MONDAY, LocalTime.of(19, 0), LocalTime.of(21, 0)))
        );
    }

    private static String translateTaskStatus(LearningTaskStatus status) {
        return switch (status) {
            case TODO -> "待完成";
            case COMPLETED -> "已完成";
            case DEFERRED -> "已延期";
            case SKIPPED -> "已跳过";
        };
    }

    private static String translateMaterialCategory(MaterialCategory category) {
        return switch (category) {
            case SYLLABUS -> "课程大纲";
            case LEARNING_MATERIAL -> "学习资料";
            case PERSONAL_NOTE -> "个人笔记";
            case REFERENCE -> "参考文档";
        };
    }

    private static String translatePrivacyLevel(PrivacyLevel level) {
        return switch (level) {
            case NORMAL -> "普通（允许 AI 分析）";
            case SENSITIVE -> "敏感（脱敏处理）";
            case LOCAL_ONLY -> "仅本地（不发送给云端模型）";
        };
    }

    private static String translateWeekend(WeekendPreference wp) {
        return switch (wp) {
            case MORE -> "周末多学";
            case SAME -> "周末与平日相同";
            case LESS -> "周末少学";
        };
    }

    private static String translateAutomationType(AutomationRuleType type) {
        return switch (type) {
            case AUTHORIZED_PLAN_ADJUSTMENT -> "智能微调学习计划";
            case OVERDUE_NODE_ROLLOVER -> "逾期路线节点自动顺延";
            case QUIZ_GENERATION_RETRY -> "测验生成失败自动重试";
            case WEAKNESS_REVIEW_REMINDER -> "薄弱知识点复习提醒";
            case ARTIFACT_REVIEW_REMINDER -> "实践成果验收提醒";
        };
    }

    private static MaterialCategory parseMaterialCategory(String raw) {
        if (raw == null || raw.isBlank()) return MaterialCategory.LEARNING_MATERIAL;
        try {
            return MaterialCategory.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ignored) {
            return MaterialCategory.LEARNING_MATERIAL;
        }
    }

    private static PrivacyLevel parsePrivacyLevel(String raw) {
        if (raw == null || raw.isBlank()) return PrivacyLevel.NORMAL;
        try {
            return PrivacyLevel.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ignored) {
            return PrivacyLevel.NORMAL;
        }
    }

    private static String requireText(JsonNode args, String field) {
        if (!args.hasNonNull(field) || args.get(field).asText().isBlank()) {
            throw new IllegalArgumentException("缺少必填参数: " + field);
        }
        return args.get(field).asText().trim();
    }

    private static String optionalText(JsonNode args, String field) {
        if (!args.hasNonNull(field)) return null;
        String val = args.get(field).asText();
        return val == null || val.isBlank() ? null : val.trim();
    }

    private static Integer optionalInt(JsonNode args, String field) {
        return args.hasNonNull(field) && args.get(field).isNumber() ? args.get(field).asInt() : null;
    }

    private static LocalDate optionalDate(JsonNode args, String field) {
        String text = optionalText(args, field);
        return text != null ? LocalDate.parse(text) : null;
    }

    private static String truncateText(String text, int maxLen) {
        if (text == null) return "";
        return text.length() <= maxLen ? text : text.substring(0, maxLen) + "…";
    }

    public record DisplayChange(String label, String before, String after) {
    }

    private record HumanPreviewSpec(
            String actionKind,
            String cardTitle,
            String targetTitle,
            String summary,
            List<DisplayChange> displayChanges,
            ObjectNode normalizedArguments,
            ExecutionType executionType,
            AgentScope scope
    ) {
    }

    private record UserSettingsSnapshot(
            String timeZone,
            int dailyStudyLimitMinutes,
            WeekendPreference weekendPreference,
            PrivacyLevel defaultPrivacyLevel,
            List<AvailabilitySlotRequest> slots
    ) {
    }
}
