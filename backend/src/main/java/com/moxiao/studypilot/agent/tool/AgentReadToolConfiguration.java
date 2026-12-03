package com.moxiao.studypilot.agent.tool;

import com.moxiao.studypilot.agent.api.AgentExecutionResponse;
import com.moxiao.studypilot.agent.api.AuditLogResponse;
import com.moxiao.studypilot.agent.application.AgentGovernanceService;
import com.moxiao.studypilot.agent.automation.AssistantAutomationService;
import com.moxiao.studypilot.agent.automation.AutomationRuleResponse;
import com.moxiao.studypilot.agent.automation.AutomationSettingsResponse;
import com.moxiao.studypilot.aicredential.application.AiCredentialService;
import com.moxiao.studypilot.aimodel.AiModelProviderService;
import com.moxiao.studypilot.assessment.api.MasteryResponse;
import com.moxiao.studypilot.assessment.api.QuizResponse;
import com.moxiao.studypilot.assessment.application.QuizService;
import com.moxiao.studypilot.assessment.application.WrongQuestionService;
import com.moxiao.studypilot.assessment.domain.WrongQuestionStatus;
import com.moxiao.studypilot.learning.api.LearningGoalResponse;
import com.moxiao.studypilot.learning.api.LearningPlanResponse;
import com.moxiao.studypilot.learning.api.LearningTaskResponse;
import com.moxiao.studypilot.learning.application.CreateLearningGoalService;
import com.moxiao.studypilot.learning.application.LearningPlanService;
import com.moxiao.studypilot.learning.application.LearningTaskService;
import com.moxiao.studypilot.material.api.MaterialResponse;
import com.moxiao.studypilot.material.application.MaterialService;
import com.moxiao.studypilot.notification.api.NotificationResponse;
import com.moxiao.studypilot.notification.application.NotificationService;
import com.moxiao.studypilot.roadmap.application.RoadmapArtifactService;
import com.moxiao.studypilot.roadmap.application.RoadmapLearningLoopService;
import com.moxiao.studypilot.roadmap.application.RoadmapQueryService;
import com.moxiao.studypilot.roadmap.application.RoadmapScheduleService;
import com.moxiao.studypilot.user.api.UserSettingsResponse;
import com.moxiao.studypilot.user.application.UserSettingsService;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ObjectNode;

import java.time.LocalDate;
import java.util.Map;
import java.util.Set;

@Configuration
public class AgentReadToolConfiguration {

    @Bean
    AgentToolHandler assistantHealthTool(ObjectMapper mapper,
            com.moxiao.studypilot.agent.application.AssistantHealthService service) {
        return read(mapper, "governance.health.get", "GOVERNANCE", Map.of(), Set.of(),
                (context, arguments) -> service.summarize(context.ownerId()));
    }

    @Bean
    AgentToolHandler learningContextTool(
            ObjectMapper mapper, AgentLearningContextService service
    ) {
        return read(mapper, "learning.context.get", "CONTEXT", Map.of(), Set.of(),
                (context, arguments) -> service.get(context.ownerId()));
    }

    @Bean
    AgentToolHandler learningGoalsTool(ObjectMapper mapper, CreateLearningGoalService service) {
        return read(mapper, "learning.goals.list", "LEARNING", Map.of(), Set.of(),
                (context, arguments) -> service.list(context.ownerId()).stream()
                        .map(LearningGoalResponse::from).toList());
    }

    @Bean
    AgentToolHandler learningPlansTool(ObjectMapper mapper, LearningPlanService service) {
        return read(mapper, "learning.plans.list", "LEARNING", Map.of(), Set.of(),
                (context, arguments) -> service.list(context.ownerId()).stream()
                        .map(LearningPlanResponse::from).toList());
    }

    @Bean
    AgentToolHandler learningPlanTool(ObjectMapper mapper, LearningPlanService service) {
        return read(mapper, "learning.plan.get", "LEARNING",
                Map.of("planId", "string"), Set.of("planId"),
                (context, arguments) -> LearningPlanResponse.from(service.requireOwnedPlan(
                        context.ownerId(), text(arguments, "planId"))));
    }

