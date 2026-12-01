package com.moxiao.studypilot.material.application;

import com.moxiao.studypilot.material.domain.MaterialProcessingStatus;
import com.moxiao.studypilot.material.infrastructure.MaterialChunkJpaRepository;
import com.moxiao.studypilot.material.infrastructure.MaterialEntity;
import com.moxiao.studypilot.material.infrastructure.MaterialJpaRepository;
import com.moxiao.studypilot.roadmap.application.RoadmapCatalogImporter;
import com.moxiao.studypilot.roadmap.application.RoadmapEnrollmentService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest
class BuiltinMaterialProvisionerTest {

    @Autowired
    private RoadmapCatalogImporter roadmapCatalogImporter;

    @Autowired
    private RoadmapEnrollmentService roadmapEnrollmentService;

    @Autowired
    private BuiltinMaterialProvisioner builtinMaterialProvisioner;

    @Autowired
    private MaterialJpaRepository materialRepository;

    @Autowired
    private MaterialChunkJpaRepository chunkRepository;

    @Test
    void provisionsBuiltinJavaCh1HandoutOnRoadmapEnrollmentAndRemainsIdempotent() {
        roadmapCatalogImporter.importCatalog();
        String ownerId = UUID.randomUUID().toString();
        roadmapEnrollmentService.enroll(ownerId, "studypilot-java-ai", 2);

        MaterialEntity material = materialRepository
                .findFirstByOwnerIdAndTitle(ownerId, BuiltinMaterialProvisioner.JAVA_CH1_GUIDE_TITLE)
                .orElseThrow();
        assertThat(material.getProcessingStatus()).isEqualTo(MaterialProcessingStatus.READY);
        assertThat(material.getSummary()).contains("JDK、JRE 与 JVM 的分工");
        assertThat(chunkRepository.findAllByMaterialIdOrderByPosition(material.getId())).isNotEmpty();

        // Calling provisioner again should not duplicate the material
        builtinMaterialProvisioner.ensureBuiltinMaterialsForUser(ownerId);
        assertThat(materialRepository.findAllByOwnerIdOrderByCreatedAtDesc(ownerId))
                .filteredOn(m -> BuiltinMaterialProvisioner.JAVA_CH1_GUIDE_TITLE.equals(m.getTitle()))
                .hasSize(1);
    }
}
