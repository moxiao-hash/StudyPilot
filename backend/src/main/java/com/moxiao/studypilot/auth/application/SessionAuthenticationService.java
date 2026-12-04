package com.moxiao.studypilot.auth.application;

import com.moxiao.studypilot.auth.domain.UserStatus;
import com.moxiao.studypilot.auth.infrastructure.UserAccountJpaRepository;
import com.moxiao.studypilot.auth.infrastructure.UserSessionJpaRepository;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Autowired;

import java.time.Instant;
import java.util.Optional;

@Service
public class SessionAuthenticationService {

    private final UserSessionJpaRepository sessionRepository;
    private final UserAccountJpaRepository userRepository;

    private final AuthSessionCache cache;

    public SessionAuthenticationService(
            UserSessionJpaRepository sessionRepository,
            UserAccountJpaRepository userRepository
    ) {
        this(sessionRepository, userRepository, new NoopAuthSessionCache());
    }

    @Autowired
    public SessionAuthenticationService(UserSessionJpaRepository sessionRepository,
            UserAccountJpaRepository userRepository, AuthSessionCache cache) {
        this.cache = cache;
        this.sessionRepository = sessionRepository;
        this.userRepository = userRepository;
    }

    public Optional<AuthenticatedUser> authenticate(String rawToken) {
        String hash = SessionTokenService.hash(rawToken);
        return cache.get(hash, () -> sessionRepository.findById(hash)
                .filter(session -> session.getExpiresAt().isAfter(Instant.now()))
                .flatMap(session -> userRepository.findById(session.getUserId())
                        .filter(user -> user.getStatus() == UserStatus.ACTIVE)
                        .map(user -> new AuthSessionCache.Session(new AuthenticatedUser(
                                user.getId(), user.getEmail(), user.getDisplayName(), user.getRole(), user.getStatus()),
                                session.getExpiresAt()))))
                .filter(AuthSessionCache.Session::isValid)
                .map(AuthSessionCache.Session::user);
    }
}
