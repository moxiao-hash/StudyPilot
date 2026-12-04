package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.auth.application.AuthSessionCache;
import com.moxiao.studypilot.auth.application.NoopAuthSessionCache;
import com.moxiao.studypilot.auth.domain.UserRole;
import com.moxiao.studypilot.shared.cache.AfterCommit;
import org.springframework.beans.factory.annotation.Autowired;
import com.moxiao.studypilot.auth.domain.UserStatus;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

@Service
public class AdminUsers {
    private static final String SUMMARY = """
            SELECT u.id, u.email, u.display_name, u.role, u.status, u.created_at, u.last_login_at,
                   EXISTS (SELECT 1 FROM ai_model_providers p WHERE p.owner_id = u.id) AS has_custom_provider,
                   (SELECT t.title FROM user_roadmaps r JOIN roadmap_templates t ON t.id = r.template_id
                    WHERE r.owner_id = u.id AND r.active_slot = 'CURRENT') AS roadmap_title,
                   (SELECT COUNT(*) FROM learning_tasks l WHERE l.owner_id = u.id) AS task_count
            FROM app_users u WHERE 1 = 1
            """;
    private static final RowMapper<User> USER_ROW = (rs, row) -> new User(rs.getString("id"), rs.getString("email"),
            rs.getString("display_name"), UserRole.valueOf(rs.getString("role")),
            UserStatus.valueOf(rs.getString("status")), rs.getTimestamp("created_at").toInstant(),
            rs.getTimestamp("last_login_at") == null ? null : rs.getTimestamp("last_login_at").toInstant(),
            rs.getBoolean("has_custom_provider"), rs.getString("roadmap_title"), rs.getLong("task_count"));

    private final JdbcTemplate jdbc;
    private final PasswordEncoder encoder;
    private final AdminAudit audit;
    private final UserDataDeletion deletion;

    private final AuthSessionCache cache;

    public AdminUsers(JdbcTemplate jdbc, PasswordEncoder encoder, AdminAudit audit, UserDataDeletion deletion) {
        this(jdbc, encoder, audit, deletion, new NoopAuthSessionCache());
    }

    @Autowired
    public AdminUsers(JdbcTemplate jdbc, PasswordEncoder encoder, AdminAudit audit, UserDataDeletion deletion,
            AuthSessionCache cache) {
        this.cache = cache;
        this.jdbc = jdbc;
        this.encoder = encoder;
        this.audit = audit;
        this.deletion = deletion;
    }

    @Transactional(readOnly = true)
    public Page list(String q, UserRole role, UserStatus status) {
        StringBuilder sql = new StringBuilder(SUMMARY);
        List<Object> params = new ArrayList<>();
        if (q != null && !q.isBlank()) {
            String value = "%" + q.strip().toLowerCase(Locale.ROOT)
                    .replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%";
            sql.append(" AND (LOWER(u.email) LIKE ? ESCAPE '!' OR LOWER(u.display_name) LIKE ? ESCAPE '!')");
            params.addAll(List.of(value, value));
        }
        if (role != null) {
            sql.append(" AND u.role = ?");
            params.add(role.name());
        }
        if (status != null) {
            sql.append(" AND u.status = ?");
            params.add(status.name());
        }
        List<User> items = jdbc.query(sql.append(" ORDER BY u.created_at, u.id").toString(), USER_ROW, params.toArray());
        return new Page(items, items.size());
    }

    @Transactional
    public User create(String actor, AdminUserController.Create request) {
        String id = UUID.randomUUID().toString();
        UserStatus status = request.status() == null ? UserStatus.ACTIVE : request.status();
        try {
            jdbc.update("""
                    INSERT INTO app_users (id, email, display_name, password_hash, role, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """, id, request.email().toLowerCase(Locale.ROOT), request.displayName().strip(),
                    encode(request.password()), request.role().name(), status.name());
        } catch (DuplicateKeyException exception) {
            throw new ConflictException("该账号已存在");
        }
        audit.record(actor, "ADMIN_CREATE_USER", "USER", id);
        return get(id);
    }

    @Transactional
    public User patch(String actor, String id, AdminUserController.Patch request) {
        List<String> active = lockActiveAdmins(actor);
        lockAccount(id);
        User existing = get(id);
        UserRole role = request.role() == null ? existing.role() : request.role();
        UserStatus status = request.status() == null ? existing.status() : request.status();
        if (role != UserRole.ADMIN || status != UserStatus.ACTIVE) {
            checkRemoval(actor, id, active);
        }
        String name = request.displayName() == null ? existing.displayName() : request.displayName().strip();
        if (name.isEmpty()) {
            throw new IllegalArgumentException("昵称不能为空");
        }
        jdbc.update("UPDATE app_users SET display_name = ?, role = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                name, role.name(), status.name(), id);
        if (status == UserStatus.DISABLED) {
            revokeSessions(id);
        }
        audit.record(actor, "ADMIN_UPDATE_USER", "USER", id);
        AfterCommit.run(() -> cache.evictUser(id));
        return get(id);
    }

    @Transactional
    public User resetPassword(String actor, String id, String password) {
        lockAccount(id);
        jdbc.update("UPDATE app_users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", encode(password), id);
        revokeSessions(id);
        audit.record(actor, "ADMIN_RESET_PASSWORD", "USER", id);
        AfterCommit.run(() -> cache.evictUser(id));
        return get(id);
    }

    @Transactional
    public void delete(String actor, String id) {
        List<String> active = lockActiveAdmins(actor);
        lockAccount(id);
        checkRemoval(actor, id, active);
        try {
            deletion.delete(id);
            jdbc.update("DELETE FROM app_users WHERE id = ?", id);
        } catch (DataIntegrityViolationException exception) {
            throw new ConflictException("该用户的数据仍被其他记录引用");
        }
        audit.record(actor, "ADMIN_DELETE_USER", "USER", id);
        AfterCommit.run(() -> cache.evictUser(id));
    }

    private String encode(String password) {
        if (password.getBytes(StandardCharsets.UTF_8).length > 72) {
            throw new IllegalArgumentException("密码不能超过 72 字节");
        }
        return encoder.encode(password);
    }

    private List<String> lockActiveAdmins(String actor) {
        List<String> ids = jdbc.queryForList(
                "SELECT id FROM app_users WHERE role = 'ADMIN' AND status = 'ACTIVE' ORDER BY id FOR UPDATE", String.class);
        if (!ids.contains(actor)) {
            throw new AccessDeniedException("管理员权限已失效");
        }
        return ids;
    }

    private void checkRemoval(String actor, String id, List<String> active) {
        if (actor.equals(id)) {
            throw new ConflictException("不能移除自己的管理员权限、禁用或删除自己");
        }
        if (active.size() == 1 && active.contains(id)) {
            throw new ConflictException("必须保留至少一名活跃管理员");
        }
    }

    private void lockAccount(String id) {
        if (jdbc.queryForList("SELECT id FROM app_users WHERE id = ? FOR UPDATE", String.class, id).isEmpty()) {
            throw new ResourceNotFoundException("用户不存在");
        }
    }

    private User get(String id) {
        return jdbc.queryForObject(SUMMARY + " AND u.id = ?", USER_ROW, id);
    }

    private void revokeSessions(String id) {
        jdbc.update("DELETE FROM user_sessions WHERE user_id = ?", id);
    }

    public record User(String id, String email, String displayName, UserRole role, UserStatus status,
            Instant createdAt, Instant lastLoginAt, boolean hasCustomAiProvider, String activeRoadmapTitle, long taskCount) {}

    public record Page(List<User> items, int total) {}
}
