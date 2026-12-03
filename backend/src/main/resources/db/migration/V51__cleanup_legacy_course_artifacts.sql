ALTER TABLE quizzes DROP CONSTRAINT fk_quizzes_lesson;
ALTER TABLE legacy_lesson_roadmap_mappings DROP CONSTRAINT fk_legacy_mapping_lesson;

DROP TABLE IF EXISTS legacy_learning_evidence;
DROP TABLE IF EXISTS lesson_progress;
DROP TABLE IF EXISTS lesson_sources;
DROP TABLE IF EXISTS lessons;
DROP TABLE IF EXISTS course_modules;
DROP TABLE IF EXISTS courses;
