package com.moxiao.studypilot.admin;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.test.context.TestPropertySource;

import java.util.UUID;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@AdminContractTest
@TestPropertySource(properties = "studypilot.auth.public-registration-enabled=false")
class AdminUserControllerTest extends AdminContractRequests {
    @ParameterizedTest
    @ValueSource(strings = {"USER", "ADMIN"})
    void administratorCanCreateAccountsWhilePublicRegistrationIsClosed(String role) throws Exception {
        String email = "admin-created-" + UUID.randomUUID() + "@example.com";
        String password = UUID.randomUUID().toString();
        request(post("/api/admin/users"), adminToken(), """
                {"email":"%s","password":"%s","displayName":"新账号","role":"%s"}
                """.formatted(email, password, role))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.role").value(role));
        loginRequest(email, password).andExpect(status().isOk())
                .andExpect(jsonPath("$.user.role").value(role));
    }
}
