package com.moxiao.studypilot.auth.application;

import com.moxiao.studypilot.auth.api.AuthResponse;
import com.moxiao.studypilot.auth.api.UserResponse;
import com.moxiao.studypilot.auth.domain.UserStatus;
import com.moxiao.studypilot.auth.infrastructure.UserAccountEntity;
import com.moxiao.studypilot.auth.infrastructure.UserAccountJpaRepository;
import com.moxiao.studypilot.shared.error.ConflictException;
import com.moxiao.studypilot.shared.error.ForbiddenException;
import com.moxiao.studypilot.shared.error.InvalidCredentialsException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.Locale;
import java.util.UUID;

@Service
public class AuthenticationService {

    private final UserAccountJpaRepository userRepository;
    private final PasswordEncoder passwordEncoder;
    private final SessionTokenService sessionTokenService;
    private final boolean publicRegistrationEnabled;

    public AuthenticationService(
            UserAccountJpaRepository userRepository,
            PasswordEncoder passwordEncoder,
            SessionTokenService sessionTokenService,
            @Value("${studypilot.auth.public-registration-enabled:false}") boolean publicRegistrationEnabled
    ) {
        this.userRepository = userRepository;
        this.passwordEncoder = passwordEncoder;
        this.sessionTokenService = sessionTokenService;
        this.publicRegistrationEnabled = publicRegistrationEnabled;
    }

    @Transactional
    public AuthResponse register(String email, String password, String displayName) {
        if (!publicRegistrationEnabled) {
            throw new ForbiddenException("当前已关闭公开注册，请联系管理员创建账号");
        }
        String normalizedEmail = normalizeEmail(email);
        if (userRepository.existsByEmail(normalizedEmail)) {
            throw new ConflictException("该邮箱已注册");
        }
        UserAccountEntity user = userRepository.save(new UserAccountEntity(
                UUID.randomUUID().toString(),
                normalizedEmail,
                passwordEncoder.encode(password),
                displayName.trim(),
                Instant.now()
        ));
        return issueResponse(user);
    }

    @Transactional
    public AuthResponse login(String email, String password) {
        UserAccountEntity user = userRepository.findByEmailForUpdate(normalizeEmail(email))
                .orElseThrow(InvalidCredentialsException::new);
        if (user.getStatus() != UserStatus.ACTIVE || !passwordEncoder.matches(password, user.getPasswordHash())) {
            throw new InvalidCredentialsException();
        }
        user.recordLogin(Instant.now());
        return issueResponse(user);
    }

    @Transactional
    public void logout(String rawToken) {
        sessionTokenService.revoke(rawToken);
    }

    private AuthResponse issueResponse(UserAccountEntity user) {
        SessionTokenService.IssuedToken token = sessionTokenService.issue(user.getId());
        return new AuthResponse(
                token.value(),
                "Bearer",
                token.expiresAt(),
                UserResponse.from(user)
        );
    }

    private String normalizeEmail(String email) {
        return email.trim().toLowerCase(Locale.ROOT);
    }
}
