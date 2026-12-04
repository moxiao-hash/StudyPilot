package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.roadmap.api.RoadmapEnrollmentResponse;
import com.moxiao.studypilot.roadmap.api.RoadmapMapResponse;
import com.moxiao.studypilot.roadmap.api.RoadmapModuleResponse;
import com.moxiao.studypilot.roadmap.admin.AdminResourceService;
import com.moxiao.studypilot.roadmap.api.RoadmapNodeResponse;
import com.moxiao.studypilot.roadmap.api.RoadmapStageResponse;
import com.moxiao.studypilot.roadmap.domain.AvailabilityStatus;
import com.moxiao.studypilot.roadmap.domain.CheckInStatus;
import com.moxiao.studypilot.roadmap.domain.CompletionStatus;
import com.moxiao.studypilot.roadmap.domain.LearningStatus;
import com.moxiao.studypilot.roadmap.domain.QuizStatus;
import com.moxiao.studypilot.roadmap.domain.RoadmapDisplayStatus;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapModuleEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapModuleJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapStageEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapStageJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapEntity;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapNodeJpaRepository;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Module;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Node;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Prerequisite;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Stage;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Template;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
@Transactional(readOnly = true, isolation = Isolation.READ_COMMITTED)
public class RoadmapQueryService {

    private static final String CURRENT = "CURRENT";

    private final UserRoadmapJpaRepository userRoadmapRepository;
    private final RoadmapTemplateJpaRepository templateRepository;
    private final RoadmapStageJpaRepository stageRepository;
    private final RoadmapModuleJpaRepository moduleRepository;
    private final RoadmapNodeJpaRepository nodeRepository;
    private final RoadmapNodePrerequisiteJpaRepository prerequisiteRepository;
    private final UserRoadmapNodeJpaRepository userNodeRepository;
    private final ObjectMapper objectMapper;
    private final AdminResourceService resources;
    private final RoadmapCatalogCache catalog;

    public RoadmapQueryService(
            UserRoadmapJpaRepository userRoadmapRepository,
            RoadmapTemplateJpaRepository templateRepository,
            RoadmapStageJpaRepository stageRepository,
            RoadmapModuleJpaRepository moduleRepository,
            RoadmapNodeJpaRepository nodeRepository,
            RoadmapNodePrerequisiteJpaRepository prerequisiteRepository,
            UserRoadmapNodeJpaRepository userNodeRepository,
            ObjectMapper objectMapper,
            AdminResourceService resources
    ) {
        this(userRoadmapRepository, templateRepository, stageRepository, moduleRepository, nodeRepository,
                prerequisiteRepository, userNodeRepository, objectMapper, resources, null);
    }

    @Autowired
    public RoadmapQueryService(
            UserRoadmapJpaRepository userRoadmapRepository,
            RoadmapTemplateJpaRepository templateRepository,
            RoadmapStageJpaRepository stageRepository,
            RoadmapModuleJpaRepository moduleRepository,
            RoadmapNodeJpaRepository nodeRepository,
            RoadmapNodePrerequisiteJpaRepository prerequisiteRepository,
            UserRoadmapNodeJpaRepository userNodeRepository,
            ObjectMapper objectMapper,
            AdminResourceService resources,
            RoadmapCatalogCache catalog
    ) {
        this.catalog = catalog;
        this.userRoadmapRepository = userRoadmapRepository;
        this.templateRepository = templateRepository;
        this.stageRepository = stageRepository;
        this.moduleRepository = moduleRepository;
        this.nodeRepository = nodeRepository;
        this.prerequisiteRepository = prerequisiteRepository;
        this.userNodeRepository = userNodeRepository;
        this.objectMapper = objectMapper;
        this.resources = resources;
    }

    public RoadmapEnrollmentResponse current(String ownerId) {
        UserRoadmapEntity enrollment = currentEnrollment(ownerId);
        Template template = catalog == null ? Template.from(template(enrollment.getTemplateId()))
                : snapshot(enrollment).template();
        return new RoadmapEnrollmentResponse(enrollment.getId(), template.roadmapCode(),
                template.templateVersion(), template.title(), enrollment.getStatus().name(), enrollment.getEnrolledAt());
    }

    public RoadmapMapResponse currentMap(String ownerId) {
        return loadCurrentMap(currentEnrollment(ownerId));
    }

