package com.moxiao.studypilot.auth.application;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Component;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Locale;
import java.util.UUID;

@Component
public class AdminAccountBootstrap implements ApplicationRunner {
    private final JdbcTemplate jdbc;
    private final PasswordEncoder passwordEncoder;
    private final String username;
    private final String password;
    private final String displayName;

    public AdminAccountBootstrap(JdbcTemplate jdbc, PasswordEncoder passwordEncoder,
            @Value("${studypilot.admin.default-username:admin}") String username,
            @Value("${studypilot.admin.default-password:}") String password,
            @Value("${studypilot.admin.default-display-name:系统管理员}") String displayName) {
        this.jdbc = jdbc;
        this.passwordEncoder = passwordEncoder;
        this.username = username.strip().toLowerCase(Locale.ROOT);
        this.password = password.isEmpty() ? "admin123" : password;
        this.displayName = displayName;
    }

    @Override
    public void run(ApplicationArguments args) {
        if (exists()) {
            return;
        }
        Timestamp now = Timestamp.from(Instant.now());
        try {
            jdbc.update("""
                    INSERT INTO app_users (id, email, password_hash, display_name, role, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'ADMIN', 'ACTIVE', ?, ?)
                    """, UUID.randomUUID().toString(), username, passwordEncoder.encode(password), displayName, now, now);
        } catch (DuplicateKeyException exception) {
            if (!exists()) {
                throw exception;
            }
        }
    }

    private boolean exists() {
        return jdbc.queryForObject("SELECT COUNT(*) FROM app_users WHERE email = ?", Long.class, username) > 0;
    }
}
