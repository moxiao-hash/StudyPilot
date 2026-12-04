-- Support ordered SKIP LOCKED scans without locking candidates just to sort them.
CREATE INDEX idx_material_jobs_claim_order ON material_processing_jobs (created_at);
CREATE INDEX idx_coding_job_claim_order ON coding_evaluation_jobs (created_at);
CREATE INDEX idx_roadmap_quiz_job_claim_order ON roadmap_quiz_generation_jobs (created_at, retry_sequence);
CREATE INDEX idx_roadmap_diagnostic_claim_order ON roadmap_diagnostics (created_at);
CREATE INDEX idx_stage_graduation_claim_order ON roadmap_stage_graduations (created_at);
CREATE INDEX idx_assistant_automation_job_claim_order ON assistant_automation_jobs (scheduled_for, created_at);