    /** 聚合上下文允许用户尚未加入路线，不抛异常污染调用方的只读事务。 */
    public Optional<RoadmapMapResponse> currentMapIfPresent(String ownerId) {
        return userRoadmapRepository.findByOwnerIdAndActiveSlot(ownerId, CURRENT)
                .map(this::loadCurrentMap);
    }

    public RoadmapStageResponse currentStage(String ownerId, String stageId) {
        UserRoadmapEntity enrollment = currentEnrollment(ownerId);
        if (catalog != null) {
            var snapshot = snapshot(enrollment);
            Stage stage = snapshot.stages().stream().filter(item -> item.id().equals(stageId)).findFirst()
                    .orElseThrow(() -> new ResourceNotFoundException("路线阶段不存在"));
            List<Node> nodes = snapshot.nodes().stream().filter(node -> node.stageId().equals(stageId)).toList();
            List<Module> modules = snapshot.modules().stream().filter(module -> module.stageId().equals(stageId)).toList();
            return toStageResponse(stage, modules, nodes, scopedStates(enrollment, nodes), prerequisiteCodes(snapshot));
        }
        RoadmapStageEntity stage = stageRepository
                .findByIdAndTemplateId(stageId, enrollment.getTemplateId())
                .orElseThrow(() -> new ResourceNotFoundException("路线阶段不存在"));
        List<RoadmapNodeEntity> nodes = nodeRepository
                .findAllByStageIdAndTemplateIdOrderByNodeOrderAsc(
                        stageId, enrollment.getTemplateId());
        List<RoadmapModuleEntity> modules = moduleRepository
                .findAllByStageIdAndTemplateIdOrderByModuleOrderAsc(
                        stageId, enrollment.getTemplateId());
        List<String> nodeIds = nodes.stream().map(RoadmapNodeEntity::getId).toList();
        Map<String, UserRoadmapNodeEntity> stateByNodeId = uniqueIndex(
                userNodeRepository.findAllByUserRoadmapIdAndNodeIdIn(enrollment.getId(), nodeIds),
                UserRoadmapNodeEntity::getNodeId,
                "用户路线节点状态重复");
        List<RoadmapNodePrerequisiteEntity> edges = prerequisiteRepository
                .findAllByTemplateIdAndNodeIdIn(enrollment.getTemplateId(), nodeIds);
        List<RoadmapNodeEntity> orderedPrerequisites = orderedPrerequisiteNodes(
                enrollment.getTemplateId(), edges);
        Map<String, RoadmapNodeEntity> prerequisitesById = uniqueIndex(
                orderedPrerequisites, RoadmapNodeEntity::getId, "路线前置节点重复");
        return toStageResponse(
                Stage.from(stage), modules.stream().map(Module::from).toList(), nodes.stream().map(Node::from).toList(),
                stateByNodeId, legacyPrerequisiteCodes(edges, prerequisitesById, orderedPrerequisites));
    }

    public RoadmapModuleResponse currentModule(String ownerId, String moduleId) {
        UserRoadmapEntity enrollment = currentEnrollment(ownerId);
        if (catalog != null) {
            var snapshot = snapshot(enrollment);
            Module module = snapshot.modules().stream().filter(item -> item.id().equals(moduleId)).findFirst()
                    .orElseThrow(() -> new ResourceNotFoundException("路线模块不存在"));
            List<Node> nodes = snapshot.nodes().stream().filter(node -> moduleId.equals(node.moduleId())).toList();
            if (nodes.isEmpty()) {
                throw new IllegalStateException("路线模块没有节点: " + moduleId);
            }
            return toModuleResponse(module, nodes, scopedStates(enrollment, nodes), prerequisiteCodes(snapshot));
        }
        RoadmapModuleEntity module = moduleRepository
                .findByIdAndTemplateId(moduleId, enrollment.getTemplateId())
                .orElseThrow(() -> new ResourceNotFoundException("路线模块不存在"));
        List<RoadmapNodeEntity> nodes = nodeRepository
                .findAllByModuleIdAndTemplateIdOrderByNodeOrderAsc(
                        moduleId, enrollment.getTemplateId());
        if (nodes.isEmpty()) {
            throw new IllegalStateException("路线模块没有节点: " + moduleId);
        }
        List<String> nodeIds = nodes.stream().map(RoadmapNodeEntity::getId).toList();
        Map<String, UserRoadmapNodeEntity> stateByNodeId = uniqueIndex(
                userNodeRepository.findAllByUserRoadmapIdAndNodeIdIn(enrollment.getId(), nodeIds),
                UserRoadmapNodeEntity::getNodeId,
                "用户路线节点状态重复");
        List<RoadmapNodePrerequisiteEntity> edges = prerequisiteRepository
                .findAllByTemplateIdAndNodeIdIn(enrollment.getTemplateId(), nodeIds);
        List<RoadmapNodeEntity> orderedPrerequisites = orderedPrerequisiteNodes(
                enrollment.getTemplateId(), edges);
        Map<String, RoadmapNodeEntity> prerequisitesById = uniqueIndex(
                orderedPrerequisites, RoadmapNodeEntity::getId, "路线前置节点重复");
        return toModuleResponse(Module.from(module), nodes.stream().map(Node::from).toList(), stateByNodeId,
                legacyPrerequisiteCodes(edges, prerequisitesById, orderedPrerequisites));
    }

