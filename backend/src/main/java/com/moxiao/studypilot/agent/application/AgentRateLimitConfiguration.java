package com.moxiao.studypilot.agent.application;

import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.core.StringRedisTemplate;

import java.time.Duration;

@Configuration(proxyBeanMethods = false)
class AgentRateLimitConfiguration {
    @Bean
    AgentRateLimitFilter agentRateLimitFilter(ObjectProvider<StringRedisTemplate> redisProvider,
            MeterRegistry meters,
            @Value("${studypilot.redis.enabled:false}") boolean redisEnabled,
            @Value("${studypilot.agent.ratelimit.all-agent-requests:30}") int all,
            @Value("${studypilot.agent.ratelimit.model-requests:10}") int model,
            @Value("${studypilot.agent.ratelimit.global-agent-requests:300}") int global,
            @Value("${studypilot.agent.ratelimit.window:1m}") Duration window) {
        StringRedisTemplate redis = redisEnabled ? redisProvider.getObject() : null;
        return new AgentRateLimitFilter(
                limiter(redis, meters, "agent_all", all, window),
                limiter(redis, meters, "agent_model", model, window),
                global > 0 ? limiter(redis, meters, "global", global, window) : null);
    }

    private RateLimiter limiter(StringRedisTemplate redis, MeterRegistry meters, String scope,
            int limit, Duration window) {
        RateLimiter local = new AgentRateLimiter(limit, window);
        if (redis != null) {
            return new RedisLuaRateLimiter(redis, meters, scope, limit, window, local);
        }
        return key -> {
            AgentRateLimiter.Decision decision = local.tryAcquire(key);
            meters.counter("studypilot_ratelimit", "scope", scope, "backend", "local_fallback",
                    "result", decision.allowed() ? "allowed" : "rejected").increment();
            return decision;
        };
    }
}