    @Bean
    AgentToolHandler learningTasksTool(ObjectMapper mapper, LearningTaskService service) {
        return read(mapper, "learning.tasks.list", "LEARNING",
                Map.of("date", "string"), Set.of(),
                (context, arguments) -> service.list(context.ownerId(),
                                optionalDate(arguments, "date"))
                        .stream().map(LearningTaskResponse::from).toList());
    }

    @Bean
    AgentToolHandler roadmapCurrentTool(ObjectMapper mapper, RoadmapQueryService service) {
        return read(mapper, "roadmap.current.get", "ROADMAP", Map.of(), Set.of(),
                (context, arguments) -> service.currentMapIfPresent(context.ownerId())
                        .map(AgentRoadmapMapResponse::from).orElse(null));
    }

    @Bean
    AgentToolHandler roadmapStageTool(ObjectMapper mapper, RoadmapQueryService service) {
        return read(mapper, "roadmap.stage.get", "ROADMAP",
                Map.of("stageId", "string"), Set.of("stageId"),
                (context, arguments) -> service.currentStage(
                        context.ownerId(), text(arguments, "stageId")));
    }

    @Bean
    AgentToolHandler roadmapModuleTool(ObjectMapper mapper, RoadmapQueryService service) {
        return read(mapper, "roadmap.module.get", "ROADMAP",
                Map.of("moduleId", "string"), Set.of("moduleId"),
                (context, arguments) -> service.currentModule(
                        context.ownerId(), text(arguments, "moduleId")));
    }

    @Bean
    AgentToolHandler roadmapNodeTool(ObjectMapper mapper, RoadmapQueryService service) {
        return read(mapper, "roadmap.node.get", "ROADMAP",
                Map.of("nodeId", "string"), Set.of("nodeId"),
                (context, arguments) -> service.currentNodeMetadata(
                        context.ownerId(), text(arguments, "nodeId")));
    }

    @Bean
    AgentToolHandler todayScheduleTool(ObjectMapper mapper, RoadmapScheduleService service) {
        return read(mapper, "schedule.today.get", "SCHEDULE",
                Map.of("date", "string"), Set.of("date"),
                (context, arguments) -> {
                    LocalDate date = LocalDate.parse(text(arguments, "date"));
                    return service.readOnlyWindow(context.ownerId(), date, date);
                });
    }

    @Bean
    AgentToolHandler unfinishedScheduleTool(ObjectMapper mapper, RoadmapScheduleService service) {
        return read(mapper, "schedule.unfinished.get", "SCHEDULE",
                Map.of("from", "string", "to", "string"), Set.of("from", "to"),
                (context, arguments) -> service.readOnlyUnfinished(
                        context.ownerId(), LocalDate.parse(text(arguments, "from")),
                        LocalDate.parse(text(arguments, "to"))));
    }

    @Bean
    AgentToolHandler nodeQuizStatusTool(
            ObjectMapper mapper, RoadmapLearningLoopService service
    ) {
        return read(mapper, "assessment.node_quiz_status.get", "ASSESSMENT",
                Map.of("nodeId", "string"), Set.of("nodeId"),
                (context, arguments) -> service.quiz(
                        context.ownerId(), text(arguments, "nodeId")));
    }

    @Bean
    AgentToolHandler quizTool(ObjectMapper mapper, QuizService service) {
        return read(mapper, "assessment.quiz.get", "ASSESSMENT",
                Map.of("quizId", "string"), Set.of("quizId"),
                (context, arguments) -> {
                    QuizService.QuizBundle bundle = service.get(
                            context.ownerId(), text(arguments, "quizId"));
                    return QuizResponse.from(bundle.quiz(), bundle.questions());
                });
    }

    @Bean
    AgentToolHandler quizAttemptTool(ObjectMapper mapper, QuizService service) {
        return read(mapper, "assessment.attempt.get", "ASSESSMENT",
                Map.of("attemptId", "string"), Set.of("attemptId"),
                (context, arguments) -> service.getAttempt(
                        context.ownerId(), text(arguments, "attemptId")));
    }

    @Bean
    AgentToolHandler masteryTool(ObjectMapper mapper, QuizService service) {
        return read(mapper, "assessment.mastery.list", "ASSESSMENT", Map.of(), Set.of(),
                (context, arguments) -> service.listMastery(context.ownerId()).stream()
                        .map(MasteryResponse::from).toList());
    }

