package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.agent.tool.AgentToolDescriptor;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import com.moxiao.studypilot.learning.infrastructure.LearningTaskEntity;
import com.moxiao.studypilot.learning.infrastructure.LearningTaskJpaRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * M2-J1：真实 Spring 认证链 + 真实业务 Registry/Service 集成测试。
 * 不 Mock Registry；owner 仅从 @AuthenticationPrincipal 注入，不得携带任意 owner 字段。
 */
@SpringBootTest
@AutoConfigureMockMvc
class HarnessBusinessControllerTest {

    private static final List<String> ALLOWED_TOOLS = List.of(
            "roadmap.current.get",
            "roadmap.node.get",
            "learning.tasks.list",
            "assessment.mastery.list",
            "schedule.today.get",
            "schedule.unfinished.get",
            "settings.learning.get",
            "learning.context.get",
            "assessment.wrong_questions.summary");

    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper objectMapper;
    @Autowired AgentToolRegistry registry;
    @Autowired LearningTaskJpaRepository learningTaskRepository;
    @Autowired com.moxiao.studypilot.course.application.CourseCatalogImporter courseImporter;
    @Autowired com.moxiao.studypilot.roadmap.application.RoadmapCatalogImporter roadmapImporter;
    @Autowired org.springframework.jdbc.core.JdbcTemplate jdbc;

