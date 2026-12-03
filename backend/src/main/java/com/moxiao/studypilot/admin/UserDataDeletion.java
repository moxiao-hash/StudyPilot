package com.moxiao.studypilot.admin;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
class UserDataDeletion {
    // Child rows precede their parents. Owner IDs constrain all directly owned tables.
    private static final List<String> DELETES = List.of(
            "DELETE FROM agent_grant_scopes WHERE grant_id IN (SELECT id FROM agent_grants WHERE owner_id = ?)",
            "DELETE FROM agent_tool_actions WHERE owner_id = ?",
            "DELETE FROM ai_credentials WHERE owner_id = ?",
            "DELETE FROM artifact_review_previews WHERE owner_id = ?",
            "DELETE FROM assistant_automation_jobs WHERE owner_id = ?",
            "DELETE FROM assistant_automation_settings WHERE owner_id = ?",
            "DELETE FROM assistant_model_usage WHERE owner_id = ?",
            "DELETE FROM assistant_usage_reservation WHERE owner_id = ?",
            "DELETE FROM assistant_usage_budget WHERE owner_id = ?",
            "DELETE FROM audit_logs WHERE owner_id = ?",
            "DELETE FROM coding_evaluation_jobs WHERE attempt_id IN (SELECT id FROM quiz_attempts WHERE owner_id = ?)",
            "DELETE FROM learning_plan_versions WHERE plan_id IN (SELECT id FROM learning_plans WHERE owner_id = ?)",
            "DELETE FROM legacy_learning_evidence WHERE owner_id = ?",
            "DELETE FROM lesson_progress WHERE owner_id = ?",
            "DELETE FROM mastery_evidence WHERE owner_id = ?",
            "DELETE FROM mastery_records WHERE owner_id = ?",
            "DELETE FROM material_chunks WHERE material_id IN (SELECT id FROM materials WHERE owner_id = ?)",
            "DELETE FROM material_knowledge_points WHERE material_id IN (SELECT id FROM materials WHERE owner_id = ?)",
            "DELETE FROM material_processing_jobs WHERE material_id IN (SELECT id FROM materials WHERE owner_id = ?)",
            "DELETE FROM material_processing_warnings WHERE material_id IN (SELECT id FROM materials WHERE owner_id = ?)",
            "DELETE FROM material_tags WHERE material_id IN (SELECT id FROM materials WHERE owner_id = ?)",
            "DELETE FROM notifications WHERE owner_id = ?",
            "DELETE FROM plan_adjustments WHERE owner_id = ?",
            "DELETE FROM question_correct_answers WHERE question_id IN (SELECT id FROM quiz_questions WHERE quiz_id IN (SELECT id FROM quizzes WHERE owner_id = ?))",
            "DELETE FROM question_options WHERE question_id IN (SELECT id FROM quiz_questions WHERE quiz_id IN (SELECT id FROM quizzes WHERE owner_id = ?))",
            "DELETE FROM quiz_question_sources WHERE question_id IN (SELECT id FROM quiz_questions WHERE quiz_id IN (SELECT id FROM quizzes WHERE owner_id = ?))",
            "DELETE FROM roadmap_artifact_reviews WHERE owner_id = ?",
            "DELETE FROM roadmap_diagnostics WHERE owner_id = ?",
            "DELETE FROM roadmap_quiz_generation_jobs WHERE owner_id = ?",
            "DELETE FROM roadmap_schedule_items WHERE schedule_id IN (SELECT id FROM roadmap_schedule_states WHERE owner_id = ?)",
            "DELETE FROM roadmap_stage_graduations WHERE owner_id = ?",
            "DELETE FROM roadmap_upgrades WHERE owner_id = ?",
            "DELETE FROM task_changes WHERE task_id IN (SELECT id FROM learning_tasks WHERE owner_id = ?)",
            "DELETE FROM user_sessions WHERE user_id = ?",
            "DELETE FROM user_settings WHERE user_id = ?",
            "DELETE FROM web_search_results WHERE owner_id = ?",
            "DELETE FROM weekly_availability WHERE user_id = ?",
            "DELETE FROM wrong_question_events WHERE owner_id = ?",
            "DELETE FROM wrong_question_review_items WHERE review_id IN (SELECT id FROM wrong_question_reviews WHERE owner_id = ?)",
            "DELETE FROM agent_grants WHERE owner_id = ?",
            "DELETE FROM assistant_automation_rules WHERE owner_id = ?",
            "DELETE FROM learning_tasks WHERE owner_id = ?",
            "DELETE FROM quiz_attempts WHERE owner_id = ?",
            "DELETE FROM roadmap_artifacts WHERE owner_id = ?",
            "DELETE FROM roadmap_node_check_ins WHERE owner_id = ?",
            "DELETE FROM roadmap_schedule_states WHERE owner_id = ?",
            "DELETE FROM runner_executions WHERE owner_id = ?",
            "DELETE FROM web_search_sessions WHERE owner_id = ?",
            "DELETE FROM wrong_question_entries WHERE owner_id = ?",
            "DELETE FROM wrong_question_reviews WHERE owner_id = ?",
            "DELETE FROM agent_executions WHERE owner_id = ?",
            "DELETE FROM learning_plans WHERE owner_id = ?",
            "DELETE FROM project_workspaces WHERE owner_id = ?",
            "DELETE FROM quiz_questions WHERE quiz_id IN (SELECT id FROM quizzes WHERE owner_id = ?)",
            "DELETE FROM learning_goals WHERE owner_id = ?",
            "DELETE FROM quizzes WHERE owner_id = ?",
            "DELETE FROM materials WHERE owner_id = ?",
            "DELETE FROM user_roadmap_nodes WHERE owner_id = ?",
            "DELETE FROM user_roadmaps WHERE owner_id = ?"
    );

    private final JdbcTemplate jdbc;

    UserDataDeletion(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    void delete(String ownerId) {
        for (String sql : DELETES) {
            jdbc.update(sql, ownerId);
        }
    }
}