    public RoadmapNodeResponse currentNode(String ownerId, String nodeId) {
        return currentNode(ownerId, nodeId, true);
    }

    public RoadmapNodeResponse currentNodeMetadata(String ownerId, String nodeId) {
        return currentNode(ownerId, nodeId, false);
    }

    private RoadmapNodeResponse currentNode(String ownerId, String nodeId, boolean includeResources) {
        UserRoadmapEntity enrollment = currentEnrollment(ownerId);
        if (catalog != null) {
            var snapshot = snapshot(enrollment);
            Node node = snapshot.nodes().stream().filter(item -> item.id().equals(nodeId)).findFirst()
                    .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
            return toNodeResponse(node, nodeState(enrollment, nodeId),
                    prerequisiteCodes(snapshot).getOrDefault(nodeId, List.of()),
                    includeResources ? catalog.resources(nodeId, () -> resources.enabledForNode(nodeId)) : null);
        }
        RoadmapNodeEntity node = nodeRepository
                .findByIdAndTemplateId(nodeId, enrollment.getTemplateId())
                .orElseThrow(() -> new ResourceNotFoundException("路线节点不存在"));
        UserRoadmapNodeEntity state = nodeState(enrollment, nodeId);
        List<RoadmapNodePrerequisiteEntity> edges = prerequisiteRepository
                .findAllByTemplateIdAndNodeId(enrollment.getTemplateId(), nodeId);
        List<RoadmapNodeEntity> orderedPrerequisites = orderedPrerequisiteNodes(
                enrollment.getTemplateId(), edges);
        Map<String, RoadmapNodeEntity> prerequisitesById = uniqueIndex(
                orderedPrerequisites, RoadmapNodeEntity::getId, "路线前置节点重复");
        return toNodeResponse(
                Node.from(node),
                state,
                legacyPrerequisiteCodes(edges, prerequisitesById, orderedPrerequisites)
                        .getOrDefault(nodeId, List.of()),
                includeResources ? resources.enabledForNode(nodeId) : null);
    }

    private RoadmapMapResponse loadCurrentMap(UserRoadmapEntity enrollment) {
        var content = catalog == null ? legacySnapshot(enrollment) : snapshot(enrollment);
        Template template = content.template();
        List<UserRoadmapNodeEntity> userStates = userNodeRepository
                .findAllByUserRoadmapId(enrollment.getId());

        Map<String, UserRoadmapNodeEntity> stateByNodeId = uniqueIndex(
                userStates, UserRoadmapNodeEntity::getNodeId, "用户路线节点状态重复");
        Map<String, List<String>> prerequisiteCodes = prerequisiteCodes(content);
        Map<String, List<Node>> nodesByStageId = content.nodes().stream().collect(Collectors.groupingBy(Node::stageId));
        Map<String, List<Module>> modulesByStageId = content.modules().stream().collect(Collectors.groupingBy(Module::stageId));

        List<RoadmapStageResponse> stageResponses = content.stages().stream()
                .map(stage -> toStageResponse(
                        stage,
                        modulesByStageId.getOrDefault(stage.id(), List.of()),
                        nodesByStageId.getOrDefault(stage.id(), List.of()),
                        stateByNodeId,
                        prerequisiteCodes))
                .toList();
        int totalRequired = stageResponses.stream()
                .mapToInt(RoadmapStageResponse::totalRequiredNodes).sum();
        int completedRequired = stageResponses.stream()
                .mapToInt(RoadmapStageResponse::completedRequiredNodes).sum();
        return new RoadmapMapResponse(
                enrollment.getId(),
                template.roadmapCode(),
                template.templateVersion(),
                template.title(),
                template.description(),
                completedRequired,
                totalRequired,
                stageResponses);
    }

