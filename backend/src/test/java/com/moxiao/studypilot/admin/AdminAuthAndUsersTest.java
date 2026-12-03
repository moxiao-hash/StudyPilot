package com.moxiao.studypilot.admin;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.DefaultApplicationArguments;
import org.springframework.jdbc.core.JdbcTemplate;
import com.moxiao.studypilot.auth.application.AdminAccountBootstrap;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@AdminContractTest
class AdminAuthAndUsersTest extends AdminContractRequests {
    @Autowired JdbcTemplate jdbc;
    @Autowired AdminAccountBootstrap bootstrap;

    @Test
    void bootstrapsOnceAndEnforcesAdminRole() throws Exception {
        String admin = adminToken();
        String originalHash = jdbc.queryForObject("SELECT password_hash FROM app_users WHERE email = 'admin'", String.class);
        bootstrap.run(new DefaultApplicationArguments());
        assertThat(jdbc.queryForObject("SELECT password_hash FROM app_users WHERE email = 'admin'", String.class))
                .isEqualTo(originalHash);
        var me = json(request(get("/api/auth/me"), admin, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.role").value("ADMIN")).andExpect(jsonPath("$.status").value("ACTIVE")));
        String user = register("rbac@example.com");
        request(get("/api/admin/users"), user, null).andExpect(status().isForbidden());
        request(patch("/api/admin/users/" + me.path("id").asText()), admin, """
                {"role":"USER"}
                """).andExpect(status().isConflict());
        request(patch("/api/admin/users/" + me.path("id").asText()), admin, """
                {"status":"DISABLED"}
                """).andExpect(status().isConflict());
        request(delete("/api/admin/users/" + me.path("id").asText()), admin, null).andExpect(status().isConflict());
        request(get("/api/admin/users").param("role", "ADMIN").param("q", "admin"), admin, null)
                .andExpect(status().isOk()).andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.items[0].lastLoginAt").isNotEmpty());
    }

    @Test
    void revokesSessionsOnDisableAndPasswordResetAndDeletesOwnedRows() throws Exception {
        String admin = adminToken();
        String id = json(request(post("/api/admin/users"), admin, """
                {"email":"learner-one","displayName":"Initial","password":"{{SECRET_uokuxjm9}}","role":"USER"}
                """).andExpect(status().isCreated())).path("id").asText();
        String initialToken = login("learner-one", "{{SECRET_uokuxjm9}}");
        request(patch("/api/admin/users/" + id), admin, """
                {"displayName":"Updated","status":"DISABLED"}
                """).andExpect(status().isOk()).andExpect(jsonPath("$.displayName").value("Updated"));
        request(get("/api/auth/me"), initialToken, null).andExpect(status().isUnauthorized());
        loginRequest("learner-one", "{{SECRET_uokuxjm9}}").andExpect(status().isUnauthorized());
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM user_sessions WHERE user_id = ?", Long.class, id)).isZero();

        request(patch("/api/admin/users/" + id), admin, """
                {"status":"ACTIVE"}
                """).andExpect(status().isOk());
        String token = login("learner-one", "{{SECRET_uokuxjm9}}");
        request(post("/api/admin/users/" + id + "/reset-password"), admin, """
                {"password":"{{SECRET_qt8pnbp9}}"}
                """).andExpect(status().isOk());
        request(get("/api/auth/me"), token, null).andExpect(status().isUnauthorized());
        loginRequest("learner-one", "{{SECRET_uokuxjm9}}").andExpect(status().isUnauthorized());
        String updatedToken = login("learner-one", "{{SECRET_qt8pnbp9}}");
        request(post("/api/ai-models/providers"), updatedToken, """
                {"name":"Personal","baseUrl":"https://example.com/v1","activeModel":"model"}
                """).andExpect(status().isOk());
        request(get("/api/admin/users").param("q", "learner-one"), admin, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].hasCustomAiProvider").value(true));
        request(delete("/api/admin/users/" + id), admin, null).andExpect(status().isNoContent());
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM ai_model_providers WHERE owner_id = ?", Long.class, id)).isZero();
        assertThat(jdbc.queryForList("SELECT action FROM audit_logs WHERE target_id = ? ORDER BY id", String.class, id))
                .containsExactly("ADMIN_CREATE_USER", "ADMIN_UPDATE_USER", "ADMIN_UPDATE_USER", "ADMIN_RESET_PASSWORD", "ADMIN_DELETE_USER");
        request(get("/api/auth/me"), updatedToken, null).andExpect(status().isUnauthorized());
    }

    @Test
    void createsAndDemotesAnAdditionalAdministrator() throws Exception {
        String admin = adminToken();
        String account = "admin-" + UUID.randomUUID();
        String id = json(request(post("/api/admin/users"), admin, mapper.createObjectNode().put("email", account)
                .put("displayName", "Additional").put("password", "{{SECRET_gsa07en5}}").put("role", "ADMIN").toString())
                .andExpect(status().isCreated())).path("id").asText();
        String member = login(account, "{{SECRET_gsa07en5}}");
        request(get("/api/admin/users"), member, null).andExpect(status().isOk());
        request(patch("/api/admin/users/" + id), admin, """
                {"role":"USER"}
                """).andExpect(status().isOk());
        request(get("/api/admin/users"), member, null).andExpect(status().isForbidden());
        request(delete("/api/admin/users/" + id), admin, null).andExpect(status().isNoContent());
    }
}
