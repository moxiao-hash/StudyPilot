package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.roadmap.infrastructure.RoadmapModuleEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapStageEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateEntity;

import java.util.List;

record CachedRoadmapTemplateSnapshot(Template template, List<Stage> stages, List<Module> modules,
                                     List<Node> nodes, List<Prerequisite> prerequisites) {
    CachedRoadmapTemplateSnapshot {
        stages = List.copyOf(stages);
        modules = List.copyOf(modules);
        nodes = List.copyOf(nodes);
        prerequisites = List.copyOf(prerequisites);
    }

    record Template(String id, String roadmapCode, int templateVersion, String title, String description) {
        static Template from(RoadmapTemplateEntity row) {
            return new Template(row.getId(), row.getRoadmapCode(), row.getTemplateVersion(),
                    row.getTitle(), row.getDescription());
        }
    }

    record Stage(String id, String stageCode, int stageOrder, String title, String description,
                 String graduationProjectTitle) {
        static Stage from(RoadmapStageEntity row) {
            return new Stage(row.getId(), row.getStageCode(), row.getStageOrder(), row.getTitle(),
                    row.getDescription(), row.getGraduationProjectTitle());
        }
    }

    record Module(String id, String stageId, String moduleCode, int moduleOrder, String title, String description) {
        static Module from(RoadmapModuleEntity row) {
            return new Module(row.getId(), row.getStageId(), row.getModuleCode(), row.getModuleOrder(),
                    row.getTitle(), row.getDescription());
        }
    }

    record Node(String id, String stageId, String moduleId, String nodeCode, int nodeOrder, String title,
                String objectivesJson, String highFrequencyJson, String commonMistakesJson, String searchKeywordsJson,
                int estimatedMinutes, int practiceMinutes, String difficulty, boolean requiredNode,
                String videoResourcesJson) {
        static Node from(RoadmapNodeEntity row) {
            return new Node(row.getId(), row.getStageId(), row.getModuleId(), row.getNodeCode(), row.getNodeOrder(),
                    row.getTitle(), row.getObjectivesJson(), row.getHighFrequencyJson(), row.getCommonMistakesJson(),
                    row.getSearchKeywordsJson(), row.getEstimatedMinutes(), row.getPracticeMinutes(),
                    row.getDifficulty(), row.isRequiredNode(), row.getVideoResourcesJson());
        }
    }

    record Prerequisite(String nodeId, String prerequisiteNodeId) {
        static Prerequisite from(RoadmapNodePrerequisiteEntity row) {
            return new Prerequisite(row.getNodeId(), row.getPrerequisiteNodeId());
        }
    }
}
