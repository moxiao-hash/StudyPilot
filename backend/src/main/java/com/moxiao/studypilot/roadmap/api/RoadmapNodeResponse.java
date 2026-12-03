package com.moxiao.studypilot.roadmap.api;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.moxiao.studypilot.roadmap.admin.AdminResourceService.NodeResource;

import java.util.List;

public record RoadmapNodeResponse(
        String id,
        String code,
        int order,
        String title,
        List<String> objectives,
        List<String> highFrequency,
        List<String> commonMistakes,
        List<String> searchKeywords,
        int estimatedMinutes,
        int practiceMinutes,
        String difficulty,
        boolean required,
        List<String> prerequisiteCodes,
        String availabilityStatus,
        String learningStatus,
        String checkInStatus,
        String quizStatus,
        String artifactStatus,
        String completionStatus,
        boolean diagnosticMastered,
        String displayStatus,
        long version,
        List<VideoResource> videoResources,
        @JsonInclude(JsonInclude.Include.NON_NULL) List<NodeResource> resources
) {
    public record VideoResource(
            String bvid,
            int page,
            String title,
            Integer durationSeconds
    ) {
    }
}
