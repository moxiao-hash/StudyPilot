ALTER TABLE app_users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'USER';
ALTER TABLE app_users ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE';
ALTER TABLE app_users ADD COLUMN last_login_at TIMESTAMP(6);
ALTER TABLE app_users ADD COLUMN updated_at TIMESTAMP(6);
UPDATE app_users SET updated_at = created_at WHERE updated_at IS NULL;
CREATE INDEX idx_app_users_role_status ON app_users (role, status);

CREATE TABLE ai_model_providers (
    id VARCHAR(36) PRIMARY KEY,
    scope VARCHAR(20) NOT NULL,
    owner_id VARCHAR(36),
    name VARCHAR(80) NOT NULL,
    base_url VARCHAR(512) NOT NULL,
    api_key_ciphertext TEXT,
    api_key_iv VARCHAR(64),
    api_key_masked VARCHAR(32),
    active_model_id VARCHAR(160) NOT NULL,
    models_json LONGTEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP(6) NOT NULL,
    updated_at TIMESTAMP(6) NOT NULL,
    CONSTRAINT fk_ai_model_provider_owner FOREIGN KEY (owner_id) REFERENCES app_users (id) ON DELETE CASCADE,
    CONSTRAINT ck_ai_model_provider_scope CHECK ( (scope = 'GLOBAL_DEFAULT' AND owner_id IS NULL)
        OR (scope = 'USER' AND owner_id IS NOT NULL) )
);
CREATE INDEX idx_ai_model_providers_scope_active ON ai_model_providers (scope, is_active);
CREATE INDEX idx_ai_model_providers_owner_active ON ai_model_providers (owner_id, is_active);
