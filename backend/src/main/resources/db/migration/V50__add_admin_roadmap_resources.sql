ALTER TABLE roadmap_templates ADD COLUMN managed_by_admin BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE roadmap_resources (
    id VARCHAR(36) PRIMARY KEY,
    template_id VARCHAR(36),
    stage_id VARCHAR(80),
    module_id VARCHAR(100),
    node_id VARCHAR(100),
    title VARCHAR(200) NOT NULL,
    resource_type VARCHAR(30) NOT NULL,
    description VARCHAR(2000),
    url VARCHAR(2048),
    file_storage_key VARCHAR(500),
    original_filename VARCHAR(255),
    content_type VARCHAR(120),
    file_size_bytes BIGINT,
    sort_order INT NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_by VARCHAR(36),
    created_at TIMESTAMP(6) NOT NULL,
    updated_at TIMESTAMP(6) NOT NULL,
    CONSTRAINT fk_roadmap_resource_template FOREIGN KEY (template_id) REFERENCES roadmap_templates (id) ON DELETE SET NULL,
    CONSTRAINT fk_roadmap_resource_stage FOREIGN KEY (stage_id) REFERENCES roadmap_stages (id) ON DELETE SET NULL,
    CONSTRAINT fk_roadmap_resource_module FOREIGN KEY (module_id) REFERENCES roadmap_modules (id) ON DELETE SET NULL,
    CONSTRAINT fk_roadmap_resource_node FOREIGN KEY (node_id) REFERENCES roadmap_nodes (id) ON DELETE SET NULL,
    CONSTRAINT fk_roadmap_resource_creator FOREIGN KEY (created_by) REFERENCES app_users (id) ON DELETE SET NULL
);
CREATE INDEX idx_roadmap_resources_node ON roadmap_resources (node_id, enabled, sort_order);
CREATE INDEX idx_roadmap_resources_template ON roadmap_resources (template_id, enabled, sort_order);
