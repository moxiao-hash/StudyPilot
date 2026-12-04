package com.moxiao.studypilot.roadmap.admin;

import com.moxiao.studypilot.roadmap.application.RoadmapCatalogCache;

import com.moxiao.studypilot.admin.AdminAudit;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.core.io.Resource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;
import tools.jackson.databind.JsonNode;

import java.net.URI;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.UUID;

@Service
public class AdminResourceService {
    private static final String SELECT = "SELECT * FROM roadmap_resources WHERE 1 = 1";
    private static final String ORDERING = " ORDER BY sort_order, created_at, id";
    private static final RowMapper<Stored> ROW = (rs, row) -> new Stored(view(rs), rs.getString("file_storage_key"));

    private final JdbcTemplate jdbc;
    private final RoadmapResourceStorage storage;
    private final AdminAudit audit;
    private final RoadmapCatalogCache cache;

    AdminResourceService(JdbcTemplate jdbc, RoadmapResourceStorage storage, AdminAudit audit,
            RoadmapCatalogCache cache) {
        this.cache = cache;
        this.jdbc = jdbc;
        this.storage = storage;
        this.audit = audit;
    }

    @Transactional(readOnly = true)
    public List<View> list(String templateId, String stageId, String moduleId, String nodeId, Type type, String q) {
        List<Object> args = new ArrayList<>();
        StringBuilder sql = new StringBuilder(SELECT);
        filter(sql, args, "template_id", templateId);
        filter(sql, args, "stage_id", stageId);
        filter(sql, args, "module_id", moduleId);
        filter(sql, args, "node_id", nodeId);
        filter(sql, args, "resource_type", type == null ? null : type.name());
        if (q != null && !q.isBlank()) {
            String term = "%" + q.strip().toLowerCase(Locale.ROOT)
                    .replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%";
            sql.append(" AND (LOWER(title) LIKE ? ESCAPE '!' OR LOWER(description) LIKE ? ESCAPE '!')");
            args.addAll(List.of(term, term));
        }
        return jdbc.query(sql.append(ORDERING).toString(), (rs, row) -> view(rs), args.toArray());
    }

    public List<NodeResource> enabledForNode(String nodeId) {
        return jdbc.query(SELECT + " AND node_id = ? AND enabled = TRUE" + ORDERING,
                (rs, row) -> new NodeResource(rs.getString("id"), rs.getString("title"), rs.getString("resource_type"),
                        rs.getString("description"), rs.getString("url"), rs.getString("original_filename"),
                        rs.getString("content_type"), rs.getObject("file_size_bytes", Long.class), downloadUrl(rs)), nodeId);
    }

    @Transactional
    public View create(String actor, JsonNode request) {
        return insert(actor, fields(request, null), null, null);
    }

    @Transactional
    public View upload(String actor, Fields fields, MultipartFile file) {
        return insert(actor, fields, file, storage.store(file));
    }

    @Transactional
    public View patch(String actor, String id, JsonNode request) {
        Stored stored = find(id, true);
        Fields fields = fields(request, stored.view());
        validate(fields, stored.key() != null);
        Scope scope = resolveScope(fields.templateId(), fields.stageId(), fields.moduleId(), fields.nodeId());
        jdbc.update("""
                UPDATE roadmap_resources SET template_id = ?, stage_id = ?, module_id = ?, node_id = ?, title = ?,
                    resource_type = ?, description = ?, url = ?, sort_order = ?, enabled = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """, scope.templateId(), scope.stageId(), scope.moduleId(), scope.nodeId(), fields.title().strip(),
                fields.resourceType().name(), fields.description(), fields.url(), fields.sortOrder(), fields.enabled(), id);
        audit.record(actor, "ADMIN_UPDATE_RESOURCE", "ROADMAP_RESOURCE", id);
        cache.evictNodeResourcesAfterCommit(stored.view().nodeId());
        if (!Objects.equals(stored.view().nodeId(), scope.nodeId())) {
            cache.evictNodeResourcesAfterCommit(scope.nodeId());
        }
        return find(id, false).view();
    }

    @Transactional
    public void delete(String actor, String id) {
        Stored stored = find(id, true);
        jdbc.update("DELETE FROM roadmap_resources WHERE id = ?", id);
        storage.deleteAfterCommit(stored.key());
        audit.record(actor, "ADMIN_DELETE_RESOURCE", "ROADMAP_RESOURCE", id);
        cache.evictNodeResourcesAfterCommit(stored.view().nodeId());
    }

