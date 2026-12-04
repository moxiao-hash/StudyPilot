package com.moxiao.studypilot.roadmap.admin;

import com.moxiao.studypilot.roadmap.application.RoadmapCatalogCache;

import com.moxiao.studypilot.admin.AdminAudit;
import com.moxiao.studypilot.roadmap.application.RoadmapCatalogValidator;
import com.moxiao.studypilot.roadmap.domain.RoadmapPublicationStatus;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ObjectNode;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

import static com.moxiao.studypilot.roadmap.admin.AdminRoadmapFields.*;

@Service
public class AdminRoadmapService {
    private static final String TEMPLATES = """
            SELECT t.*,
                (SELECT COUNT(*) FROM roadmap_stages s WHERE s.template_id = t.id) AS stage_count,
                (SELECT COUNT(*) FROM roadmap_modules m WHERE m.template_id = t.id) AS module_count,
                (SELECT COUNT(*) FROM roadmap_nodes n WHERE n.template_id = t.id) AS node_count,
                (SELECT COUNT(*) FROM roadmap_resources r WHERE r.template_id = t.id) AS resource_count,
                (SELECT COUNT(*) FROM user_roadmaps e WHERE e.template_id = t.id) AS enrollment_count
            FROM roadmap_templates t
            """;

    private final JdbcTemplate jdbc;
    private final ObjectMapper mapper;
    private final AdminResourceService resources;
    private final AdminAudit audit;
    private final RoadmapCatalogCache cache;
    private final RoadmapCatalogValidator graph = new RoadmapCatalogValidator();

    AdminRoadmapService(JdbcTemplate jdbc, ObjectMapper mapper, AdminResourceService resources, AdminAudit audit,
            RoadmapCatalogCache cache) {
        this.cache = cache;
        this.jdbc = jdbc;
        this.mapper = mapper;
        this.resources = resources;
        this.audit = audit;
    }

    @Transactional(readOnly = true)
    public List<Template> list() {
        return jdbc.query(TEMPLATES + " ORDER BY roadmap_code, template_version DESC", this::templateRow);
    }

