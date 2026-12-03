package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.aicredential.application.DefaultCredentialStatusClient;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import tools.jackson.databind.JsonNode;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@AdminContractTest
class AdminAiModelControllerTest extends AdminContractRequests {
    @Autowired AgentToolRegistry registry;
    @MockitoBean DefaultCredentialStatusClient legacyStatus;

    @Test
    void toolReportsEffectiveProviderWithoutExposingGlobalCredentials() throws Exception {
        when(legacyStatus.fetch()).thenReturn(new DefaultCredentialStatusClient.DefaultStatuses(
                "Legacy", "legacy-model", new DefaultCredentialStatusClient.SafeStatus(true, "old-model-mask"),
                new DefaultCredentialStatusClient.SafeStatus(true, "old-search-mask"), true));
        String user = register("agent-ai-" + UUID.randomUUID() + "@example.com");
        String ownerId = json(request(get("/api/auth/me"), user, null)).path("id").asText();
        String globalKey = UUID.randomUUID().toString();
        String globalUrl = "https://global-must-stay-private.example/v1";
        request(post("/api/admin/ai-models/providers"), adminToken(), """
                {"name":"Global Provider","baseUrl":"%s","activeModel":"global-model","apiKey":"%s","activate":true}
                """.formatted(globalUrl, globalKey)).andExpect(status().isOk());

        JsonNode global = assertEffective(ownerId, "GLOBAL_DEFAULT", "Global Provider", "global-model");
        assertThat(global.toString()).doesNotContain(globalKey, globalUrl, globalKey.substring(globalKey.length() - 4),
                "old-model-mask", "old-search-mask", "apiKey", "maskedKey", "baseUrl");
        assertThat(global.path("tavilyConfigured").asBoolean()).isTrue();

        request(post("/api/ai-models/providers"), user, """
                {"name":"Personal Provider","baseUrl":"https://personal.example/v1","activeModel":"personal-model",
                 "apiKey":"%s","activate":true}
                """.formatted(UUID.randomUUID())).andExpect(status().isOk());
        assertEffective(ownerId, "USER", "Personal Provider", "personal-model");
        request(post("/api/ai-models/providers/use-default"), user, null).andExpect(status().isOk());
        assertEffective(ownerId, "GLOBAL_DEFAULT", "Global Provider", "global-model");
    }

    private JsonNode assertEffective(String ownerId, String source, String provider, String model) {
        JsonNode result = registry.invoke("settings.ai_status.get",
                new AgentToolInvocationRequest(ownerId, null, mapper.createObjectNode())).data();
        assertThat(result.path("modelProvider").asText()).isEqualTo(provider);
        assertThat(result.path("modelName").asText()).isEqualTo(model);
        assertThat(result.path("modelConfigured").asBoolean()).isTrue();
        assertThat(result.path("modelSource").asText()).isEqualTo(source);
        return result;
    }
}