    @Bean
    AgentToolHandler wrongQuestionSummaryTool(
            ObjectMapper mapper, WrongQuestionService service
    ) {
        return read(mapper, "assessment.wrong_questions.summary", "ASSESSMENT",
                Map.of(), Set.of(),
                (context, arguments) -> service.summary(context.ownerId()));
    }

    @Bean
    AgentToolHandler wrongQuestionsTool(ObjectMapper mapper, WrongQuestionService service) {
        return read(mapper, "assessment.wrong_questions.list", "ASSESSMENT",
                Map.of("status", "string", "chapterKey", "string",
                        "page", "integer", "size", "integer"), Set.of(),
                (context, arguments) -> {
                    String rawStatus = arguments.hasNonNull("status")
                            ? text(arguments, "status").trim() : "";
                    WrongQuestionStatus status = rawStatus.isEmpty()
                            ? WrongQuestionStatus.ACTIVE
                            : WrongQuestionStatus.valueOf(rawStatus.toUpperCase());
                    String chapterKey = arguments.hasNonNull("chapterKey")
                            && !text(arguments, "chapterKey").isBlank()
                            ? text(arguments, "chapterKey") : null;
                    int page = arguments.hasNonNull("page") ? arguments.get("page").asInt() : 0;
                    int size = arguments.hasNonNull("size") ? arguments.get("size").asInt() : 20;
                    return service.list(context.ownerId(), status, chapterKey, page, size).items();
                });
    }

    @Bean
    AgentToolHandler materialsTool(ObjectMapper mapper, MaterialService service) {
        return read(mapper, "materials.list", "MATERIAL", Map.of(), Set.of(),
                (context, arguments) -> service.list(context.ownerId()).stream()
                        .map(MaterialResponse::from).toList());
    }

    @Bean
    AgentToolHandler materialTool(ObjectMapper mapper, MaterialService service) {
        return read(mapper, "materials.get", "MATERIAL",
                Map.of("materialId", "string"), Set.of("materialId"),
                (context, arguments) -> MaterialResponse.from(service.get(
                        context.ownerId(), text(arguments, "materialId"))));
    }

    @Bean
    AgentToolHandler notificationsTool(ObjectMapper mapper, NotificationService service) {
        return read(mapper, "notifications.list", "NOTIFICATION", Map.of(), Set.of(),
                (context, arguments) -> service.list(context.ownerId()).stream()
                        .map(NotificationResponse::from).toList());
    }

    @Bean
    AgentToolHandler executionsTool(ObjectMapper mapper, AgentGovernanceService service) {
        return read(mapper, "governance.executions.list", "GOVERNANCE", Map.of(), Set.of(),
                (context, arguments) -> service.listExecutions(context.ownerId()).stream()
                        .map(AgentExecutionResponse::from).toList());
    }

    @Bean
    AgentToolHandler auditLogsTool(ObjectMapper mapper, AgentGovernanceService service) {
        return read(mapper, "governance.audit.list", "GOVERNANCE", Map.of(), Set.of(),
                (context, arguments) -> service.listAuditLogs(context.ownerId()).stream()
                        .map(AuditLogResponse::from).toList());
    }

    @Bean
    AgentToolHandler workspacesTool(ObjectMapper mapper, RoadmapArtifactService service) {
        return read(mapper, "workspaces.list", "WORKSPACE", Map.of(), Set.of(),
                (context, arguments) -> service.workspaces(context.ownerId()));
    }

    @Bean
    AgentToolHandler artifactEvaluateTool(ObjectMapper mapper, RoadmapArtifactService service) {
        return read(mapper, "artifacts.evaluate", "WORKSPACE",
                Map.of("artifactId", "string"), Set.of("artifactId"),
                (context, arguments) -> service.evaluate(
                        context.ownerId(), text(arguments, "artifactId")));
    }

    @Bean
    AgentToolHandler artifactTool(ObjectMapper mapper, RoadmapArtifactService service) {
        return read(mapper, "artifacts.get", "WORKSPACE",
                Map.of("artifactId", "string"), Set.of("artifactId"),
                (context, arguments) -> service.artifact(
                        context.ownerId(), text(arguments, "artifactId")));
    }

    @Bean
    AgentToolHandler artifactsTool(ObjectMapper mapper, RoadmapArtifactService service) {
        return read(mapper, "artifacts.list", "WORKSPACE", Map.of(), Set.of(),
                (context, arguments) -> service.artifacts(context.ownerId()));
    }

