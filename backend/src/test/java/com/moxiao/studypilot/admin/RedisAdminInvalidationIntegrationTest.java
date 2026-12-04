package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.auth.application.AuthSessionCache;
import com.moxiao.studypilot.auth.application.SessionTokenService;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import com.moxiao.studypilot.shared.cache.LocalRedis;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIf;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.time.Instant;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@AdminContractTest
@EnabledIf("redisAvailable")
class RedisAdminInvalidationIntegrationTest extends AdminContractRequests {
    private static LocalRedis server;
    @Autowired StringRedisTemplate redis;
    @Autowired AuthSessionCache sessions;

    static boolean redisAvailable() {
        return LocalRedis.available();
    }

    @DynamicPropertySource
    static void redisSettings(DynamicPropertyRegistry registry) throws Exception {
        server = new LocalRedis();
        registry.add("studypilot.redis.enabled", () -> true);
        registry.add("spring.data.redis.host", () -> "127.0.0.1");
        registry.add("spring.data.redis.port", server::port);
        registry.add("studypilot.observability.prometheus-public", () -> true);
    }

    @AfterAll
    static void stopRedis() throws Exception {
        if (server != null) server.close();
    }

    @Test
    void logoutAndAdminDisableClearPreviouslyCachedSessions() throws Exception {
        String email = "cache-admin@example.test";
        String learner = register(email);
        String second = login(email, "{{SECRET_n4mwd7dw}}");
        String userId = json(request(get("/api/auth/me"), learner, null).andExpect(status().isOk())).path("id").asText();
        request(get("/api/auth/me"), second, null).andExpect(status().isOk());
        assertThat(redis.hasKey(key(learner))).isTrue();
        assertThat(redis.hasKey(key(second))).isTrue();

        request(post("/api/auth/logout"), learner, null).andExpect(status().isNoContent());
        assertThat(redis.hasKey(key(learner))).isFalse();
        request(get("/api/auth/me"), learner, null).andExpect(status().isUnauthorized());
        assertThat(redis.opsForValue().get(key(learner))).isEqualTo("__NULL__");

        request(patch("/api/admin/users/" + userId), adminToken(), """
                {"status":"DISABLED"}
                """).andExpect(status().isOk());
        assertThat(redis.hasKey(key(second))).isFalse();
        assertThat(redis.hasKey("studypilot:auth:user-tokens:" + userId)).isFalse();
        request(get("/api/auth/me"), second, null).andExpect(status().isUnauthorized());
        request(get("/api/auth/me"), second, null).andExpect(status().isUnauthorized());
        request(get("/actuator/prometheus"), null, null).andExpect(status().isOk())
                .andExpect(content().string(org.hamcrest.Matchers.containsString("studypilot_auth_cache_total")));
    }

    @Test
    void invalidationDuringADatabaseReadPreventsStaleSessionRefill() {
        var user = new AuthenticatedUser("racing-user", "race@example.test", "Learner");
        var session = new AuthSessionCache.Session(user, Instant.now().plusSeconds(90));
        sessions.get("racing-session", () -> {
            sessions.evictUser(user.id());
            return Optional.of(session);
        });
        assertThat(redis.hasKey("studypilot:auth:token:racing-session")).isFalse();
        assertThat(sessions.get("racing-session", Optional::empty)).isEmpty();
    }

    @Test
    void adminTemplateAndResourceEditsReplacePreviouslyCachedRoadmap() throws Exception {
        String admin = adminToken();
        String learner = register("roadmap-cache@example.test");
        String template = create("/api/admin/roadmaps", admin, """
                {"roadmapCode":"redis-test","title":"Original","publicationStatus":"PUBLISHED"}
                """);
        String stage = create("/api/admin/roadmaps/" + template + "/stages", admin, """
                {"stageCode":"one","title":"Stage One"}
                """);
        String module = create("/api/admin/stages/" + stage + "/modules", admin, """
                {"moduleCode":"intro","title":"Intro"}
                """);
        String node = create("/api/admin/modules/" + module + "/nodes", admin, """
                {"nodeCode":"first","title":"First"}
                """);
        request(post("/api/roadmap-enrollments"), learner, """
                {"roadmapCode":"redis-test","templateVersion":1}
                """).andExpect(status().isCreated());
        var map = "/api/roadmaps/current/map";
        var nodePath = "/api/roadmaps/current/nodes/" + node;
        request(get(map), learner, null).andExpect(status().isOk()).andExpect(jsonPath("$.title").value("Original"));
        request(get(nodePath), learner, null).andExpect(status().isOk()).andExpect(jsonPath("$.resources").isEmpty());
        assertThat(redis.hasKey("studypilot:roadmap:template:" + template)).isTrue();
        assertThat(redis.hasKey("studypilot:roadmap:node-resources:" + node)).isTrue();

        request(patch("/api/admin/roadmaps/" + template), admin, """
                {"title":"Edited"}
                """).andExpect(status().isOk());
        create("/api/admin/resources", admin, """
                {"nodeId":"%s","title":"Added","resourceType":"LINK","url":"https://example.test"}
                """.formatted(node));
        request(get(map), learner, null).andExpect(status().isOk()).andExpect(jsonPath("$.title").value("Edited"));
        request(get(nodePath), learner, null).andExpect(status().isOk()).andExpect(jsonPath("$.resources[0].title").value("Added"));
    }

    private String create(String path, String admin, String body) throws Exception {
        return json(request(post(path), admin, body).andExpect(status().isCreated())).path("id").asText();
    }

    private String key(String raw) {
        return "studypilot:auth:token:" + SessionTokenService.hash(raw);
    }
}
