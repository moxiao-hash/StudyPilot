package com.moxiao.studypilot.agent.application;

import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.ClassPathResource;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;

import java.time.Duration;
import java.util.List;
import java.util.Objects;
import java.util.UUID;

public final class RedisLuaRateLimiter implements RateLimiter {
    private static final Logger LOG = LoggerFactory.getLogger(RedisLuaRateLimiter.class);
    private static final RedisScript<Long> SCRIPT = RedisScript.of(
            new ClassPathResource("redis/sliding_window_rate_limit.lua"), Long.class);

    private final StringRedisTemplate redis;
    private final MeterRegistry meters;
    private final String scope;
    private final String limit;
    private final String windowMillis;
    private final RateLimiter local;

    public RedisLuaRateLimiter(StringRedisTemplate redis, MeterRegistry meters, String scope,
            int limit, Duration window, RateLimiter local) {
        if (limit < 1 || window.toMillis() < 1) {
            throw new IllegalArgumentException("Rate limit and window must be positive");
        }
        this.redis = redis;
        this.meters = meters;
        this.scope = scope;
        this.limit = Integer.toString(limit);
        this.windowMillis = Long.toString(window.toMillis());
        this.local = local;
    }

    @Override
    public AgentRateLimiter.Decision tryAcquire(String key) {
        AgentRateLimiter.Decision decision;
        String backend = "redis";
        try {
            long retryAfter = Objects.requireNonNull(redis.execute(SCRIPT,
                    List.of("studypilot:ratelimit:" + scope + ":" + key), limit, windowMillis,
                    UUID.randomUUID().toString()));
            decision = new AgentRateLimiter.Decision(retryAfter == 0, retryAfter);
        } catch (RuntimeException error) {
            LOG.warn("Redis rate limiter unavailable for {} ({})", scope, error.getClass().getSimpleName());
            backend = "local_fallback";
            decision = local.tryAcquire(key);
        }
        meters.counter("studypilot_ratelimit", "scope", scope, "backend", backend,
                "result", decision.allowed() ? "allowed" : "rejected").increment();
        return decision;
    }
}
