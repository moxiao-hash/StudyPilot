package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.roadmap.application.RoadmapScheduleService;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapScheduleItemJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapScheduleStateJpaRepository;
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
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest
@AutoConfigureMockMvc
class M3ScheduleAndExtendedReadToolsTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ObjectMapper objectMapper;

    @Autowired
    private RoadmapScheduleService scheduleService;

    @Autowired
    private RoadmapScheduleStateJpaRepository scheduleStateRepository;

    @Autowired
    private RoadmapScheduleItemJpaRepository scheduleItemRepository;

    @Autowired
    private com.moxiao.studypilot.course.application.CourseCatalogImporter courseImporter;

    @Autowired
    private com.moxiao.studypilot.roadmap.application.RoadmapCatalogImporter roadmapImporter;

    @Test
    void identityAndToolsExposeNineVerifiedReadOnlyToolsAndKeepEvaluateAndWritesDisabled() throws Exception {
        Registration alice = register("m3-catalog");

        mockMvc.perform(get("/api/harness/business/identity")
                        .header("Authorization", bearer(alice.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ownerId").value(alice.userId()))
                .andExpect(jsonPath("$.allowedTools.length()").value(9));

        MvcResult toolsRes = mockMvc.perform(get("/api/harness/business/tools")
                        .header("Authorization", bearer(alice.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode tools = objectMapper.readTree(toolsRes.getResponse().getContentAsString());
        List<String> names = new ArrayList<>();
        tools.forEach(node -> {
            names.add(node.get("name").asText());
            assertThat(node.get("effect").asText()).isEqualTo("READ");
        });
        assertThat(names).containsExactlyInAnyOrder(
                "roadmap.current.get",
                "roadmap.node.get",
                "learning.tasks.list",
                "assessment.mastery.list",
                "schedule.today.get",
                "schedule.unfinished.get",
                "settings.learning.get",
                "learning.context.get",
                "assessment.wrong_questions.summary"
        );

        // Placeholder rubric evaluation and write tools must stay forbidden (403)
        for (String forbidden : List.of("artifacts.evaluate", "schedule.refresh", "learning.task.update", "developer.file.read")) {
            mockMvc.perform(post("/api/harness/business/tools/" + forbidden + "/invoke")
                            .header("Authorization", bearer(alice.token()))
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"arguments\":{}}"))
                    .andExpect(status().isForbidden());
        }
    }

    @Autowired
    private com.moxiao.studypilot.agent.tool.AgentToolRegistry toolRegistry;

    @Test
    void registeredScheduleToolsAlsoReadWithoutGeneratingData() throws Exception {
        Registration alice = register("m3-registry-read");
        enrollV2(alice.token());
        LocalDate today = LocalDate.now(ZoneId.of("Asia/Shanghai"));
        long states = scheduleStateRepository.count();
        long items = scheduleItemRepository.count();
        var result = toolRegistry.invoke("schedule.today.get",
                new com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest(
                        alice.userId(), null, objectMapper.readTree(
                                "{\"date\":\"" + today + "\"}")));
        assertThat(result.data().path("scheduleId").asText()).isEmpty();
        assertThat(result.data().path("days").size()).isEqualTo(1);
        assertThat(result.data().path("days").get(0).path("items").size()).isZero();
        var unfinished = toolRegistry.invoke("schedule.unfinished.get",
                new com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest(
                        alice.userId(), null, objectMapper.readTree(
                                "{\"from\":\"" + today + "\",\"to\":\"" + today.plusDays(6) + "\"}")));
        assertThat(unfinished.data().size()).isZero();
        assertThat(scheduleStateRepository.count()).isEqualTo(states);
        assertThat(scheduleItemRepository.count()).isEqualTo(items);
    }

    @Test
    void firstTimeScheduleQueriesReturnExplicitEmptyWithoutCreatingOrRefreshingRows() throws Exception {
        Registration alice = register("m3-empty-schedule");
        enrollV2(alice.token());
        LocalDate today = LocalDate.now(ZoneId.of("Asia/Shanghai"));

        long statesBefore = scheduleStateRepository.findByOwnerIdAndUserRoadmapId(alice.userId(), currentEnrollmentId(alice.token())).stream().count();
        long itemsBefore = scheduleItemRepository.findAll().stream()
                .filter(i -> alice.userId().equals(i.getOwnerId())).count();
        assertThat(statesBefore).isZero();
        assertThat(itemsBefore).isZero();

        // 1. schedule.today.get on enrolled user with no schedule row
        mockMvc.perform(post("/api/harness/business/tools/schedule.today.get/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{\"date\":\"" + today + "\"}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.toolName").value("schedule.today.get"))
                .andExpect(jsonPath("$.data.scheduleId").value(""))
                .andExpect(jsonPath("$.data.days.length()").value(1))
                .andExpect(jsonPath("$.data.days[0].date").value(today.toString()))
                .andExpect(jsonPath("$.data.days[0].plannedMinutes").value(0))
                .andExpect(jsonPath("$.data.days[0].items.length()").value(0));

        // 2. schedule.unfinished.get on enrolled user with no schedule row
        mockMvc.perform(post("/api/harness/business/tools/schedule.unfinished.get/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{\"from\":\"" + today + "\",\"to\":\"" + today.plusDays(6) + "\"}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.toolName").value("schedule.unfinished.get"))
                .andExpect(jsonPath("$.data.length()").value(0));

        // Prove zero database writes occurred
        long statesAfter = scheduleStateRepository.findByOwnerIdAndUserRoadmapId(alice.userId(), currentEnrollmentId(alice.token())).stream().count();
        long itemsAfter = scheduleItemRepository.findAll().stream()
                .filter(i -> alice.userId().equals(i.getOwnerId())).count();
        assertThat(statesAfter).isZero();
        assertThat(itemsAfter).isZero();
    }

    @Test
    void concurrentReadOnlyScheduleQueriesNeverWriteAndExistingScheduleAndInvalidInputBehaveDeterministically() throws Exception {
        Registration unscheduled = register("m3-concurrent-empty");
        enrollV2(unscheduled.token());

        Registration scheduled = register("m3-concurrent-populated");
        enrollV2(scheduled.token());
        LocalDate today = LocalDate.now(ZoneId.of("Asia/Shanghai"));
        scheduleService.refresh(scheduled.userId(), today, today.plusDays(6));
        long scheduledItemsCountBefore = scheduleItemRepository.findAll().stream()
                .filter(i -> scheduled.userId().equals(i.getOwnerId())).count();
        assertThat(scheduledItemsCountBefore).isGreaterThan(0);

        var pool = Executors.newFixedThreadPool(8);
        try {
            List<Callable<Integer>> tasks = new ArrayList<>();
            for (int i = 0; i < 8; i++) {
                final boolean queryScheduled = (i % 2 == 0);
                final String token = queryScheduled ? scheduled.token() : unscheduled.token();
                tasks.add(() -> {
                    MvcResult r1 = mockMvc.perform(post("/api/harness/business/tools/schedule.today.get/invoke")
                                    .header("Authorization", bearer(token))
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"arguments\":{\"date\":\"" + today + "\"}}"))
                            .andExpect(status().isOk())
                            .andReturn();
                    JsonNode d1 = objectMapper.readTree(r1.getResponse().getContentAsString()).get("data");
                    if (queryScheduled) {
                        assertThat(d1.get("scheduleId").asText()).isNotBlank();
                    } else {
                        assertThat(d1.get("scheduleId").asText()).isEmpty();
                    }
                    MvcResult r2 = mockMvc.perform(post("/api/harness/business/tools/schedule.unfinished.get/invoke")
                                    .header("Authorization", bearer(token))
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"arguments\":{\"from\":\"" + today + "\",\"to\":\"" + today.plusDays(6) + "\"}}"))
                            .andExpect(status().isOk())
                            .andReturn();
                    JsonNode d2 = objectMapper.readTree(r2.getResponse().getContentAsString()).get("data");
                    if (queryScheduled) {
                        assertThat(d2.size()).isGreaterThan(0);
                    } else {
                        assertThat(d2.size()).isZero();
                    }
                    return 200;
                });
            }
            for (Future<Integer> f : pool.invokeAll(tasks)) {
                assertThat(f.get()).isEqualTo(200);
            }
        } finally {
            pool.shutdownNow();
        }

        // Unscheduled user still has 0 schedule rows after concurrent queries
        assertThat(scheduleItemRepository.findAll().stream()
                .filter(i -> unscheduled.userId().equals(i.getOwnerId())).count()).isZero();
        // Scheduled user item count is unchanged
        assertThat(scheduleItemRepository.findAll().stream()
                .filter(i -> scheduled.userId().equals(i.getOwnerId())).count()).isEqualTo(scheduledItemsCountBefore);

        // Failure case: invalid window (to < from) fails without altering existing schedule state
        mockMvc.perform(post("/api/harness/business/tools/schedule.unfinished.get/invoke")
                        .header("Authorization", bearer(scheduled.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{\"from\":\"" + today.plusDays(2) + "\",\"to\":\"" + today + "\"}}"))
                .andExpect(status().isBadRequest());
        assertThat(scheduleItemRepository.findAll().stream()
                .filter(i -> scheduled.userId().equals(i.getOwnerId())).count()).isEqualTo(scheduledItemsCountBefore);
    }

    @Test
    void extendedReadOnlyToolsEnforceOwnerIsolationAndReturnRealShapes() throws Exception {
        Registration alice = register("m3-ext-alice");
        Registration bob = register("m3-ext-bob");
        enrollV2(alice.token());

        // Configure Alice's learning settings
        mockMvc.perform(put("/api/user-settings")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "timeZone": "Asia/Shanghai",
                                  "dailyStudyLimitMinutes": 90,
                                  "weekendPreference": "SAME",
                                  "defaultPrivacyLevel": "NORMAL",
                                  "weeklyAvailability": [
                                    {"dayOfWeek": "MONDAY", "startTime": "19:00", "endTime": "21:00"}
                                  ]
                                }
                                """))
                .andExpect(status().isOk());

        // Alice settings.learning.get returns 90 min
        mockMvc.perform(post("/api/harness/business/tools/settings.learning.get/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.dailyStudyLimitMinutes").value(90));

        // Bob has not configured settings -> 404 (never returns Alice's or fabricated settings)
        mockMvc.perform(post("/api/harness/business/tools/settings.learning.get/invoke")
                        .header("Authorization", bearer(bob.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isNotFound());

        // Alice learning.context.get returns her roadmap; Bob's learning.context.get has roadmap=null and warning
        mockMvc.perform(post("/api/harness/business/tools/learning.context.get/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.roadmap.roadmapCode").value("studypilot-java-ai"));

        mockMvc.perform(post("/api/harness/business/tools/learning.context.get/invoke")
                        .header("Authorization", bearer(bob.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.roadmap").isEmpty())
                .andExpect(jsonPath("$.data.warnings[0]").exists());

        // assessment.wrong_questions.summary returns caller-scoped summary
        mockMvc.perform(post("/api/harness/business/tools/assessment.wrong_questions.summary/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.activeCount").value(0))
                .andExpect(jsonPath("$.data.masteredCount").value(0));
    }

    @Autowired
    private com.moxiao.studypilot.roadmap.infrastructure.ProjectWorkspaceJpaRepository workspaceRepository;

    @Test
    void learningContextExposesWorkspaceSummaryWithoutLocalFilesystemPaths() throws Exception {
        Registration alice = register("m3-context-minimal");
        Registration bob = register("m3-context-other");
        String workspaceId = java.util.UUID.randomUUID().toString();
        workspaceRepository.save(new com.moxiao.studypilot.roadmap.infrastructure.ProjectWorkspaceEntity(
                workspaceId, alice.userId(), "学习练习", "/fixture/private-local-path",
                java.util.UUID.randomUUID().toString(), java.time.Instant.now()));
        long before = workspaceRepository.count();
        mockMvc.perform(post("/api/harness/business/tools/learning.context.get/invoke")
                        .header("Authorization", bearer(alice.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.workspaces[0].id").value(workspaceId))
                .andExpect(jsonPath("$.data.workspaces[0].name").value("学习练习"))
                .andExpect(jsonPath("$.data.workspaces[0].rootPath").doesNotExist())
                .andExpect(jsonPath("$.data.workspaces[0].ownerId").doesNotExist());
        mockMvc.perform(post("/api/harness/business/tools/learning.context.get/invoke")
                        .header("Authorization", bearer(bob.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"arguments\":{}}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.workspaces.length()").value(0));
        assertThat(workspaceRepository.count()).isEqualTo(before);
    }

    private String currentEnrollmentId(String token) throws Exception {
        MvcResult res = mockMvc.perform(post("/api/harness/business/tools/roadmap.current.get/invoke")
                        .header("Authorization", bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"arguments\":{}}"))
                .andExpect(status().isOk())
                .andReturn();
        return objectMapper.readTree(res.getResponse().getContentAsString())
                .path("data").path("enrollmentId").asText();
    }

    private Registration register(String label) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"email":"%s-%d@example.com","password":"Password123!",
                                 "displayName":"M3测试用户"}
                                """.formatted(label, System.nanoTime())))
                .andExpect(status().isCreated()).andReturn();
        JsonNode response = objectMapper.readTree(result.getResponse().getContentAsString());
        return new Registration(response.get("accessToken").asText(), response.get("user").get("id").asText());
    }

    private void enrollV2(String token) throws Exception {
        courseImporter.importCatalog();
        roadmapImporter.importCatalog();
        mockMvc.perform(post("/api/roadmap-enrollments")
                        .header("Authorization", bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"roadmapCode\":\"studypilot-java-ai\",\"templateVersion\":2}"))
                .andExpect(status().isCreated());
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private record Registration(String token, String userId) {
    }
}
