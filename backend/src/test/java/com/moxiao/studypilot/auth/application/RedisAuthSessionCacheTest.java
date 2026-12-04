package com.moxiao.studypilot.auth.application;

import com.moxiao.studypilot.auth.infrastructure.UserAccountJpaRepository;
import com.moxiao.studypilot.auth.infrastructure.UserSessionJpaRepository;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.time.Instant;
import java.util.Arrays;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class RedisAuthSessionCacheTest {
    private final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    private final ObjectMapper json = new ObjectMapper();
    private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
    private final RedisAuthSessionCache cache = new RedisAuthSessionCache(redis, json, meters,
            Duration.ofMinutes(5), Duration.ZERO, Duration.ofSeconds(30), Duration.ZERO);

    @Test
    void cacheHitSkipsBothTablesAndNegativeHitSkipsSessionLookup() {
        var sessions = mock(UserSessionJpaRepository.class);
        var users = mock(UserAccountJpaRepository.class);
        var service = new SessionAuthenticationService(sessions, users, cache);
        var session = new AuthSessionCache.Session(new AuthenticatedUser("user", "student@example.test", "Student"),
                Instant.now().plusSeconds(60));
        when(redis.execute(any(RedisScript.class), anyList(), anyString(), anyString()))
                .thenReturn(Arrays.asList("", json.writeValueAsString(session)))
                .thenReturn(Arrays.asList("", "__NULL__"));

        assertThat(service.authenticate("known")).contains(session.user());
        assertThat(service.authenticate("invalid")).isEmpty();
        verifyNoInteractions(sessions, users);
        assertThat(meters.counter("studypilot_auth_cache", "result", "hit").count()).isEqualTo(1);
        assertThat(meters.counter("studypilot_auth_cache", "result", "negative_hit").count()).isEqualTo(1);
    }

    @Test
    void missingTokenStoresShortSentinelAndConnectionFailureLoadsFromDatabase() {
        when(redis.execute(any(RedisScript.class), anyList(), anyString(), anyString()))
                .thenReturn(Arrays.asList("", null)).thenThrow(new RedisConnectionFailureException("test Redis unavailable"));
        assertThat(cache.get("missing", Optional::empty)).isEmpty();
        verify(redis).execute(any(RedisScript.class), anyList(), eq(""), eq("__NULL__"), eq("30000"));

        var session = new AuthSessionCache.Session(new AuthenticatedUser("user", "student@example.test", "Student"),
                Instant.now().plusSeconds(60));
        assertThat(cache.get("known", () -> Optional.of(session))).contains(session);
        assertThat(meters.counter("studypilot_auth_cache", "result", "error_fallback").count()).isEqualTo(1);
    }
}
