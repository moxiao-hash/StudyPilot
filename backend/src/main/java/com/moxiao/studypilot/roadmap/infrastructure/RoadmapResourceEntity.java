package com.moxiao.studypilot.roadmap.infrastructure;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import org.hibernate.annotations.Immutable;

import java.time.Instant;

@Entity
@Immutable
@Table(name = "roadmap_resources")
public class RoadmapResourceEntity {
    @Id
    @Column(length = 36)
    private String id;
    @Column(length = 36)
    private String templateId;
    @Column(length = 80)
    private String stageId;
    @Column(length = 100)
    private String moduleId;
    @Column(length = 100)
    private String nodeId;
    @Column(nullable = false, length = 200)
    private String title;
    @Column(nullable = false, length = 30)
    private String resourceType;
    @Column(length = 2000)
    private String description;
    @Column(length = 2048)
    private String url;
    @Column(length = 500)
    private String fileStorageKey;
    @Column(length = 255)
    private String originalFilename;
    @Column(length = 120)
    private String contentType;
    private Long fileSizeBytes;
    @Column(nullable = false)
    private int sortOrder;
    @Column(nullable = false)
    private boolean enabled;
    @Column(length = 36)
    private String createdBy;
    @Column(nullable = false)
    private Instant createdAt;
    @Column(nullable = false)
    private Instant updatedAt;

    protected RoadmapResourceEntity() {}
}
