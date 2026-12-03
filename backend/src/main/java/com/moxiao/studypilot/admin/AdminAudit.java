package com.moxiao.studypilot.admin;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
public class AdminAudit {
    private final JdbcTemplate jdbc;

    public AdminAudit(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public void record(String actor, String action, String type, String targetId) {
        jdbc.update("""
                INSERT INTO audit_logs (owner_id, action, target_type, target_id, details, created_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, actor, action, type, targetId.substring(0, Math.min(targetId.length(), 36)), targetId);
    }
}