    private CachedRoadmapTemplateSnapshot snapshot(UserRoadmapEntity enrollment) {
        String id = enrollment.getTemplateId();
        return catalog.template(id).orElseThrow(() -> new IllegalStateException("当前路线模板不存在: " + id));
    }

    private CachedRoadmapTemplateSnapshot legacySnapshot(UserRoadmapEntity enrollment) {
        var template = template(enrollment.getTemplateId());
        String id = template.getId();
        var stages = stageRepository.findAllByTemplateIdOrderByStageOrderAsc(id);
        return new CachedRoadmapTemplateSnapshot(Template.from(template), stages.stream().map(Stage::from).toList(),
                moduleRepository.findAllByTemplateIdOrderByStageIdAscModuleOrderAsc(id).stream().map(Module::from).toList(),
                orderedNodes(id, stages).stream().map(Node::from).toList(),
                prerequisiteRepository.findAllByTemplateId(id).stream().map(Prerequisite::from).toList());
    }

    private Map<String, UserRoadmapNodeEntity> scopedStates(UserRoadmapEntity enrollment, List<Node> nodes) {
        return uniqueIndex(userNodeRepository.findAllByUserRoadmapIdAndNodeIdIn(enrollment.getId(),
                nodes.stream().map(Node::id).toList()), UserRoadmapNodeEntity::getNodeId, "用户路线节点状态重复");
    }

    private UserRoadmapNodeEntity nodeState(UserRoadmapEntity enrollment, String nodeId) {
        return userNodeRepository.findByUserRoadmapIdAndNodeId(enrollment.getId(), nodeId)
                .orElseThrow(() -> new IllegalStateException("用户路线节点状态不存在: " + nodeId));
    }

    private Map<String, List<String>> prerequisiteCodes(CachedRoadmapTemplateSnapshot snapshot) {
        return prerequisiteCodes(snapshot.prerequisites(),
                uniqueIndex(snapshot.nodes(), Node::id, "路线节点重复"), snapshot.nodes());
    }

    private List<RoadmapNodeEntity> orderedNodes(
            String templateId,
            List<RoadmapStageEntity> stages
    ) {
        Map<String, Integer> stageOrder = stages.stream().collect(Collectors.toMap(
                RoadmapStageEntity::getId,
                RoadmapStageEntity::getStageOrder));
        List<RoadmapNodeEntity> nodes = new ArrayList<>(nodeRepository
                .findAllByTemplateIdOrderByStageIdAscNodeOrderAsc(templateId));
        nodes.sort(Comparator
                .comparingInt((RoadmapNodeEntity node) -> stageOrder.getOrDefault(
                        node.getStageId(), Integer.MAX_VALUE))
                .thenComparingInt(RoadmapNodeEntity::getNodeOrder));
        return nodes;
    }

    private Map<String, List<String>> legacyPrerequisiteCodes(List<RoadmapNodePrerequisiteEntity> edges,
            Map<String, RoadmapNodeEntity> byId, List<RoadmapNodeEntity> sorted) {
        return prerequisiteCodes(edges.stream().map(Prerequisite::from).toList(),
                byId.values().stream().map(Node::from).collect(Collectors.toMap(Node::id, Function.identity())),
                sorted.stream().map(Node::from).toList());
    }

