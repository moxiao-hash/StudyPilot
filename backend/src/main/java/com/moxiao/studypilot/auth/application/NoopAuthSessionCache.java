package com.moxiao.studypilot.auth.application;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.util.Optional;
import java.util.function.Supplier;

@Component
@ConditionalOnProperty(name = "studypilot.redis.enabled", havingValue = "false", matchIfMissing = true)
public class NoopAuthSessionCache implements AuthSessionCache {
    @Override
    public Optional<Session> get(String tokenHash, Supplier<Optional<Session>> load) {
        return load.get();
    }

    @Override
    public void evictToken(String tokenHash) {
    }

    @Override
    public void evictUser(String userId) {
    }
}
