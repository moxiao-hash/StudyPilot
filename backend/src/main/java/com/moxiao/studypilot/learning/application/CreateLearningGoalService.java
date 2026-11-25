package com.moxiao.studypilot.learning.application;

import com.moxiao.studypilot.learning.domain.LearningGoal;
import com.moxiao.studypilot.learning.domain.LearningGoalRepository;
import com.moxiao.studypilot.learning.api.UpdateLearningGoalRequest;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import org.springframework.stereotype.Service;

import java.time.LocalDate;
import java.util.List;

@Service
public class CreateLearningGoalService {

    private final LearningGoalRepository learningGoalRepository;

    public CreateLearningGoalService(LearningGoalRepository learningGoalRepository) {
        this.learningGoalRepository = learningGoalRepository;
    }

    public LearningGoal create(
            String ownerId,
            String title,
            LocalDate targetDate,
            int weeklyStudyHours
    ) {
        LearningGoal goal = new LearningGoal(title, targetDate, weeklyStudyHours);
        return learningGoalRepository.save(ownerId, goal);
    }

    public List<LearningGoal> list(String ownerId) {
        return learningGoalRepository.findAllByOwnerId(ownerId);
    }

    public LearningGoal get(String ownerId, String goalId) {
        return learningGoalRepository.findByIdAndOwnerId(goalId, ownerId)
                .orElseThrow(() -> new ResourceNotFoundException("学习目标不存在"));
    }

    public LearningGoal update(
            String ownerId,
            String goalId,
            UpdateLearningGoalRequest request
    ) {
        LearningGoal existing = get(ownerId, goalId);
        LearningGoal updated = new LearningGoal(
                existing.id(),
                request.title(),
                request.targetDate(),
                request.weeklyStudyHours(),
                existing.status()
        );
        return learningGoalRepository.save(ownerId, updated);
    }

    public LearningGoal updatePartial(
            String ownerId,
            String goalId,
            String title,
            LocalDate targetDate,
            Integer weeklyStudyHours
    ) {
        LearningGoal existing = get(ownerId, goalId);
        LearningGoal updated = new LearningGoal(
                existing.id(),
                title != null && !title.isBlank() ? title.trim() : existing.title(),
                targetDate != null ? targetDate : existing.targetDate(),
                weeklyStudyHours != null ? weeklyStudyHours : existing.weeklyStudyHours(),
                existing.status()
        );
        return learningGoalRepository.save(ownerId, updated);
    }

    public void delete(String ownerId, String goalId) {
        get(ownerId, goalId);
        learningGoalRepository.deleteByIdAndOwnerId(goalId, ownerId);
    }
}