    private Map<String, List<String>> prerequisiteCodes(
            List<Prerequisite> prerequisites,
            Map<String, Node> nodeById,
            List<Node> orderedNodes
    ) {
        Map<String, Integer> nodeOrder = new HashMap<>();
        for (int index = 0; index < orderedNodes.size(); index++) {
            nodeOrder.put(orderedNodes.get(index).id(), index);
        }
        Map<String, List<Prerequisite>> byNode = prerequisites.stream()
                .collect(Collectors.groupingBy(Prerequisite::nodeId));
        Map<String, List<String>> result = new HashMap<>();
        byNode.forEach((nodeId, edges) -> result.put(nodeId, edges.stream()
                .sorted(Comparator.comparingInt(edge -> nodeOrder.getOrDefault(
                        edge.prerequisiteNodeId(), Integer.MAX_VALUE)))
                .map(edge -> requiredNode(nodeById, edge.prerequisiteNodeId()).nodeCode())
                .toList()));
        return result;
    }

    private List<RoadmapNodeEntity> orderedPrerequisiteNodes(
            String templateId,
            List<RoadmapNodePrerequisiteEntity> edges
    ) {
        List<String> prerequisiteIds = edges.stream()
                .map(RoadmapNodePrerequisiteEntity::getPrerequisiteNodeId)
                .distinct()
                .toList();
        if (prerequisiteIds.isEmpty()) {
            return List.of();
        }
        return nodeRepository.findAllByTemplateIdAndIdInRoadmapOrder(
                templateId, prerequisiteIds);
    }

    private RoadmapStageResponse toStageResponse(
            Stage stage,
            List<Module> modules,
            List<Node> nodes,
            Map<String, UserRoadmapNodeEntity> stateByNodeId,
            Map<String, List<String>> prerequisiteCodes
    ) {
        List<RoadmapNodeResponse> nodeResponses = nodes.stream()
                .map(node -> toNodeResponse(
                        node,
                        requiredState(stateByNodeId, node.id()),
                        prerequisiteCodes.getOrDefault(node.id(), List.of())))
                .toList();
        int totalRequired = (int) nodes.stream().filter(Node::requiredNode).count();
        int completedRequired = (int) nodes.stream()
                .filter(Node::requiredNode)
                .filter(node -> requiredState(stateByNodeId, node.id()).getCompletionStatus()
                        == CompletionStatus.COMPLETED)
                .count();
        Map<String, List<Node>> nodesByModuleId = nodes.stream()
                .filter(node -> node.moduleId() != null)
                .collect(Collectors.groupingBy(Node::moduleId));
        List<RoadmapModuleResponse.Summary> moduleResponses = modules.stream()
                .map(module -> toModuleSummary(
                        module,
                        nodesByModuleId.getOrDefault(module.id(), List.of()),
                        stateByNodeId))
                .toList();
        return new RoadmapStageResponse(
                stage.id(),
                stage.stageCode(),
                stage.stageOrder(),
                stage.title(),
                stage.description(),
                stage.graduationProjectTitle(),
                completedRequired,
                totalRequired,
                moduleResponses,
                nodeResponses);
    }

    private RoadmapModuleResponse toModuleResponse(
            Module module,
            List<Node> nodes,
            Map<String, UserRoadmapNodeEntity> stateByNodeId,
            Map<String, List<String>> prerequisiteCodes
    ) {
        List<RoadmapNodeResponse> nodeResponses = nodes.stream()
                .map(node -> toNodeResponse(
                        node,
                        requiredState(stateByNodeId, node.id()),
                        prerequisiteCodes.getOrDefault(node.id(), List.of())))
                .toList();
        ModuleProgress progress = moduleProgress(nodes, stateByNodeId);
        return new RoadmapModuleResponse(
                module.id(), module.stageId(), module.moduleCode(),
                module.moduleOrder(), module.title(), module.description(),
                progress.completedRequired(), progress.totalRequired(), progress.displayStatus(),
                nodeResponses.get(nodeResponses.size() - 1), nodeResponses);
    }

    private RoadmapModuleResponse.Summary toModuleSummary(
            Module module,
            List<Node> nodes,
            Map<String, UserRoadmapNodeEntity> stateByNodeId
    ) {
        if (nodes.isEmpty()) {
            throw new IllegalStateException("路线模块没有节点: " + module.id());
        }
        Node milestone = nodes.get(nodes.size() - 1);
        ModuleProgress progress = moduleProgress(nodes, stateByNodeId);
        return new RoadmapModuleResponse.Summary(
                module.id(), module.moduleCode(), module.moduleOrder(),
                module.title(), module.description(), progress.completedRequired(),
                progress.totalRequired(), milestone.id(), milestone.nodeCode(),
                progress.displayStatus());
    }

