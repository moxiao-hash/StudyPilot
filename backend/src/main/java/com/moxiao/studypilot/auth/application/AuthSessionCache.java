package com.moxiao.studypilot.auth.application;

import com.moxiao.studypilot.auth.security.AuthenticatedUser;

import java.time.Instant;
import java.util.Optional;
import java.util.function.Supplier;

public interface AuthSessionCache {
    Optional<Session> get(String tokenHash, Supplier<Optional<Session>> load);

    void evictToken(String tokenHash);

    void evictUser(String userId);

    record Session(AuthenticatedUser user, Instant expiresAt) {
        boolean isValid() {
            return expiresAt.isAfter(Instant.now());
        }
    }
}
