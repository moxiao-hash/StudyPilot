package com.moxiao.studypilot.auth.api;

import jakarta.validation.constraints.Size;
import jakarta.validation.constraints.NotBlank;

public record LoginRequest(
        @NotBlank @Size(max = 255)
        String email,

        @NotBlank
        String password
) {
}