    private ModuleProgress moduleProgress(
            List<Node> nodes,
            Map<String, UserRoadmapNodeEntity> stateByNodeId
    ) {
        List<UserRoadmapNodeEntity> states = nodes.stream()
                .map(node -> requiredState(stateByNodeId, node.id()))
                .toList();
        int totalRequired = (int) nodes.stream().filter(Node::requiredNode).count();
        int completedRequired = (int) nodes.stream()
                .filter(Node::requiredNode)
                .filter(node -> requiredState(stateByNodeId, node.id()).getCompletionStatus()
                        == CompletionStatus.COMPLETED)
                .count();
        String status;
        if (totalRequired > 0 && completedRequired == totalRequired) {
            status = RoadmapDisplayStatus.COMPLETED.name();
        } else if (states.stream().anyMatch(state -> displayStatus(state)
                == RoadmapDisplayStatus.REVIEW_REQUIRED)) {
            status = RoadmapDisplayStatus.REVIEW_REQUIRED.name();
        } else if (states.stream().anyMatch(state -> displayStatus(state)
                == RoadmapDisplayStatus.QUIZ_PENDING)) {
            status = RoadmapDisplayStatus.QUIZ_PENDING.name();
        } else if (completedRequired > 0 || states.stream().anyMatch(state ->
                state.getLearningStatus() == LearningStatus.IN_PROGRESS)) {
            status = RoadmapDisplayStatus.IN_PROGRESS.name();
        } else if (states.stream().anyMatch(state ->
                state.getAvailabilityStatus() == AvailabilityStatus.AVAILABLE)) {
            status = RoadmapDisplayStatus.AVAILABLE.name();
        } else if (states.stream().anyMatch(state ->
                state.getLearningStatus() == LearningStatus.SCHEDULED)) {
            status = RoadmapDisplayStatus.SCHEDULED.name();
        } else {
            status = RoadmapDisplayStatus.LOCKED.name();
        }
        return new ModuleProgress(completedRequired, totalRequired, status);
    }

    private RoadmapNodeResponse toNodeResponse(
            Node node,
            UserRoadmapNodeEntity state,
            List<String> prerequisiteCodes
    ) {
        return toNodeResponse(node, state, prerequisiteCodes, null);
    }

    private RoadmapNodeResponse toNodeResponse(
            Node node,
            UserRoadmapNodeEntity state,
            List<String> prerequisiteCodes,
            List<AdminResourceService.NodeResource> nodeResources
    ) {
        return new RoadmapNodeResponse(
                node.id(),
                node.nodeCode(),
                node.nodeOrder(),
                node.title(),
                stringList(node.objectivesJson(), node.id(), "objectives"),
                stringList(node.highFrequencyJson(), node.id(), "highFrequency"),
                stringList(node.commonMistakesJson(), node.id(), "commonMistakes"),
                stringList(node.searchKeywordsJson(), node.id(), "searchKeywords"),
                node.estimatedMinutes(),
                node.practiceMinutes(),
                node.difficulty(),
                node.requiredNode(),
                prerequisiteCodes,
                state.getAvailabilityStatus().name(),
                state.getLearningStatus().name(),
                state.getCheckInStatus().name(),
                state.getQuizStatus().name(),
                state.getArtifactStatus().name(),
                state.getCompletionStatus().name(),
                state.isDiagnosticMastered(),
                displayStatus(state).name(),
                state.getRowVersion(),
                videoResources(node.videoResourcesJson(), node.id()), nodeResources);
    }

    private List<RoadmapNodeResponse.VideoResource> videoResources(String json, String nodeId) {
        if (json == null || json.isBlank()) {
            return List.of();
        }
        try {
            JsonNode value = objectMapper.readTree(json);
            if (value == null || !value.isArray()) {
                throw invalidNodeMetadata(nodeId, "videoResources");
            }
            List<RoadmapNodeResponse.VideoResource> result = new ArrayList<>();
            for (JsonNode item : value) {
                Integer durationSeconds = item.hasNonNull("durationSeconds")
                        ? item.get("durationSeconds").asInt()
                        : null;
                result.add(new RoadmapNodeResponse.VideoResource(
                        item.path("bvid").asText(),
                        item.path("page").asInt(),
                        item.path("title").asText(),
                        durationSeconds));
            }
            return List.copyOf(result);
        } catch (RuntimeException exception) {
            if (exception instanceof IllegalStateException) {
                throw exception;
            }
            throw invalidNodeMetadata(nodeId, "videoResources", exception);
        }
    }

