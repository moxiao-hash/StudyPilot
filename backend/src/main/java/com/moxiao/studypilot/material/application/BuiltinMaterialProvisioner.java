package com.moxiao.studypilot.material.application;

import com.moxiao.studypilot.material.domain.MaterialCategory;
import com.moxiao.studypilot.material.domain.MaterialProcessingStatus;
import com.moxiao.studypilot.material.domain.MaterialType;
import com.moxiao.studypilot.material.infrastructure.LocalMaterialStorage;
import com.moxiao.studypilot.material.infrastructure.MaterialChunkEntity;
import com.moxiao.studypilot.material.infrastructure.MaterialChunkJpaRepository;
import com.moxiao.studypilot.material.infrastructure.MaterialEntity;
import com.moxiao.studypilot.material.infrastructure.MaterialJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.UserRoadmapJpaRepository;
import com.moxiao.studypilot.user.domain.PrivacyLevel;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

@Service
public class BuiltinMaterialProvisioner {

    private static final Logger log = LoggerFactory.getLogger(BuiltinMaterialProvisioner.class);

    public static final String JAVA_CH1_GUIDE_TITLE =
            "Java 第一章补充讲义：JDK、环境变量与终端编译命令速查";
    private static final String JAVA_CH1_GUIDE_RESOURCE =
            "materials/java-ch1-jdk-cli-guide.md";
    private static final String JAVA_CH1_CONTENT_REF =
            "builtin:java-ch1-jdk-cli-guide.md";
    private static final List<String> JAVA_CH1_TAGS = List.of(
            "Java入门", "JDK", "环境变量", "命令行", "官方补充讲义");
    private static final List<String> JAVA_CH1_KNOWLEDGE_POINTS = List.of(
            "JDK/JRE/JVM 分工",
            "JAVA_HOME 与 PATH 环境变量",
            "javac 与 java 单文件编译运行",
            "javac -d 与 java -cp 进阶用法",
            "常见编译与运行报错排查");

    private final MaterialJpaRepository materialRepository;
    private final MaterialChunkJpaRepository chunkRepository;
    private final LocalMaterialStorage storage;
    private final UserRoadmapJpaRepository userRoadmapRepository;
    private final TransactionTemplate transactionTemplate;

    public BuiltinMaterialProvisioner(
            MaterialJpaRepository materialRepository,
            MaterialChunkJpaRepository chunkRepository,
            LocalMaterialStorage storage,
            UserRoadmapJpaRepository userRoadmapRepository,
            PlatformTransactionManager transactionManager
    ) {
        this.materialRepository = materialRepository;
        this.chunkRepository = chunkRepository;
        this.storage = storage;
        this.userRoadmapRepository = userRoadmapRepository;
        this.transactionTemplate = new TransactionTemplate(transactionManager);
    }

    public void ensureBuiltinMaterialsForUser(String ownerId) {
        if (ownerId == null || ownerId.isBlank()) {
            return;
        }
        transactionTemplate.executeWithoutResult(status -> provisionJavaCh1Guide(ownerId));
    }

    @EventListener(ApplicationReadyEvent.class)
    public void backfillEnrolledUsers() {
        List<String> ownerIds;
        try {
            ownerIds = userRoadmapRepository.findAll().stream()
                    .map(enrollment -> enrollment.getOwnerId())
                    .distinct()
                    .toList();
        } catch (RuntimeException exception) {
            log.warn("Skip builtin material backfill on startup: {}", exception.getMessage());
            return;
        }
        for (String ownerId : ownerIds) {
            try {
                ensureBuiltinMaterialsForUser(ownerId);
            } catch (RuntimeException exception) {
                log.warn("Failed to provision builtin material for owner {}: {}",
                        ownerId, exception.getMessage());
            }
        }
    }

    private void provisionJavaCh1Guide(String ownerId) {
        MaterialEntity existing = materialRepository
                .findFirstByOwnerIdAndTitle(ownerId, JAVA_CH1_GUIDE_TITLE)
                .orElse(null);
        if (existing != null && existing.getProcessingStatus() == MaterialProcessingStatus.READY) {
            return;
        }

        String content = loadResourceText(JAVA_CH1_GUIDE_RESOURCE);
        Instant now = Instant.now();

        if (existing != null) {
            existing.updateProcessingResult(
                    MaterialProcessingStatus.READY,
                    content,
                    JAVA_CH1_TAGS,
                    JAVA_CH1_KNOWLEDGE_POINTS,
                    JAVA_CH1_CONTENT_REF,
                    null,
                    now
            );
            materialRepository.save(existing);
            if (chunkRepository.findAllByMaterialIdOrderByPosition(existing.getId()).isEmpty()) {
                saveChunks(existing.getId(), content);
            }
            return;
        }

        String materialId = UUID.randomUUID().toString();
        MaterialEntity material = new MaterialEntity(
                materialId,
                ownerId,
                JAVA_CH1_GUIDE_TITLE,
                MaterialType.TEXT,
                MaterialCategory.LEARNING_MATERIAL,
                PrivacyLevel.NORMAL,
                null,
                now
        );
        byte[] bytes = content.getBytes(StandardCharsets.UTF_8);
        LocalMaterialStorage.StoredContent stored = storage.store(
                ownerId,
                materialId + ".md",
                bytes
        );
        material.attachStoredContent(
                "java-ch1-jdk-cli-guide.md",
                stored.key(),
                "text/markdown",
                stored.length(),
                now
        );
        material.updateProcessingResult(
                MaterialProcessingStatus.READY,
                content,
                JAVA_CH1_TAGS,
                JAVA_CH1_KNOWLEDGE_POINTS,
                JAVA_CH1_CONTENT_REF,
                null,
                now
        );
        materialRepository.save(material);
        saveChunks(materialId, content);
    }

    private void saveChunks(String materialId, String content) {
        String[] sections = content.split("(?=\n## )");
        List<MaterialChunkEntity> chunks = new ArrayList<>();
        int position = 0;
        for (String section : sections) {
            String trimmed = section.trim();
            if (trimmed.isEmpty()) {
                continue;
            }
            String firstLine = trimmed.split("\n", 2)[0].replaceAll("^#+\\s*", "").trim();
            String locator = firstLine.isEmpty() ? "section:" + position : firstLine;
            if (locator.length() > 250) {
                locator = locator.substring(0, 250);
            }
            chunks.add(new MaterialChunkEntity(
                    UUID.randomUUID().toString(),
                    materialId,
                    position++,
                    trimmed,
                    locator
            ));
        }
        if (chunks.isEmpty() && !content.isBlank()) {
            chunks.add(new MaterialChunkEntity(
                    UUID.randomUUID().toString(),
                    materialId,
                    0,
                    content.trim(),
                    JAVA_CH1_GUIDE_TITLE
            ));
        }
        if (!chunks.isEmpty()) {
            chunkRepository.saveAll(chunks);
        }
    }

    private String loadResourceText(String path) {
        ClassPathResource resource = new ClassPathResource(path);
        try (var inputStream = resource.getInputStream()) {
            return new String(inputStream.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException exception) {
            throw new IllegalStateException("读取内置学习资料失败: " + path, exception);
        }
    }
}
