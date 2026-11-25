package com.moxiao.studypilot.agent.api;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDate;
import java.util.UUID;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.not;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class HarnessCrudBridgeControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ObjectMapper objectMapper;

    @Test
    void createAndReadToolsExecuteDirectlyWithoutApprovalOrPreGrant() throws Exception {
        String token = registerUser();

        // 1. 「增」：直接创建学习目标（免审批、无需预授权）
        MvcResult goalRes = invokeDirect(token, "learning.goal.create", """
                {
                  "title": "掌握 Spring Cloud 微服务架构",
                  "targetDate": "%s",
                  "weeklyStudyHours": 12
                }
                """.formatted(LocalDate.now().plusDays(45)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.toolName").value("learning.goal.create"))
                .andExpect(jsonPath("$.data.title").value("掌握 Spring Cloud 微服务架构"))
                .andExpect(jsonPath("$.data.weeklyStudyHours").value(12))
                .andReturn();
        String goalId = objectMapper.readTree(goalRes.getResponse().getContentAsString())
                .path("data").path("id").asText();

        // 2. 「增」：直接创建并激活学习计划（免审批）
        MvcResult planRes = invokeDirect(token, "learning.plan.create", """
                {
                  "goalId": "%s",
                  "title": "微服务四周实战计划",
                  "startDate": "%s",
                  "endDate": "%s"
                }
                """.formatted(goalId, LocalDate.now(), LocalDate.now().plusDays(28)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.title").value("微服务四周实战计划"))
                .andExpect(jsonPath("$.data.status").value("CONFIRMED"))
                .andReturn();
        String planId = objectMapper.readTree(planRes.getResponse().getContentAsString())
                .path("data").path("id").asText();

        // 3. 「增」：直接向计划添加学习任务（免审批）
        invokeDirect(token, "learning.task.create", """
                {
                  "planId": "%s",
                  "title": "实现 OpenFeign 熔断降级练习",
                  "scheduledDate": "%s",
                  "estimatedMinutes": 45,
                  "knowledgePoint": "OpenFeign 与 Resilience4j"
                }
                """.formatted(planId, LocalDate.now()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.title").value("实现 OpenFeign 熔断降级练习"))
                .andExpect(jsonPath("$.data.knowledgePoint").value("OpenFeign 与 Resilience4j"));

        // 4. 「增」：直接导入文本学习资料（免审批）
        invokeDirect(token, "materials.text.import", """
                {
                  "title": "Spring 事务传播机制速查笔记",
                  "content": "REQUIRED、REQUIRES_NEW 与 NESTED 的核心区别整理。",
                  "category": "PERSONAL_NOTE",
                  "privacyLevel": "NORMAL"
                }
                """)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.title").value("Spring 事务传播机制速查笔记"));

        // 5. 「查」：直接查询目标、计划、任务、资料与导航
        invokeDirect(token, "learning.goals.list", "{}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1));
        invokeDirect(token, "learning.plans.list", "{}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1));
        invokeDirect(token, "learning.tasks.list", "{}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1));
        invokeDirect(token, "materials.list", "{}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(1));
        invokeDirect(token, "navigation.resolve", """
                {"routeKey": "TODAY"}
                """)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.routeKey").value("TODAY"));

        // 6. 验证「增」操作已自动写入审计记录（状态为 SUCCEEDED）
        mockMvc.perform(get("/api/agent-executions")
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[*].status", hasItem("SUCCEEDED")));
    }

    @Test
    void updateAndDeleteToolsRequireApprovalAndSpeakPlainChinese() throws Exception {
        String token = registerUser();

        // 先通过直通「增」创建目标、计划、任务与资料
        String goalId = objectMapper.readTree(invokeDirect(token, "learning.goal.create", """
                {"title": "Java 并发编程专项突破", "weeklyStudyHours": 10}
                """).andReturn().getResponse().getContentAsString()).path("data").path("id").asText();

        String taskId = objectMapper.readTree(invokeDirect(token, "learning.task.create", """
                {"title": "复习 Spring Boot 事务与幂等性", "estimatedMinutes": 25}
                """).andReturn().getResponse().getContentAsString()).path("data").path("id").asText();

        String materialId = objectMapper.readTree(invokeDirect(token, "materials.text.import", """
                {"title": "旧版草稿笔记", "content": "待删除测试内容"}
                """).andReturn().getResponse().getContentAsString()).path("data").path("id").asText();

        // 「改/删」工具禁止走免审批直通通道
        invokeDirect(token, "learning.task.update", """
                {"taskId": "%s", "status": "COMPLETED"}
                """.formatted(taskId))
                .andExpect(status().isForbidden());
        invokeDirect(token, "materials.delete", """
                {"materialId": "%s"}
                """.formatted(materialId))
                .andExpect(status().isForbidden());

        // 1. 发起「改」预览（无需大模型传入 expectedVersion）：验证说人话、无英文枚举
        LocalDate tomorrow = LocalDate.now().plusDays(1);
        MvcResult taskPreview = previewAction(token, "learning.task.update", "m5-task-upd-1", """
                {
                  "taskId": "%s",
                  "status": "DEFERRED",
                  "scheduledDate": "%s",
                  "reason": "今天临时加班，顺延到明天"
                }
                """.formatted(taskId, tomorrow))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("WAITING_CONFIRMATION"))
                .andExpect(jsonPath("$.actionKind").value("UPDATE"))
                .andExpect(jsonPath("$.cardTitle").value("修改学习任务"))
                .andExpect(jsonPath("$.targetTitle").value("复习 Spring Boot 事务与幂等性"))
                .andExpect(jsonPath("$.summary").value("把任务《复习 Spring Boot 事务与幂等性》延期到 " + tomorrow))
                .andExpect(jsonPath("$.summary", not(containsString("DEFERRED"))))
                .andExpect(jsonPath("$.confirmText").value("确认修改"))
                .andExpect(jsonPath("$.rejectText").value("取消"))
                .andExpect(jsonPath("$.displayChanges[0].label").value("任务状态"))
                .andExpect(jsonPath("$.displayChanges[0].before").value("待完成"))
                .andExpect(jsonPath("$.displayChanges[0].after").value("已延期"))
                .andReturn();
        String taskActionId = objectMapper.readTree(taskPreview.getResponse().getContentAsString())
                .path("actionId").asText();

        // 用户点击「确认修改」后真实生效
        mockMvc.perform(post("/api/harness/business/crud/actions/{id}/confirm", taskActionId)
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("SUCCEEDED"))
                .andExpect(jsonPath("$.result.status").value("DEFERRED"))
                .andExpect(jsonPath("$.result.scheduledDate").value(tomorrow.toString()));

        // 2. 发起「改」学习目标与学习偏好设置预览并确认
        MvcResult goalPreview = previewAction(token, "learning.goal.update", "m5-goal-upd-1", """
                {"goalId": "%s", "weeklyStudyHours": 16}
                """.formatted(goalId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cardTitle").value("修改学习目标"))
                .andExpect(jsonPath("$.targetTitle").value("Java 并发编程专项突破"))
                .andExpect(jsonPath("$.displayChanges[0].label").value("每周学习时长"))
                .andExpect(jsonPath("$.displayChanges[0].before").value("10 小时"))
                .andExpect(jsonPath("$.displayChanges[0].after").value("16 小时"))
                .andReturn();
        String goalActionId = objectMapper.readTree(goalPreview.getResponse().getContentAsString())
                .path("actionId").asText();
        mockMvc.perform(post("/api/harness/business/crud/actions/{id}/confirm", goalActionId)
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("SUCCEEDED"))
                .andExpect(jsonPath("$.result.weeklyStudyHours").value(16));

        MvcResult settingsPreview = previewAction(token, "settings.learning.update", "m5-set-upd-1", """
                {"dailyStudyLimitMinutes": 90, "weekendPreference": "MORE"}
                """)
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cardTitle").value("修改学习偏好设置"))
                .andExpect(jsonPath("$.summary").value("将每日学习时长调整为 90 分钟"))
                .andReturn();
        String settingsActionId = objectMapper.readTree(settingsPreview.getResponse().getContentAsString())
                .path("actionId").asText();
        mockMvc.perform(post("/api/harness/business/crud/actions/{id}/confirm", settingsActionId)
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("SUCCEEDED"))
                .andExpect(jsonPath("$.result.dailyStudyLimitMinutes").value(90));

        // 3. 发起「删」资料预览并确认
        MvcResult delPreview = previewAction(token, "materials.delete", "m5-mat-del-1", """
                {"materialId": "%s"}
                """.formatted(materialId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.actionKind").value("DELETE"))
                .andExpect(jsonPath("$.cardTitle").value("删除学习资料"))
                .andExpect(jsonPath("$.targetTitle").value("旧版草稿笔记"))
                .andExpect(jsonPath("$.summary").value("删除学习资料《旧版草稿笔记》"))
                .andExpect(jsonPath("$.confirmText").value("确认删除"))
                .andReturn();
        String delActionId = objectMapper.readTree(delPreview.getResponse().getContentAsString())
                .path("actionId").asText();

        mockMvc.perform(post("/api/harness/business/crud/actions/{id}/confirm", delActionId)
                        .header("Authorization", "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("SUCCEEDED"))
                .andExpect(jsonPath("$.result.deleted").value(true));

        // 确认资料已被删除
        invokeDirect(token, "materials.list", "{}")
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.length()").value(0));
    }

    private org.springframework.test.web.servlet.ResultActions invokeDirect(
            String token, String toolName, String argumentsJson
    ) throws Exception {
        return mockMvc.perform(post("/api/harness/business/crud/tools/{tool}/invoke", toolName)
                .header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("{\"arguments\":" + argumentsJson + "}"));
    }

    private org.springframework.test.web.servlet.ResultActions previewAction(
            String token, String toolName, String idempotencyKey, String argumentsJson
    ) throws Exception {
        return mockMvc.perform(post("/api/harness/business/crud/actions/preview")
                .header("Authorization", "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""
                        {
                          "toolName": "%s",
                          "idempotencyKey": "%s",
                          "arguments": %s
                        }
                        """.formatted(toolName, idempotencyKey, argumentsJson)));
    }

    private String registerUser() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "email": "m5-crud-%s@example.com",
                                  "password": "Password123!",
                                  "displayName": "M5 全权限测试用户"
                                }
                                """.formatted(UUID.randomUUID())))
                .andExpect(status().isCreated())
                .andReturn();
        return objectMapper.readTree(result.getResponse().getContentAsString())
                .get("accessToken").asText();
    }
}