    public Download download(String id) {
        Stored stored = find(id, false);
        if (!stored.view().enabled() || stored.key() == null) {
            throw new ResourceNotFoundException("资源文件不存在");
        }
        return new Download(stored.view().originalFilename(), stored.view().contentType(), storage.load(stored.key()));
    }

    private View insert(String actor, Fields fields, MultipartFile file, String key) {
        validate(fields, file != null);
        Scope scope = resolveScope(fields.templateId(), fields.stageId(), fields.moduleId(), fields.nodeId());
        String id = UUID.randomUUID().toString();
        String filename = null;
        String mime = null;
        Long bytes = null;
        if (file != null) {
            filename = Objects.toString(file.getOriginalFilename(), "").replace('\\', '/');
            filename = filename.substring(filename.lastIndexOf('/') + 1).replaceAll("\\p{Cntrl}", "").strip();
            if (filename.isBlank() || filename.equals(".") || filename.equals("..")) {
                filename = "resource";
            }
            mime = file.getContentType();
            bytes = file.getSize();
            checkLength(filename, 255, "文件名");
            checkLength(mime, 120, "文件类型");
        }
        try {
            jdbc.update("""
                    INSERT INTO roadmap_resources (id, template_id, stage_id, module_id, node_id, title,
                        resource_type, description, url, file_storage_key, original_filename, content_type,
                        file_size_bytes, sort_order, enabled, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """, id, scope.templateId(), scope.stageId(), scope.moduleId(), scope.nodeId(), fields.title().strip(),
                    fields.resourceType().name(), fields.description(), fields.url(), key, filename, mime,
                    bytes, fields.sortOrder(), fields.enabled(), actor);
        } catch (DataIntegrityViolationException exception) {
            throw new ConflictException("资源的关联记录已变化");
        }
        audit.record(actor, file == null ? "ADMIN_CREATE_RESOURCE" : "ADMIN_UPLOAD_RESOURCE", "ROADMAP_RESOURCE", id);
        cache.evictNodeResourcesAfterCommit(scope.nodeId());
        return find(id, false).view();
    }

    private static void validate(Fields fields, boolean uploaded) {
        if (fields.title() == null || fields.title().isBlank()) {
            throw new IllegalArgumentException("资源标题不能为空");
        }
        checkLength(fields.title(), 200, "资源标题");
        checkLength(fields.description(), 2000, "资源描述");
        checkLength(fields.url(), 2048, "资源 URL");
        if (fields.sortOrder() < 0) {
            throw new IllegalArgumentException("资源排序不能小于零");
        }
        if (fields.resourceType() == Type.FILE && !uploaded) {
            throw new IllegalArgumentException("FILE 资源需要上传文件");
        }
        if (fields.url() != null && !fields.url().isBlank()) {
            URI uri = URI.create(fields.url());
            if (uri.getHost() == null || uri.getUserInfo() != null
                    || !("https".equalsIgnoreCase(uri.getScheme()) || "http".equalsIgnoreCase(uri.getScheme()))) {
                throw new IllegalArgumentException("资源 URL 必须使用 HTTP 或 HTTPS");
            }
        }
    }

    private Scope resolveScope(String template, String stage, String module, String node) {
        if (node != null) {
            Scope actual = jdbc.query("SELECT template_id, stage_id, module_id FROM roadmap_nodes WHERE id = ?",
                    (rs, row) -> new Scope(rs.getString(1), rs.getString(2), rs.getString(3), node), node).stream()
                    .findFirst().orElseThrow(() -> new ResourceNotFoundException("关联节点不存在"));
            sameScope(template, actual.templateId());
            sameScope(stage, actual.stageId());
            sameScope(module, actual.moduleId());
            return actual;
        }
        if (module != null) {
            Scope actual = jdbc.query("SELECT template_id, stage_id FROM roadmap_modules WHERE id = ?",
                    (rs, row) -> new Scope(rs.getString(1), rs.getString(2), module, null), module).stream()
                    .findFirst().orElseThrow(() -> new ResourceNotFoundException("关联模块不存在"));
            sameScope(template, actual.templateId());
            sameScope(stage, actual.stageId());
            return actual;
        }
        if (stage != null) {
            String actual = jdbc.queryForList("SELECT template_id FROM roadmap_stages WHERE id = ?", String.class, stage)
                    .stream().findFirst().orElseThrow(() -> new ResourceNotFoundException("关联阶段不存在"));
            sameScope(template, actual);
            return new Scope(actual, stage, null, null);
        }
        if (template != null && jdbc.queryForList("SELECT id FROM roadmap_templates WHERE id = ?", String.class, template).isEmpty()) {
            throw new ResourceNotFoundException("关联路线不存在");
        }
        return new Scope(template, null, null, null);
    }

