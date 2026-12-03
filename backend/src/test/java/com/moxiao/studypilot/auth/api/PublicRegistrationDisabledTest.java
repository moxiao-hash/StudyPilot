package com.moxiao.studypilot.auth.api;

import com.moxiao.studypilot.auth.infrastructure.UserAccountEntity;
import com.moxiao.studypilot.auth.infrastructure.UserAccountJpaRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;

import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
@TestPropertySource(properties = "studypilot.auth.public-registration-enabled=false")
class PublicRegistrationDisabledTest {
    @Autowired MockMvc mvc;
    @Autowired UserAccountJpaRepository users;
    @Autowired PasswordEncoder passwordEncoder;

    @Test
    void rejectsPublicRegistrationWithoutCreatingAnAccountAndAllowsExistingUsersToLogIn() throws Exception {
        String email = "closed-registration-" + UUID.randomUUID() + "@example.com";
        String password = UUID.randomUUID().toString();
        mvc.perform(post("/api/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"email":"%s","password":"%s","displayName":"新用户"}
                                """.formatted(email, password)))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.status").value(403))
                .andExpect(jsonPath("$.message").value("当前已关闭公开注册，请联系管理员创建账号"));
        assertThat(users.existsByEmail(email)).isFalse();

        String existingEmail = "existing-" + email;
        users.save(new UserAccountEntity(UUID.randomUUID().toString(), existingEmail,
                passwordEncoder.encode(password), "现有用户", Instant.now()));
        mvc.perform(post("/api/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"email":"%s","password":"%s"}
                                """.formatted(existingEmail, password)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.user.email").value(existingEmail))
                .andExpect(jsonPath("$.accessToken").isNotEmpty());
    }
}
