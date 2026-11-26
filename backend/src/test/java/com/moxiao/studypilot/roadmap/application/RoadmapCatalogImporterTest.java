package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.roadmap.domain.RoadmapPublicationStatus;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapModuleJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapStageJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateJpaRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@SpringBootTest
class RoadmapCatalogImporterTest {

    @Autowired RoadmapCatalogImporter importer;
    @Autowired RoadmapTemplateJpaRepository templateRepository;
    @Autowired RoadmapStageJpaRepository stageRepository;
    @Autowired RoadmapNodeJpaRepository nodeRepository;
    @Autowired RoadmapNodePrerequisiteJpaRepository prerequisiteRepository;
    @Autowired RoadmapModuleJpaRepository moduleRepository;

    @BeforeEach
    void cleanCatalog() {
        prerequisiteRepository.deleteAll();
        nodeRepository.deleteAll();
        moduleRepository.deleteAll();
        stageRepository.deleteAll();
        templateRepository.deleteAll();
    }

    @Test
    void importsVersionedCatalogIdempotently() {
        importer.importCatalog();

        long templatesAfterFirstImport = templateRepository.count();
        long stagesAfterFirstImport = stageRepository.count();
        long nodesAfterFirstImport = nodeRepository.count();
        long prerequisitesAfterFirstImport = prerequisiteRepository.count();

        importer.importCatalog();

        assertThat(templateRepository.count()).isEqualTo(templatesAfterFirstImport).isEqualTo(2);
        assertThat(stageRepository.count()).isEqualTo(stagesAfterFirstImport).isEqualTo(24);
        assertThat(moduleRepository.count()).isEqualTo(24);
        assertThat(nodeRepository.count()).isEqualTo(nodesAfterFirstImport).isEqualTo(189);
        assertThat(prerequisiteRepository.count()).isEqualTo(prerequisitesAfterFirstImport).isGreaterThan(79);

        RoadmapTemplateEntity template = templateRepository
                .findByRoadmapCodeAndTemplateVersion("studypilot-java-ai", 1)
                .orElseThrow();
        assertThat(template.getPublicationStatus()).isEqualTo(RoadmapPublicationStatus.PUBLISHED);
        assertThat(template.getTitle()).isEqualTo("StudyPilot Java + AI 学习路线");
        assertThat(templateRepository.findByRoadmapCodeAndTemplateVersion("studypilot-java-ai", 2)).isPresent();
        var v2Nodes = nodeRepository.findAllByTemplateIdOrderByStageIdAscNodeOrderAsc("studypilot-java-ai-v2");
        assertThat(v2Nodes).hasSize(125).allSatisfy(node -> assertThat(node.getModuleId()).isNotBlank());

        RoadmapNodeEntity introNode = v2Nodes.stream()
                .filter(node -> "java-environment-first-program".equals(node.getNodeCode()))
                .findFirst()
                .orElseThrow();
        assertThat(introNode.getVideoResourcesJson()).contains("BV1TJxCzSEEZ").contains("\"page\":1");
        RoadmapNodeEntity arrayNode = v2Nodes.stream()
                .filter(node -> "arrays-basic-traversal".equals(node.getNodeCode()))
                .findFirst()
                .orElseThrow();
        assertThat(arrayNode.getVideoResourcesJson()).contains("BV1TJxCzSEEZ").contains("\"page\":83");
        RoadmapNodeEntity iocNode = v2Nodes.stream()
                .filter(node -> "spring-ioc-di".equals(node.getNodeCode()))
                .findFirst()
                .orElseThrow();
        assertThat(iocNode.getVideoResourcesJson()).contains("BV1yGydYEE3H").contains("\"page\":48");
        RoadmapNodeEntity jwtNode = v2Nodes.stream()
                .filter(node -> "auth-jwt-security".equals(node.getNodeCode()))
                .findFirst()
                .orElseThrow();
        assertThat(jwtNode.getVideoResourcesJson()).contains("BV1yGydYEE3H").contains("\"page\":125");
        RoadmapNodeEntity dockerNode = v2Nodes.stream()
                .filter(node -> "docker-delivery".equals(node.getNodeCode()))
                .findFirst()
                .orElseThrow();
        assertThat(dockerNode.getVideoResourcesJson()).contains("BV1yGydYEE3H").contains("\"page\":191");
    }

    @Test
    void refusesToModifyPublishedVersionWhenChecksumDiffers() {
        RoadmapTemplateEntity existing = new RoadmapTemplateEntity(
                "studypilot-java-ai-v1",
                "studypilot-java-ai",
                1,
                "既有标题",
                "既有描述",
                RoadmapPublicationStatus.PUBLISHED,
                "0".repeat(64),
                Instant.now()
        );
        templateRepository.saveAndFlush(existing);

        assertThatThrownBy(() -> importer.importCatalog())
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("已发布路线版本不可修改");

        assertThat(templateRepository.count()).isEqualTo(1);
        assertThat(stageRepository.count()).isZero();
        assertThat(nodeRepository.count()).isZero();
        assertThat(prerequisiteRepository.count()).isZero();
        assertThat(templateRepository.findById(existing.getId()).orElseThrow().getTitle())
                .isEqualTo("既有标题");
    }
}