    private static void sameScope(String requested, String actual) {
        if (requested != null && !requested.equals(actual)) {
            throw new IllegalArgumentException("资源关联的路线、阶段、模块与节点不一致");
        }
    }

    private static void checkLength(String value, int max, String label) {
        if (value != null && value.length() > max) {
            throw new IllegalArgumentException(label + "超出长度上限");
        }
    }

    private Stored find(String id, boolean lock) {
        return jdbc.query(SELECT + " AND id = ?" + (lock ? " FOR UPDATE" : ""), ROW, id).stream().findFirst()
                .orElseThrow(() -> new ResourceNotFoundException("资源不存在"));
    }

    private static Fields fields(JsonNode request, View existing) {
        if (!request.isObject()) {
            throw new IllegalArgumentException("资源请求必须为对象");
        }
        String type = text(request, "resourceType", existing == null ? null : existing.resourceType().name());
        if (type == null) {
            throw new IllegalArgumentException("请选择资源类型");
        }
        boolean moved = request.has("templateId") || request.has("stageId") || request.has("moduleId") || request.has("nodeId");
        return new Fields(text(request, "title", existing == null ? null : existing.title()), Type.valueOf(type),
                text(request, "description", existing == null ? null : existing.description()),
                text(request, "url", existing == null ? null : existing.url()),
                id(request, "templateId", existing == null || moved ? null : existing.templateId()),
                id(request, "stageId", existing == null || moved ? null : existing.stageId()),
                id(request, "moduleId", existing == null || moved ? null : existing.moduleId()),
                id(request, "nodeId", existing == null || moved ? null : existing.nodeId()),
                AdminRoadmapFields.integer(request, "sortOrder", existing == null ? 0 : existing.sortOrder(), 0),
                AdminRoadmapFields.bool(request, "enabled", existing == null || existing.enabled()));
    }

    private static String id(JsonNode request, String field, String fallback) {
        String value = text(request, field, fallback);
        return value == null || value.isBlank() ? null : value.strip();
    }

    private static String text(JsonNode request, String field, String fallback) {
        JsonNode value = request.get(field);
        if (value == null) {
            return fallback;
        }
        if (value.isNull()) {
            return null;
        }
        if (!value.isTextual()) {
            throw new IllegalArgumentException(field + " 必须是字符串");
        }
        return value.asText().strip();
    }

    private static void filter(StringBuilder sql, List<Object> args, String column, String value) {
        if (value != null && !value.isBlank()) {
            sql.append(" AND ").append(column).append(" = ?");
            args.add(value);
        }
    }

    private static View view(ResultSet rs) throws SQLException {
        return new View(rs.getString("id"), rs.getString("template_id"), rs.getString("stage_id"), rs.getString("module_id"),
                rs.getString("node_id"), rs.getString("title"), Type.valueOf(rs.getString("resource_type")),
                rs.getString("description"), rs.getString("url"), rs.getString("original_filename"), rs.getString("content_type"),
                rs.getObject("file_size_bytes", Long.class), downloadUrl(rs), rs.getInt("sort_order"), rs.getBoolean("enabled"),
                rs.getString("created_by"), rs.getTimestamp("created_at").toInstant(), rs.getTimestamp("updated_at").toInstant());
    }

    private static String downloadUrl(ResultSet rs) throws SQLException {
        return rs.getString("file_storage_key") == null ? null : "/api/resources/" + rs.getString("id") + "/download";
    }

    public enum Type { FILE, LINK, VIDEO, DOCUMENT, NOTE }

    public record Fields(String title, Type resourceType, String description, String url, String templateId, String stageId,
            String moduleId, String nodeId, int sortOrder, boolean enabled) {}

    public record View(String id, String templateId, String stageId, String moduleId, String nodeId, String title,
            Type resourceType, String description, String url, String originalFilename, String contentType, Long fileSizeBytes,
            String downloadUrl, int sortOrder, boolean enabled, String createdBy, Instant createdAt, Instant updatedAt) {}

    public record NodeResource(String id, String title, String resourceType, String description, String url,
            String originalFilename, String contentType, Long fileSizeBytes, String downloadUrl) {}

    public record Download(String filename, String contentType, Resource content) {}

    private record Scope(String templateId, String stageId, String moduleId, String nodeId) {}

    private record Stored(View view, String key) {}
}