    @Test
    void rejectsRequestsWithoutBearerToken() throws Exception {
        mockMvc.perform(get("/api/harness/business/identity"))
                .andExpect(status().isUnauthorized());
        mockMvc.perform(get("/api/harness/business/tools"))
                .andExpect(status().isUnauthorized());
        mockMvc.perform(post("/api/harness/business/tools/roadmap.current.get/invoke")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void rejectsInvalidBearerToken() throws Exception {
        mockMvc.perform(get("/api/harness/business/identity")
                        .header("Authorization", "Bearer not-a-real-token"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void identityReturnsPrincipalIdAndAllowedToolsOnly() throws Exception {
        String token = register();
        String ownerId = decodeOwnerId(token);

        mockMvc.perform(get("/api/harness/business/identity")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ownerId").value(ownerId))
                .andExpect(jsonPath("$.allowedTools").isArray())
                .andExpect(jsonPath("$.allowedTools.length()").value(ALLOWED_TOOLS.size()))
                .andExpect(jsonPath("$.allowedTools[0]").value("roadmap.current.get"));
    }

    @Test
    void toolsCatalogReturnsOnlyTheFourReadTools() throws Exception {
        String token = register();

        mockMvc.perform(get("/api/harness/business/tools")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(ALLOWED_TOOLS.size()))
                .andExpect(jsonPath("$[?(@.name=='roadmap.current.get')]").exists())
                .andExpect(jsonPath("$[?(@.name=='roadmap.node.get')]").exists())
                .andExpect(jsonPath("$[?(@.name=='learning.tasks.list')]").exists())
                .andExpect(jsonPath("$[?(@.name=='assessment.mastery.list')]").exists())
                .andExpect(jsonPath("$[?(@.name=='roadmap.node.get')].effect").value("READ"));
    }

    @Test
    void rejectsInvokeWithForgedOwnerOrExtraTopLevelFields() throws Exception {
        String token = register();

        // ownerId / requester / identity / url / effect / token 等顶层额外字段必须 400
        String[] forbidden = {"ownerId", "requester", "identity", "url", "effect", "token"};
        for (String field : forbidden) {
            mockMvc.perform(post("/api/harness/business/tools/roadmap.current.get/invoke")
                            .header("Authorization", "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"" + field + "\":\"x\",\"arguments\":{}}"))
                    .andExpect(status().isBadRequest());
        }
    }

    @Test
    void rejectsUnknownAndNonAllowedToolsWithoutSideEffects() throws Exception {
        String token = register();

        mockMvc.perform(post("/api/harness/business/tools/unknown.tool/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isNotFound());

        // WRITE / coding 工具不在白名单，显式拒绝，不调用 Registry
        mockMvc.perform(post("/api/harness/business/tools/roadmap.enroll/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isForbidden());
        mockMvc.perform(post("/api/harness/business/tools/developer.file.read/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isForbidden());
    }

    @Test
    void invokeRoadmapCurrentReturnsRealNullWhenNoEnrollment() throws Exception {
        String token = register();

        mockMvc.perform(post("/api/harness/business/tools/roadmap.current.get/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.toolName").value("roadmap.current.get"))
                .andExpect(jsonPath("$.data").isEmpty());
    }

    @Test
    void twoUsersAreIsolatedOnTaskList() throws Exception {
        LocalDate today = LocalDate.now();
        String ownerToken = register();
        String ownerId = decodeOwnerId(ownerToken);
        String otherToken = register();
        String otherId = decodeOwnerId(otherToken);

        // 通过真实业务端点为 owner 创建一条包含正式任务的 confirmed plan
        createConfirmedPlanWithTask(ownerToken, ownerId, "M2-J1 隔离任务", today);

        // owner 查询可见真实 id、status、version
        mockMvc.perform(post("/api/harness/business/tools/learning.tasks.list/invoke")
                        .header("Authorization", "Bearer " + ownerToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.toolName").value("learning.tasks.list"))
                .andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].title").value("M2-J1 隔离任务"))
                .andExpect(jsonPath("$.data[0].id").isString())
                .andExpect(jsonPath("$.data[0].status").value("TODO"))
                .andExpect(jsonPath("$.data[0].version").value(1));

        // 其他账号不可见
        mockMvc.perform(post("/api/harness/business/tools/learning.tasks.list/invoke")
                        .header("Authorization", "Bearer " + otherToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(0));
    }

    private void createConfirmedPlanWithTask(
            String bearerToken,
            String ownerId,
            String title,
            LocalDate date
    ) throws Exception {
        // 1. 创建目标
        MvcResult goalResult = mockMvc.perform(post("/api/learning-goals")
                        .header("Authorization", "Bearer " + bearerToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "title": "M2-J1 隔离目标",
                                  "targetDate": "%s",
                                  "weeklyStudyHours": 10
                                }
                                """.formatted(date.plusDays(30))))
                .andExpect(status().isCreated())
                .andReturn();
        String goalId = objectMapper.readTree(goalResult.getResponse().getContentAsString()).get("id").asText();

        // 2. 通过 internal 确认计划接口创建真实持久化任务
        mockMvc.perform(post("/internal/confirmed-learning-plans")
                        .header("X-Internal-Service-Token", "test-internal-token")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "ownerId": "%s",
                                  "goalId": "%s",
                                  "idempotencyKey": "m2j1-task-%d",
                                  "title": "M2-J1 隔离计划",
                                  "startDate": "%s",
                                  "endDate": "%s",
                                  "tasks": [
                                    {
                                      "title": "%s",
                                      "scheduledDate": "%s",
                                      "estimatedMinutes": 30
                                    }
                                  ]
                                }
                                """.formatted(
                                ownerId,
                                goalId,
                                System.nanoTime(),
                                date,
                                date.plusDays(1),
                                title,
                                date
                        )))
                .andExpect(status().isCreated());
    }

    @Test
    void rejectsMalformedArgumentsAndInvalidTypesPerSchema() throws Exception {
        String token = register();

        // roadmap.node.get 缺少必填参数 nodeId 必须报错
        mockMvc.perform(post("/api/harness/business/tools/roadmap.node.get/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isBadRequest());

        // nodeId 类型必须是 string，传 integer 必须 400
        mockMvc.perform(post("/api/harness/business/tools/roadmap.node.get/invoke")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{\"nodeId\":12345}}"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void brokenBusinessStateIsNotMisreportedAsPermissionDenied() throws Exception {
        courseImporter.importCatalog();
        roadmapImporter.importCatalog();
        String token = register();

        mockMvc.perform(post("/api/roadmap-enrollments")
                        .header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"roadmapCode\":\"studypilot-java-ai\",\"templateVersion\":2}"))
                .andExpect(status().isCreated());

        String ownerId = decodeOwnerId(token);
        jdbc.update("UPDATE user_roadmaps SET template_id=? WHERE owner_id=?",
                "00000000-0000-0000-0000-0000000000ff", ownerId);

        try {
            var response = mockMvc.perform(post("/api/harness/business/tools/roadmap.current.get/invoke")
                            .header("Authorization", "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{}"))
                    .andReturn().getResponse();
            assertThat(response.getStatus())
                    .as("底层业务异常绝不能被误报为 403 权限拒绝，实际为: %s", response.getStatus())
                    .isGreaterThanOrEqualTo(500);
        } catch (jakarta.servlet.ServletException failure) {
            assertThat(failure.getCause()).isInstanceOf(IllegalStateException.class);
        }
    }

    private String register() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "email":"harness-m2j1-%s@example.com",
                                  "password":"Password123!",
                                  "displayName":"M2 J1 业务桥用户"
                                }
                                """.formatted(UUID.randomUUID())))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode body = objectMapper.readTree(result.getResponse().getContentAsString());
        return body.get("accessToken").asText();
    }

    private String decodeOwnerId(String token) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/harness/business/identity")
                        .header("Authorization", "Bearer " + token))
                .andReturn();
        JsonNode body = objectMapper.readTree(result.getResponse().getContentAsString());
        return body.get("ownerId").asText();
    }
}
