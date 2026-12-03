package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.aimodel.ProviderModelsClient;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.ResultActions;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@AdminContractTest
class AiModelProviderResolutionTest extends AdminContractRequests {
    private static final String GLOBAL = "/api/admin/ai-models/providers";
    private static final String PERSONAL = "/api/ai-models/providers";
    private static final String GLOBAL_KEY = "{{SECRET_ab0ewm98}}";
    private static final String PERSONAL_KEY = "{{SECRET_em809e71}}";
    @MockitoBean ProviderModelsClient modelsClient;
    @Autowired JdbcTemplate jdbc;

    @Test
    void resolvesOnlyActiveConfiguredProvidersAndKeepsGlobalCredentialsPrivate() throws Exception {
        String admin = adminToken();
        String user = register("provider-owner@example.com");
        String stranger = register("provider-stranger@example.com");
        String ownerId = json(request(get("/api/auth/me"), user, null)).path("id").asText();
        request(get(PERSONAL), user, null).andExpect(status().isOk()).andExpect(jsonPath("$.effectiveSource").value("NONE"));
        mvc.perform(get("/internal/ai-models/resolve").param("ownerId", ownerId)).andExpect(status().isUnauthorized());
        String globalId = createProvider(GLOBAL, admin, "Global", "https://global.example/v1", GLOBAL_KEY);
        assertThat(jdbc.queryForObject("SELECT api_key_ciphertext FROM ai_model_providers WHERE id = ?", String.class, globalId))
                .isNotBlank().doesNotContain(GLOBAL_KEY);
        request(get(PERSONAL), user, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.effectiveSource").value("GLOBAL_DEFAULT"))
                .andExpect(jsonPath("$.globalDefault.name").value("Global"))
                .andExpect(jsonPath("$.globalDefault.baseUrl").doesNotExist())
                .andExpect(jsonPath("$.globalDefault.maskedKey").doesNotExist())
                .andExpect(jsonPath("$.globalDefault.apiKey").doesNotExist())
                .andExpect(jsonPath("$.providers").isEmpty());
        resolve(ownerId).andExpect(jsonPath("$.apiKey").value(GLOBAL_KEY)).andExpect(jsonPath("$.source").value("GLOBAL_DEFAULT"));

        String personalId = createProvider(PERSONAL, user, "Personal", "https://personal.example/v1", PERSONAL_KEY);
        resolve(ownerId).andExpect(jsonPath("$.source").value("USER")).andExpect(jsonPath("$.apiKey").value(PERSONAL_KEY))
                .andExpect(jsonPath("$.reasoningEffort").value("high")).andExpect(jsonPath("$.contextWindow").value(64000))
                .andExpect(jsonPath("$.maxTokens").value(2048));
        request(post(PERSONAL + "/" + personalId + "/activate"), stranger, null).andExpect(status().isNotFound());
        request(post(PERSONAL + "/fetch-models"), user, """
                {"providerId":"%s","baseUrl":"https://different.example/v1"}
                """.formatted(personalId)).andExpect(status().isBadRequest());
        when(modelsClient.fetch("https://personal.example/v1", PERSONAL_KEY)).thenReturn(List.of("test-model"));
        request(post(PERSONAL + "/fetch-models"), user, """
                {"providerId":"%s"}
                """.formatted(personalId)).andExpect(status().isOk()).andExpect(jsonPath("$.models[0]").value("test-model"));
        verify(modelsClient).fetch("https://personal.example/v1", PERSONAL_KEY);
        request(post(PERSONAL + "/use-default"), user, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.effectiveSource").value("GLOBAL_DEFAULT"));
        request(post(PERSONAL + "/" + personalId + "/activate"), user, null).andExpect(status().isOk());
        request(post(PERSONAL), user, """
                {"id":"%s","name":"Moved","baseUrl":"https://different.example/v1","activeModel":"test-model"}
                """.formatted(personalId)).andExpect(status().isOk()).andExpect(jsonPath("$.provider.keyConfigured").value(false));
        resolve(ownerId).andExpect(jsonPath("$.source").value("GLOBAL_DEFAULT"));
        request(delete(GLOBAL + "/" + globalId), admin, null).andExpect(status().isOk());
        resolve(ownerId).andExpect(jsonPath("$.configured").value(false)).andExpect(jsonPath("$.source").value("NONE"));
    }

    @Test
    void rejectsPrivateModelDiscoveryDestinationsBeforeOpeningConnection() {
        assertThatThrownBy(() -> new ProviderModelsClient(mapper).fetch("https://127.0.0.1/v1", null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    private String createProvider(String path, String token, String name, String url, String key) throws Exception {
        return json(request(post(path), token, """
                {"name":"%s","baseUrl":"%s","activeModel":"test-model","apiKey":"%s","activate":true,
                 "models":[{"id":"test-model","reasoningEffort":"high","contextWindow":64000,"maxTokens":2048}]}
                """.formatted(name, url, key)).andExpect(status().isOk())
                .andExpect(jsonPath("$.provider.apiKey").doesNotExist())
                .andExpect(jsonPath("$.provider.keyConfigured").value(true))).path("activeProviderId").asText();
    }

    private ResultActions resolve(String ownerId) throws Exception {
        return mvc.perform(get("/internal/ai-models/resolve").param("ownerId", ownerId)
                        .header("X-Internal-Service-Token", "test-internal-token"))
                .andExpect(status().isOk());
    }
}
