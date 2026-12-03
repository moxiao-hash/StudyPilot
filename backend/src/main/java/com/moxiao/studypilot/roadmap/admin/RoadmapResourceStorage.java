package com.moxiao.studypilot.roadmap.admin;

import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.PathResource;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;

@Component
class RoadmapResourceStorage {
    private static final Logger log = LoggerFactory.getLogger(RoadmapResourceStorage.class);
    private static final long MAX_BYTES = 50L * 1024 * 1024;
    private final Path root;

    RoadmapResourceStorage(@Value("${studypilot.admin-resource.storage-root:${ADMIN_RESOURCE_STORAGE_ROOT:./data/admin-resources}}") String root) {
        this.root = Path.of(root).toAbsolutePath().normalize();
    }

    String store(MultipartFile file) {
        if (file.getSize() > MAX_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "单个资源不能超过 50 MB");
        }
        if (file.isEmpty()) {
            throw new IllegalArgumentException("上传文件不能为空");
        }
        String key = UUID.randomUUID().toString();
        Path path = path(key);
        try {
            Files.createDirectories(root);
            try (var input = file.getInputStream()) {
                Files.copy(input, path);
            }
        } catch (IOException exception) {
            cleanup(path);
            throw new IllegalStateException("资源文件保存失败", exception);
        }
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCompletion(int status) {
                if (status == STATUS_ROLLED_BACK) {
                    cleanup(path);
                }
            }
        });
        return key;
    }

    Resource load(String key) {
        Path file = path(key);
        if (!Files.isRegularFile(file)) {
            throw new ResourceNotFoundException("资源文件不存在");
        }
        return new PathResource(file);
    }

    void deleteAfterCommit(String key) {
        if (key != null) {
            Path file = path(key);
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    cleanup(file);
                }
            });
        }
    }

    private Path path(String key) {
        if (!UUID.fromString(key).toString().equals(key)) {
            throw new IllegalStateException("资源存储标识无效");
        }
        return root.resolve(key);
    }

    private void cleanup(Path path) {
        try {
            Files.deleteIfExists(path);
        } catch (IOException exception) {
            log.error("清理路线资源文件失败，存储标识 {}", path.getFileName(), exception);
        }
    }
}
