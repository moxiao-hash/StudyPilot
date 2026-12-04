package com.moxiao.studypilot.agent.application;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;

import java.time.Duration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class RedisLuaRateLimiterTest {
    @Test
    void redisErrorsUseTheSameLocalWindowAndRecordFallbackDecisions() {
        var redis = mock(StringRedisTemplate.class);
        var meters = new SimpleMeterRegistry();
        Duration window = Duration.ofMinutes(1);
        var limiter = new RedisLuaRateLimiter(redis, meters, "agent_all", 1, window, new AgentRateLimiter(1, window));
        when(redis.execute(any(RedisScript.class), anyList(), anyString(), anyString(), anyString()))
                .thenThrow(new RedisConnectionFailureException("test Redis unavailable"));

        assertThat(limiter.tryAcquire("one").allowed()).isTrue();
        assertThat(limiter.tryAcquire("one").allowed()).isFalse();
        assertThat(limiter.tryAcquire("two").allowed()).isTrue();
        assertThat(meters.counter("studypilot_ratelimit", "scope", "agent_all", "backend", "local_fallback",
                "result", "rejected").count()).isEqualTo(1);
    }
}