    @Transactional(readOnly = true)
    public Tree tree(String templateId) {
        Template template = template(templateId);
        List<AdminResourceService.View> allResources = resources.list(templateId, null, null, null, null, null);
        Map<String, List<AdminResourceService.View>> byNode = group(allResources, AdminResourceService.View::nodeId);
        Map<String, List<String>> prerequisites = prerequisites(templateId);
        Map<String, List<Node>> byModule = group(jdbc.query("""
                SELECT * FROM roadmap_nodes WHERE template_id = ? ORDER BY node_order, id
                """, (rs, row) -> nodeRow(rs, prerequisites, byNode), templateId), Node::moduleId);
        Map<String, List<Module>> byStage = group(jdbc.query("""
                SELECT * FROM roadmap_modules WHERE template_id = ? ORDER BY module_order, id
                """, (rs, row) -> moduleRow(rs, byModule), templateId), Module::stageId);
        List<Stage> stages = jdbc.query("""
                SELECT * FROM roadmap_stages WHERE template_id = ? ORDER BY stage_order, id
                """, (rs, row) -> stageRow(rs, byStage, byModule), templateId);
        return new Tree(template, stages, allResources);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Template saveTemplate(String actor, String id, JsonNode request) {
        requireObject(request);
        Template old = id == null ? null : template(lockTemplate(id));
        String code = text(request, "roadmapCode", old == null ? null : old.roadmapCode(), 80, true);
        int version = integer(request, "templateVersion", old == null ? 1 : old.templateVersion(), 1);
        String title = text(request, "title", old == null ? null : old.title(), 180, true);
        String description = text(request, "description", old == null ? "" : old.description(), 2000, false);
        String status = RoadmapPublicationStatus.valueOf(text(request, "publicationStatus",
                old == null ? "DRAFT" : old.publicationStatus(), 20, true)).name();
        if (old == null) {
            id = id();
            write("""
                    INSERT INTO roadmap_templates (id, roadmap_code, template_version, title, description,
                        publication_status, content_checksum, managed_by_admin, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'admin', TRUE, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """, id, code, version, title, description, status);
        } else {
            write("""
                    UPDATE roadmap_templates SET roadmap_code = ?, template_version = ?, title = ?, description = ?,
                       publication_status = ?, managed_by_admin = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = ?
                    """, code, version, title, description, status, id);
        }
        record(actor, old == null ? "CREATE" : "UPDATE", "ROADMAP", id);
        cache.evictTemplateAfterCommit(id);
        return template(id);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Stage saveStage(String actor, String parent, String id, JsonNode request) {
        requireObject(request);
        String templateId = lockTemplate(id == null ? parent : parentTemplate("roadmap_stages", id));
        Stage old = id == null ? null : stage(id);
        String code = code(request, "stageCode", old == null ? null : old.stageCode(), 80);
        int order = order(request, "stageOrder", old == null ? nextOrder("roadmap_stages", "template_id", templateId, "stage_order") : old.stageOrder());
        String title = text(request, "title", old == null ? null : old.title(), 180, true);
        String description = text(request, "description", old == null ? "" : old.description(), 2000, false);
        String graduation = text(request, "graduationProjectTitle", old == null ? "" : old.graduationProjectTitle(), 240, false);
        if (old == null) {
            id = id();
            write("""
                    INSERT INTO roadmap_stages (id, template_id, stage_code, stage_order, title, description, graduation_project_title)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, id, templateId, code, order, title, description, graduation);
        } else {
            write("""
                    UPDATE roadmap_stages SET stage_code = ?, stage_order = ?, title = ?, description = ?,
                        graduation_project_title = ? WHERE id = ?
                    """, code, order, title, description, graduation, id);
        }
        markManaged(templateId);
        record(actor, old == null ? "CREATE" : "UPDATE", "STAGE", id);
        cache.evictTemplateAfterCommit(templateId);
        return stage(id);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Module saveModule(String actor, String parent, String id, JsonNode request) {
        requireObject(request);
        String templateId = lockTemplate(id == null ? parentTemplate("roadmap_stages", parent) : parentTemplate("roadmap_modules", id));
        Module old = id == null ? null : module(id);
        String stageId = old == null ? stage(parent).id() : old.stageId();
        String code = code(request, "moduleCode", old == null ? null : old.moduleCode(), 100);
        int order = order(request, "moduleOrder", old == null ? nextOrder("roadmap_modules", "stage_id", stageId, "module_order") : old.moduleOrder());
        String title = text(request, "title", old == null ? null : old.title(), 180, true);
        String description = text(request, "description", old == null ? "" : old.description(), 2000, false);
        if (old == null) {
            id = id();
            write("""
                    INSERT INTO roadmap_modules (id, template_id, stage_id, module_code, module_order, title, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, id, templateId, stageId, code, order, title, description);
        } else {
            write("UPDATE roadmap_modules SET module_code = ?, module_order = ?, title = ?, description = ? WHERE id = ?",
                    code, order, title, description, id);
        }
        markManaged(templateId);
        record(actor, old == null ? "CREATE" : "UPDATE", "MODULE", id);
        cache.evictTemplateAfterCommit(templateId);
        return module(id);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Node saveNode(String actor, String parent, String id, JsonNode request) {
        requireObject(request);
        String templateId = lockTemplate(id == null ? parentTemplate("roadmap_modules", parent) : parentTemplate("roadmap_nodes", id));
        Node old = id == null ? null : node(templateId, id);
        Module module = old == null ? module(parent) : null;
        String stageId = old == null ? module.stageId() : old.stageId();
        String moduleId = old == null ? module.id() : old.moduleId();
        String code = code(request, "nodeCode", old == null ? null : old.nodeCode(), 100);
        int order = order(request, "nodeOrder", old == null ? nextOrder("roadmap_nodes", "stage_id", stageId, "node_order") : old.nodeOrder());
        String title = text(request, "title", old == null ? null : old.title(), 180, true);
        int estimated = integer(request, "estimatedMinutes", old == null ? 0 : old.estimatedMinutes(), 0);
        int practice = integer(request, "practiceMinutes", old == null ? 0 : old.practiceMinutes(), 0);
        String difficulty = text(request, "difficulty", old == null ? "MEDIUM" : old.difficulty(), 20, true);
        if (!Set.of("EASY", "MEDIUM", "HARD").contains(difficulty)) {
            throw invalid("difficulty");
        }
        boolean required = bool(request, request.has("required") ? "required" : "requiredNode", old == null || old.required());
        String objectives = listJson(request, "objectives", old == null ? null : old.objectives());
        String highFrequency = listJson(request, "highFrequency", old == null ? null : old.highFrequency());
        String mistakes = listJson(request, "commonMistakes", old == null ? null : old.commonMistakes());
        String keywords = listJson(request, "searchKeywords", old == null ? null : old.searchKeywords());
        JsonNode videos = json(request, "videoResources", old == null ? null : old.videoResources(), mapper.createArrayNode());
        JsonNode quiz = json(request, "quizBlueprint", old == null ? null : old.quizBlueprint(), mapper.createArrayNode());
        JsonNode artifact = json(request, "artifactRequirement", old == null ? null : old.artifactRequirement(),
                mapper.createObjectNode().put("required", false).put("description", "").put("evaluationMode", "PRESENCE"));
        validateNodeJson(videos, quiz, artifact);
        List<String> edges = request.has("prerequisiteNodeIds") ? strings(request.get("prerequisiteNodeIds"), "prerequisiteNodeIds")
                : old == null ? List.of() : old.prerequisiteNodeIds();
        if (old == null) {
            id = id();
            write("""
                    INSERT INTO roadmap_nodes (id, template_id, stage_id, module_id, node_code, node_order, title,
                        estimated_minutes, practice_minutes, difficulty, required_node, objectives_json, high_frequency_json,
                        common_mistakes_json, search_keywords_json, video_resources_json, quiz_blueprint_json, artifact_requirement_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, id, templateId, stageId, moduleId, code, order, title, estimated, practice, difficulty,
                    required, objectives, highFrequency, mistakes, keywords, videos.toString(), quiz.toString(), artifact.toString());
        } else {
            write("""
                    UPDATE roadmap_nodes SET node_code = ?, node_order = ?, title = ?, estimated_minutes = ?,
                        practice_minutes = ?, difficulty = ?, required_node = ?, objectives_json = ?, high_frequency_json = ?,
                        common_mistakes_json = ?, search_keywords_json = ?, video_resources_json = ?, quiz_blueprint_json = ?,
                        artifact_requirement_json = ? WHERE id = ?
                    """, code, order, title, estimated, practice, difficulty, required, objectives, highFrequency,
                    mistakes, keywords, videos.toString(), quiz.toString(), artifact.toString(), id);
        }
        if (old == null || request.has("prerequisiteNodeIds")) {
            replacePrerequisites(templateId, id, edges);
        }
        if (old == null) {
            addEnrollmentNodes(templateId, id, artifact.path("required").asBoolean());
        } else if (old.artifactRequirement().path("required").asBoolean() != artifact.path("required").asBoolean()) {
            updateArtifactRequirement(id, artifact.path("required").asBoolean());
        }
        if (old == null || request.has("prerequisiteNodeIds")) {
            updateAvailability(id);
        }
        markManaged(templateId);
        record(actor, old == null ? "CREATE" : "UPDATE", "NODE", id);
        cache.evictTemplateAfterCommit(templateId);
        return node(templateId, id);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public void deleteTemplate(String actor, String id) {
        lockTemplate(id);
        if (jdbc.queryForObject("SELECT COUNT(*) FROM user_roadmaps WHERE template_id = ?", Long.class, id) > 0) {
            throw new ConflictException("已有学员报名，不能删除路线");
        }
        deleteNodes("template_id", id);
        write("DELETE FROM roadmap_modules WHERE template_id = ?", id);
        write("DELETE FROM roadmap_stages WHERE template_id = ?", id);
        write("DELETE FROM roadmap_templates WHERE id = ?", id);
        record(actor, "DELETE", "ROADMAP", id);
        cache.evictTemplateAfterCommit(id);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public void deleteStage(String actor, String id) {
        String templateId = lockTemplate(parentTemplate("roadmap_stages", id));
        stage(id);
        deleteNodes("stage_id", id);
        write("DELETE FROM roadmap_modules WHERE stage_id = ?", id);
        write("DELETE FROM roadmap_stages WHERE id = ?", id);
        markManaged(templateId);
        record(actor, "DELETE", "STAGE", id);
        cache.evictTemplateAfterCommit(templateId);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public void deleteModule(String actor, String id) {
        String templateId = lockTemplate(parentTemplate("roadmap_modules", id));
        module(id);
        deleteNodes("module_id", id);
        write("DELETE FROM roadmap_modules WHERE id = ?", id);
        markManaged(templateId);
        record(actor, "DELETE", "MODULE", id);
        cache.evictTemplateAfterCommit(templateId);
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public void deleteNode(String actor, String id) {
        String templateId = lockTemplate(parentTemplate("roadmap_nodes", id));
        node(templateId, id);
        deleteNodes("id", id);
        markManaged(templateId);
        record(actor, "DELETE", "NODE", id);
        cache.evictTemplateAfterCommit(templateId);
    }

    private void deleteNodes(String column, String id) {
        String selection = "SELECT id FROM roadmap_nodes WHERE " + column + " = ?";
        if (jdbc.queryForObject("SELECT COUNT(*) FROM user_roadmap_nodes WHERE node_id IN (" + selection + ")", Long.class, id) > 0) {
            throw new ConflictException("节点已有学员学习记录，不能删除");
        }
        jdbc.update("DELETE FROM roadmap_node_prerequisites WHERE node_id IN (" + selection + ") OR prerequisite_node_id IN ("
                + selection + ")", id, id);
        jdbc.update("DELETE FROM legacy_lesson_roadmap_mappings WHERE node_id IN (" + selection + ")", id);
        List<String> deletedNodes = jdbc.queryForList(selection, String.class, id);
        write("DELETE FROM roadmap_nodes WHERE " + column + " = ?", id);
        cache.evictNodeResourcesAfterCommit(deletedNodes);
    }

    private void replacePrerequisites(String templateId, String nodeId, List<String> edges) {
        Map<String, List<String>> all = prerequisites(templateId);
        all.put(nodeId, edges);
        graph.validate(jdbc.queryForList("SELECT id FROM roadmap_nodes WHERE template_id = ?", String.class, templateId)
                .stream().map(id -> new RoadmapCatalogValidator.Node(id, all.getOrDefault(id, List.of()))).toList());
        jdbc.update("DELETE FROM roadmap_node_prerequisites WHERE node_id = ?", nodeId);
        jdbc.batchUpdate("INSERT INTO roadmap_node_prerequisites (id, template_id, node_id, prerequisite_node_id) VALUES (?, ?, ?, ?)",
                edges.stream().map(edge -> new Object[]{id(), templateId, nodeId, edge}).toList());
    }

    private void addEnrollmentNodes(String templateId, String nodeId, boolean artifactRequired) {
        List<Object[]> values = jdbc.query("SELECT id, owner_id FROM user_roadmaps WHERE template_id = ?",
                (rs, row) -> new Object[]{id(), rs.getString(1), nodeId, rs.getString(2), templateId,
                        artifactRequired ? "MISSING" : "NOT_REQUIRED"}, templateId);
        jdbc.batchUpdate("""
                INSERT INTO user_roadmap_nodes (id, user_roadmap_id, node_id, owner_id, template_id, availability_status,
                    learning_status, check_in_status, quiz_status, artifact_status, completion_status, updated_at)
                VALUES (?, ?, ?, ?, ?, 'AVAILABLE', 'NOT_STARTED', 'MISSING', 'NOT_GENERATED', ?, 'INCOMPLETE', CURRENT_TIMESTAMP)
                """, values);
    }

    private void updateAvailability(String nodeId) {
        for (Availability update : jdbc.query("""
                SELECT n.id, CASE WHEN EXISTS (
                    SELECT 1 FROM roadmap_node_prerequisites p
                    JOIN user_roadmap_nodes required_node ON required_node.user_roadmap_id = n.user_roadmap_id
                        AND required_node.node_id = p.prerequisite_node_id
                    WHERE p.node_id = n.node_id AND required_node.completion_status <> 'COMPLETED'
                ) THEN 'LOCKED' ELSE 'AVAILABLE' END AS availability
                FROM user_roadmap_nodes n WHERE n.node_id = ? AND n.completion_status <> 'COMPLETED'
                """, (rs, row) -> new Availability(rs.getString(1), rs.getString(2)), nodeId)) {
            jdbc.update("""
                    UPDATE user_roadmap_nodes SET availability_status = ?, updated_at = CURRENT_TIMESTAMP, row_version = row_version + 1
                    WHERE id = ? AND availability_status <> ? AND completion_status <> 'COMPLETED'
                    """, update.status(), update.id(), update.status());
        }
    }

    private void updateArtifactRequirement(String id, boolean required) {
        jdbc.update("""
                UPDATE user_roadmap_nodes SET artifact_status = ?, updated_at = CURRENT_TIMESTAMP, row_version = row_version + 1
                WHERE node_id = ? AND artifact_status = ? AND completion_status <> 'COMPLETED'
                """, required ? "MISSING" : "NOT_REQUIRED", id, required ? "NOT_REQUIRED" : "MISSING");
    }

    private Map<String, List<String>> prerequisites(String templateId) {
        Map<String, List<String>> edges = new HashMap<>();
        jdbc.query("SELECT node_id, prerequisite_node_id FROM roadmap_node_prerequisites WHERE template_id = ? ORDER BY prerequisite_node_id",
                rs -> {
                    edges.computeIfAbsent(rs.getString(1), ignored -> new ArrayList<>()).add(rs.getString(2));
                }, templateId);
        return edges;
    }

    private String parentTemplate(String table, String id) {
        return jdbc.queryForList("SELECT template_id FROM " + table + " WHERE id = ?", String.class, id)
                .stream().findFirst().orElseThrow(AdminRoadmapService::notFound);
    }

    private String lockTemplate(String id) {
        return jdbc.queryForList("SELECT id FROM roadmap_templates WHERE id = ? FOR UPDATE", String.class, id)
                .stream().findFirst().orElseThrow(AdminRoadmapService::notFound);
    }

    private void markManaged(String templateId) {
        jdbc.update("UPDATE roadmap_templates SET managed_by_admin = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = ?", templateId);
    }

    private void record(String actor, String operation, String kind, String id) {
        audit.record(actor, "ADMIN_" + operation + "_" + kind, kind, id);
    }

    private void write(String sql, Object... params) {
        try {
            jdbc.update(sql, params);
        } catch (DataIntegrityViolationException exception) {
            throw new ConflictException("路线编号、顺序或关联记录存在冲突");
        }
    }

    private int nextOrder(String table, String parent, String id, String ordering) {
        return jdbc.queryForObject("SELECT COALESCE(MAX(" + ordering + "), 0) + 1 FROM " + table + " WHERE " + parent + " = ?",
                Integer.class, id);
    }

    private Template template(String id) {
        return jdbc.query(TEMPLATES + " WHERE t.id = ?", this::templateRow, id).stream().findFirst()
                .orElseThrow(AdminRoadmapService::notFound);
    }

    private Stage stage(String id) {
        return jdbc.query("SELECT * FROM roadmap_stages WHERE id = ?", (rs, row) -> stageRow(rs, Map.of(), Map.of()), id)
                .stream().findFirst().orElseThrow(AdminRoadmapService::notFound);
    }

    private Module module(String id) {
        return jdbc.query("SELECT * FROM roadmap_modules WHERE id = ?", (rs, row) -> moduleRow(rs, Map.of()), id)
                .stream().findFirst().orElseThrow(AdminRoadmapService::notFound);
    }

    private Node node(String templateId, String id) {
        Map<String, List<String>> prerequisites = prerequisites(templateId);
        var byNode = Map.of(id, resources.list(null, null, null, id, null, null));
        return jdbc.query("SELECT * FROM roadmap_nodes WHERE id = ?", (rs, row) -> nodeRow(rs, prerequisites, byNode), id)
                .stream().findFirst().orElseThrow(AdminRoadmapService::notFound);
    }

    private Template templateRow(ResultSet rs, int row) throws SQLException {
        return new Template(rs.getString("id"), rs.getString("roadmap_code"), rs.getInt("template_version"),
                rs.getString("title"), rs.getString("description"), rs.getString("publication_status"), rs.getBoolean("managed_by_admin"),
                rs.getLong("stage_count"), rs.getLong("module_count"), rs.getLong("node_count"), rs.getLong("resource_count"),
                rs.getLong("enrollment_count"), rs.getTimestamp("updated_at").toInstant());
    }

    private Stage stageRow(ResultSet rs, Map<String, List<Module>> modules, Map<String, List<Node>> nodes) throws SQLException {
        String id = rs.getString("id");
        List<Node> legacyNodes = nodes.getOrDefault("", List.of()).stream().filter(node -> id.equals(node.stageId())).toList();
        return new Stage(id, rs.getString("template_id"), rs.getString("stage_code"), rs.getInt("stage_order"),
                rs.getString("title"), rs.getString("description"), rs.getString("graduation_project_title"),
                modules.getOrDefault(id, List.of()), legacyNodes);
    }

    private Module moduleRow(ResultSet rs, Map<String, List<Node>> nodes) throws SQLException {
        String id = rs.getString("id");
        return new Module(id, rs.getString("template_id"), rs.getString("stage_id"), rs.getString("module_code"),
                rs.getInt("module_order"), rs.getString("title"), rs.getString("description"), nodes.getOrDefault(id, List.of()));
    }

    private Node nodeRow(ResultSet rs, Map<String, List<String>> edges, Map<String, List<AdminResourceService.View>> resourcesByNode)
            throws SQLException {
        String id = rs.getString("id");
        return new Node(id, rs.getString("template_id"), rs.getString("stage_id"), rs.getString("module_id"),
                rs.getString("node_code"), rs.getInt("node_order"), rs.getString("title"), rs.getInt("estimated_minutes"),
                rs.getInt("practice_minutes"), rs.getString("difficulty"), rs.getBoolean("required_node"),
                readJson(rs, "objectives_json"), readJson(rs, "high_frequency_json"), readJson(rs, "common_mistakes_json"),
                readJson(rs, "search_keywords_json"), readJson(rs, "video_resources_json"), readJson(rs, "artifact_requirement_json"),
                readJson(rs, "quiz_blueprint_json"), edges.getOrDefault(id, List.of()), resourcesByNode.getOrDefault(id, List.of()));
    }

    private JsonNode readJson(ResultSet rs, String column) throws SQLException {
        String value = rs.getString(column);
        return value == null ? mapper.createArrayNode() : mapper.readTree(value);
    }

    private static <T> Map<String, List<T>> group(List<T> values, Function<T, String> key) {
        return values.stream().collect(Collectors.groupingBy(value -> java.util.Objects.toString(key.apply(value), "")));
    }

    private String listJson(JsonNode request, String field, JsonNode existing) {
        JsonNode value = json(request, field, existing, mapper.createArrayNode());
        if (request.has(field)) {
            strings(value, field);
        }
        return value.toString();
    }

    private static JsonNode json(JsonNode request, String key, JsonNode existing, JsonNode fallback) {
        return request.has(key) ? request.get(key) : existing == null ? fallback : existing;
    }

    private static void validateNodeJson(JsonNode videos, JsonNode quiz, JsonNode artifact) {
        if (!videos.isArray()) {
            throw invalid("videoResources");
        }
        for (JsonNode video : videos) {
            if (!video.isObject() || !video.path("bvid").isTextual() || video.path("bvid").asText().isBlank()
                    || !video.path("page").isIntegralNumber() || video.path("page").asInt() < 1
                    || !video.path("title").isTextual() || (video.hasNonNull("durationSeconds")
                        && (!video.path("durationSeconds").isIntegralNumber() || video.path("durationSeconds").asInt() < 0))) {
                throw invalid("videoResources");
            }
        }
        if (!quiz.isArray()) {
            throw invalid("quizBlueprint");
        }
        for (JsonNode blueprint : quiz) {
            if (!(blueprint.isTextual() && !blueprint.asText().isBlank())
                    && !(blueprint.isObject() && blueprint.path("prompt").isTextual() && !blueprint.path("prompt").asText().isBlank()
                        && (!blueprint.has("timeSensitive") || blueprint.path("timeSensitive").isBoolean()))) {
                throw invalid("quizBlueprint");
            }
        }
        if (!artifact.isObject() || !artifact.path("required").isBoolean() || !artifact.path("description").isTextual()
                || !Set.of("PRESENCE", "AI_RUBRIC").contains(artifact.path("evaluationMode").asText())) {
            throw invalid("artifactRequirement");
        }
    }

    private static String code(JsonNode request, String field, String fallback, int max) {
        return text(request, request.has(field) ? field : "code", fallback, max, true);
    }

    private static int order(JsonNode request, String field, int fallback) {
        return integer(request, request.has(field) ? field : "order", fallback, 1);
    }

    private static void requireObject(JsonNode request) {
        if (!(request instanceof ObjectNode)) {
            throw new IllegalArgumentException("路线请求必须为对象");
        }
    }

    private static String id() {
        return UUID.randomUUID().toString();
    }

    private static ResourceNotFoundException notFound() {
        return new ResourceNotFoundException("路线记录不存在");
    }

    public record Template(String id, String roadmapCode, int templateVersion, String title, String description,
            String publicationStatus, boolean managedByAdmin, long stageCount, long moduleCount, long nodeCount,
            long resourceCount, long enrollmentCount, Instant updatedAt) {}

    public record Stage(String id, String templateId, String stageCode, int stageOrder, String title, String description,
            String graduationProjectTitle, List<Module> modules, List<Node> nodes) {}

    public record Module(String id, String templateId, String stageId, String moduleCode, int moduleOrder,
            String title, String description, List<Node> nodes) {}

    public record Node(String id, String templateId, String stageId, String moduleId, String nodeCode, int nodeOrder,
            String title, int estimatedMinutes, int practiceMinutes, String difficulty, boolean required,
            JsonNode objectives, JsonNode highFrequency, JsonNode commonMistakes, JsonNode searchKeywords,
            JsonNode videoResources, JsonNode artifactRequirement, JsonNode quizBlueprint, List<String> prerequisiteNodeIds,
            List<AdminResourceService.View> resources) {}

    public record Tree(Template template, List<Stage> stages, List<AdminResourceService.View> resources) {}

    private record Availability(String id, String status) {}
}