    @Bean
    AgentToolHandler learningSettingsTool(ObjectMapper mapper, UserSettingsService service) {
        return read(mapper, "settings.learning.get", "SETTINGS", Map.of(), Set.of(),
                (context, arguments) -> UserSettingsResponse.from(service.get(context.ownerId())));
    }

    @Bean
    AgentToolHandler aiSettingsStatusTool(ObjectMapper mapper, AiCredentialService credentials,
            AiModelProviderService providers) {
        return read(mapper, "settings.ai_status.get", "SETTINGS", Map.of(), Set.of(), (context, arguments) -> {
            var legacy = credentials.settingsWithoutMasks(context.ownerId());
            ObjectNode status = mapper.valueToTree(legacy);
            var effective = providers.effectiveModelStatus(context.ownerId());
            status.put("modelConfigured", effective.isPresent() || legacy.deepseekConfigured());
            status.put("modelSource", effective.map(AiModelProviderService.EffectiveModelStatus::source)
                    .orElse(legacy.deepseek().source()));
            effective.ifPresent(model -> {
                status.put("modelProvider", model.provider());
                status.put("modelName", model.model());
                status.remove("warning");
            });
            return status;
        });
    }

    @Bean
    AgentToolHandler automationSettingsTool(
            ObjectMapper mapper, AssistantAutomationService service
    ) {
        return read(mapper, "automation.settings.get", "AUTOMATION", Map.of(), Set.of(),
                (context, arguments) -> AutomationSettingsResponse.from(
                        service.settings(context.ownerId())));
    }

    @Bean
    AgentToolHandler automationRulesTool(
            ObjectMapper mapper, AssistantAutomationService service
    ) {
        return read(mapper, "automation.rules.list", "AUTOMATION", Map.of(), Set.of(),
                (context, arguments) -> service.list(context.ownerId()).stream()
                        .map(AutomationRuleResponse::from).toList());
    }


    @Bean
    AgentToolHandler runnerExecutionPreviewTool(
            ObjectMapper mapper,
            com.moxiao.studypilot.agent.runner.RunnerGovernanceService service
    ) {
        return read(mapper, "runner.execution.preview", "RUNNER",
                Map.of("workspaceId", "string", "templateType", "string", "idempotencyKey", "string",
                        "workingDirectory", "string"),
                Set.of("workspaceId", "templateType", "idempotencyKey"),
                (context, arguments) -> service.preview(
                        context.ownerId(),
                        new com.moxiao.studypilot.agent.runner.RunnerExecutionRequest(
                                text(arguments, "workspaceId"),
                                com.moxiao.studypilot.agent.runner.RunnerTemplateType.valueOf(
                                        text(arguments, "templateType")),
                                optionalText(arguments, "targetPattern"),
                                optionalText(arguments, "explanation"),
                                text(arguments, "idempotencyKey"),
                                optionalText(arguments, "workingDirectory"))));
    }

    private static AgentToolHandler read(
            ObjectMapper mapper,
            String name,
            String category,
            Map<String, String> properties,
            Set<String> required,
            java.util.function.BiFunction<AgentToolContext, JsonNode, Object> function
    ) {
        ObjectNode input = mapper.createObjectNode().put("type", "object")
                .put("additionalProperties", false);
        ObjectNode schemaProperties = input.putObject("properties");
        properties.forEach((property, type) -> schemaProperties
                .putObject(property).put("type", type));
        var requiredArray = input.putArray("required");
        required.forEach(requiredArray::add);
        JsonNode output = AgentToolOutputSchemas.schemaFor(name, mapper);
        return new FunctionalAgentToolHandler(new AgentToolDescriptor(
                name, 1, category, AgentToolEffect.READ, AgentToolRiskLevel.NONE,
                null, false, input, output, 15_000), function);
    }

    private static String text(JsonNode arguments, String name) {
        return arguments.get(name).asText();
    }

    private static LocalDate optionalDate(JsonNode arguments, String name) {
        return arguments.hasNonNull(name) ? LocalDate.parse(arguments.get(name).asText()) : null;
    }
    private static String optionalText(JsonNode arguments, String name) {
        return arguments.hasNonNull(name) ? arguments.get(name).asText() : null;
    }
}
