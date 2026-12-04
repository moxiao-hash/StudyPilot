package com.moxiao.studypilot.agent.application;

@FunctionalInterface
public interface RateLimiter {
    AgentRateLimiter.Decision tryAcquire(String key);
}