    private List<String> stringList(String json, String nodeId, String field) {
        try {
            JsonNode value = objectMapper.readTree(json);
            if (value == null || !value.isArray()) {
                throw invalidNodeMetadata(nodeId, field);
            }
            List<String> result = new ArrayList<>();
            for (JsonNode item : value) {
                if (!item.isTextual()) {
                    throw invalidNodeMetadata(nodeId, field);
                }
                result.add(item.asText());
            }
            return List.copyOf(result);
        } catch (RuntimeException exception) {
            if (exception instanceof IllegalStateException) {
                throw exception;
            }
            throw invalidNodeMetadata(nodeId, field, exception);
        }
    }

    private RoadmapDisplayStatus displayStatus(UserRoadmapNodeEntity state) {
        if (state.getCompletionStatus() == CompletionStatus.COMPLETED) {
            return RoadmapDisplayStatus.COMPLETED;
        }
        if (state.getAvailabilityStatus() == AvailabilityStatus.LOCKED) {
            return RoadmapDisplayStatus.LOCKED;
        }
        if (state.getQuizStatus() == QuizStatus.FAILED
                || state.getQuizStatus() == QuizStatus.PARTIALLY_GRADED) {
            return RoadmapDisplayStatus.REVIEW_REQUIRED;
        }
        if (state.getCheckInStatus() == CheckInStatus.SUBMITTED
                && (state.getQuizStatus() == QuizStatus.NOT_GENERATED
                || state.getQuizStatus() == QuizStatus.GENERATING
                || state.getQuizStatus() == QuizStatus.EVALUATING)) {
            return RoadmapDisplayStatus.QUIZ_PENDING;
        }
        return switch (state.getLearningStatus()) {
            case NOT_STARTED -> RoadmapDisplayStatus.AVAILABLE;
            case SCHEDULED -> RoadmapDisplayStatus.SCHEDULED;
            case IN_PROGRESS -> RoadmapDisplayStatus.IN_PROGRESS;
        };
    }

    private UserRoadmapEntity currentEnrollment(String ownerId) {
        return userRoadmapRepository.findByOwnerIdAndActiveSlot(ownerId, CURRENT)
                .orElseThrow(() -> new ResourceNotFoundException("当前路线不存在"));
    }

    private RoadmapTemplateEntity template(String templateId) {
        return templateRepository.findById(templateId)
                .orElseThrow(() -> new IllegalStateException("当前路线模板不存在: " + templateId));
    }

    private static UserRoadmapNodeEntity requiredState(
            Map<String, UserRoadmapNodeEntity> states,
            String nodeId
    ) {
        UserRoadmapNodeEntity state = states.get(nodeId);
        if (state == null) {
            throw new IllegalStateException("用户路线节点状态不存在: " + nodeId);
        }
        return state;
    }

    private static Node requiredNode(
            Map<String, Node> nodes,
            String nodeId
    ) {
        Node node = nodes.get(nodeId);
        if (node == null) {
            throw new IllegalStateException("路线前置节点不存在: " + nodeId);
        }
        return node;
    }

    private static <T> Map<String, T> uniqueIndex(
            List<T> values,
            Function<T, String> key,
            String duplicateMessage
    ) {
        try {
            return values.stream().collect(Collectors.toMap(key, Function.identity()));
        } catch (IllegalStateException exception) {
            throw new IllegalStateException(duplicateMessage, exception);
        }
    }

    private static IllegalStateException invalidNodeMetadata(String nodeId, String field) {
        return new IllegalStateException("路线节点元数据无效: " + nodeId + "/" + field);
    }

    private static IllegalStateException invalidNodeMetadata(
            String nodeId,
            String field,
            RuntimeException cause
    ) {
        return new IllegalStateException("路线节点元数据无效: " + nodeId + "/" + field, cause);
    }

    private record ModuleProgress(
            int completedRequired,
            int totalRequired,
            String displayStatus
    ) { }
}
