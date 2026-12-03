package com.moxiao.studypilot.auth.security;

import com.moxiao.studypilot.auth.domain.UserRole;
import com.moxiao.studypilot.auth.domain.UserStatus;

public record AuthenticatedUser(
        String id,
        String email,
        String displayName,
        UserRole role,
        UserStatus status
) {
    public AuthenticatedUser(String id, String email, String displayName) {
        this(id, email, displayName, UserRole.USER, UserStatus.ACTIVE);
    }
}
