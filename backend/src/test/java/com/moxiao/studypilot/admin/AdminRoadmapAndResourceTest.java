package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.roadmap.application.RoadmapCatalogImporter;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockMultipartFile;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@AdminContractTest
class AdminRoadmapAndResourceTest extends AdminContractRequests {
    @Autowired JdbcTemplate jdbc;
    @Autowired RoadmapCatalogImporter importer;

    @Test
    void editsRoadmapTreeAndCleansUpUnenrolledTemplates() throws Exception {
        String admin = adminToken();
        String template = create("/api/admin/roadmaps", admin, """
                {"roadmapCode":"admin-draft","title":"Draft Roadmap","templateVersion":1}
                """);
        String stage = create("/api/admin/roadmaps/" + template + "/stages", admin, """
                {"stageCode":"one","title":"Stage 1","stageOrder":1}
                """);
        String module = create("/api/admin/stages/" + stage + "/modules", admin, """
                {"moduleCode":"intro","title":"Intro"}
                """);
        String first = create("/api/admin/modules/" + module + "/nodes", admin, """
                {"nodeCode":"first","title":"First","objectives":["Understand inputs"]}
                """);
        String second = create("/api/admin/modules/" + module + "/nodes", admin, """
                {"nodeCode":"second","title":"Second","prerequisiteNodeIds":["%s"]}
                """.formatted(first));
        String resource = create("/api/admin/resources", admin, """
                {"nodeId":"%s","title":"Reference","resourceType":"LINK","url":"https://example.com/docs"}
                """.formatted(second));
        request(patch("/api/admin/nodes/" + first), admin, """
                {"prerequisiteNodeIds":["%s"]}
                """.formatted(second)).andExpect(status().isBadRequest());
        request(patch("/api/admin/modules/" + module), admin, """
                {"title":"Renamed"}
                """).andExpect(status().isOk());
        request(get("/api/admin/roadmaps/" + template + "/tree"), admin, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.template.managedByAdmin").value(true))
                .andExpect(jsonPath("$.template.nodeCount").value(2))
                .andExpect(jsonPath("$.template.resourceCount").value(1))
                .andExpect(jsonPath("$.stages[0].modules[0].title").value("Renamed"))
                .andExpect(jsonPath("$.stages[0].modules[0].nodes[1].prerequisiteNodeIds[0]").value(first))
                .andExpect(jsonPath("$.stages[0].modules[0].nodes[1].resources[0].id").value(resource));
        request(get("/api/admin/resources").param("templateId", template).param("type", "LINK").param("q", "refer"), admin, null)
                .andExpect(status().isOk()).andExpect(jsonPath("$.items[0].id").value(resource));
        request(delete("/api/admin/roadmaps/" + template), admin, null).andExpect(status().isNoContent());
        assertThat(jdbc.queryForMap("SELECT template_id, node_id FROM roadmap_resources WHERE id = ?", resource))
                .allSatisfy((column, value) -> assertThat(value).isNull());
        request(delete("/api/admin/resources/" + resource), admin, null).andExpect(status().isNoContent());
    }

    @Test
    void protectsEnrolledNodesAndServesOnlyEnabledUploads() throws Exception {
        String admin = adminToken();
        String learner = register("roadmap-resource@example.com");
        String ownerId = json(request(get("/api/auth/me"), learner, null)).path("id").asText();
        String template = create("/api/admin/roadmaps", admin, """
                {"roadmapCode":"admin-published","title":"Enrolled Roadmap","publicationStatus":"PUBLISHED"}
                """);
        String stage = create("/api/admin/roadmaps/" + template + "/stages", admin, """
                {"stageCode":"one","title":"Stage 1"}
                """);
        String module = create("/api/admin/stages/" + stage + "/modules", admin, """
                {"moduleCode":"intro","title":"Intro"}
                """);
        request(post("/api/roadmap-enrollments"), learner, """
                {"roadmapCode":"admin-published","templateVersion":1}
                """).andExpect(status().isCreated());
        String node = create("/api/admin/modules/" + module + "/nodes", admin, """
                {"nodeCode":"added","title":"Added After Enrollment"}
                """);
        request(delete("/api/admin/nodes/" + node), admin, null).andExpect(status().isConflict());
        request(delete("/api/admin/roadmaps/" + template), admin, null).andExpect(status().isConflict());
        byte[] bytes = "resource contents".getBytes(StandardCharsets.UTF_8);
        String fileId = json(mvc.perform(multipart("/api/admin/resources/upload")
                        .file(new MockMultipartFile("file", "notes.txt", "text/plain", bytes))
                        .param("title", "Notes").param("nodeId", node).header("Authorization", "Bearer " + admin))
                .andExpect(status().isCreated()).andExpect(jsonPath("$.fileSizeBytes").value(bytes.length)))
                .path("id").asText();
        String key = jdbc.queryForObject("SELECT file_storage_key FROM roadmap_resources WHERE id = ?", String.class, fileId);
        Path saved = Path.of("target/admin-contract-resources", key);
        assertThat(Files.readAllBytes(saved)).isEqualTo(bytes);
        String nodePath = "/api/roadmaps/current/nodes/" + node;
        String download = "/api/resources/" + fileId + "/download";
        request(get(nodePath), learner, null).andExpect(status().isOk())
                .andExpect(jsonPath("$.resources[0].downloadUrl").value(download));
        request(get(download), null, null).andExpect(status().isUnauthorized());
        request(get(download), learner, null).andExpect(status().isOk())
                .andExpect(header().string("Content-Type", "text/plain"))
                .andExpect(content().bytes(bytes));
        request(patch("/api/admin/resources/" + fileId), admin, """
                {"enabled":false}
                """).andExpect(status().isOk());
        request(get(nodePath), learner, null).andExpect(status().isOk()).andExpect(jsonPath("$.resources").isEmpty());
        request(get(download), learner, null).andExpect(status().isNotFound());
        request(delete("/api/admin/resources/" + fileId), admin, null).andExpect(status().isNoContent());
        assertThat(saved).doesNotExist();
        request(delete("/api/admin/users/" + ownerId), admin, null).andExpect(status().isNoContent());
        request(delete("/api/admin/roadmaps/" + template), admin, null).andExpect(status().isNoContent());
    }

    @Test
    void rejectsUploadsAboveFiftyMegabytes() throws Exception {
        MockMultipartFile tooLarge = new MockMultipartFile("file", new byte[]{1}) {
            @Override
            public long getSize() {
                return 50L * 1024 * 1024 + 1;
            }
        };
        mvc.perform(multipart("/api/admin/resources/upload").file(tooLarge).param("title", "Oversize")
                        .header("Authorization", "Bearer " + adminToken()))
                .andExpect(status().isPayloadTooLarge());
    }

    @Test
    void importerPreservesAdminEditsToExistingCatalog() throws Exception {
        importer.importCatalog();
        String id = jdbc.queryForObject("SELECT id FROM roadmap_templates WHERE roadmap_code = 'studypilot-java-ai' AND template_version = 1",
                String.class);
        request(patch("/api/admin/roadmaps/" + id), adminToken(), """
                {"title":"Admin Edited Catalog","roadmapCode":"admin-edited-catalog"}
                """).andExpect(status().isOk());
        jdbc.update("UPDATE roadmap_templates SET content_checksum = 'old-checksum' WHERE id = ?", id);
        importer.importCatalog();
        assertThat(jdbc.queryForObject("SELECT title FROM roadmap_templates WHERE id = ?", String.class, id))
                .isEqualTo("Admin Edited Catalog");
    }

    private String create(String path, String admin, String body) throws Exception {
        return json(request(post(path), admin, body).andExpect(status().isCreated())).path("id").asText();
    }
}
