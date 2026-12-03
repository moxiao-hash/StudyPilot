package com.moxiao.studypilot.aimodel;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.moxiao.studypilot.admin.AdminAudit;
import com.moxiao.studypilot.aicredential.application.AiCredentialCipher;
import com.moxiao.studypilot.shared.error.ResourceNotFoundException;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.net.URI;
import java.time.Instant;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

@Service
public class AiModelProviderService {
    private static final String SELECT = """
            SELECT id, name, base_url, api_key_ciphertext, api_key_iv, api_key_masked,
                   active_model_id, models_json, is_active, updated_at
            FROM ai_model_providers WHERE
            """;

    private final JdbcTemplate jdbc;
    private final ObjectMapper mapper;
    private final AiCredentialCipher cipher;
    private final ProviderModelsClient modelsClient;
    private final AdminAudit audit;

    public AiModelProviderService(JdbcTemplate jdbc, ObjectMapper mapper, AiCredentialCipher cipher,
            ProviderModelsClient modelsClient, AdminAudit audit) {
        this.jdbc = jdbc;
        this.mapper = mapper;
        this.cipher = cipher;
        this.modelsClient = modelsClient;
        this.audit = audit;
    }

    @Transactional(readOnly = true)
    public Catalog list(String ownerId) {
        return catalog(ownerId, null);
    }

    @Transactional
    public Catalog save(String actor, String ownerId, Save request) {
        lockScope(ownerId);
        Stored previous = request.id() == null ? null : find(ownerId, request.id());
        String id = previous == null ? UUID.randomUUID().toString() : previous.view().id();
        String baseUrl = normalizeBaseUrl(request.baseUrl());
        List<Model> models = request.models() == null
                ? previous == null ? List.of() : previous.view().models() : request.models();
        if (models.stream().map(Model::id).distinct().count() != models.size()) {
            throw new IllegalArgumentException("模型 ID 不能重复");
        }
        boolean activate = Boolean.TRUE.equals(request.activate());
        if (activate) {
            deactivate(ownerId);
        }
        boolean active = activate || (previous != null && previous.view().active());
        String key = trimmed(request.apiKey());
        String encrypted = null;
        String iv = null;
        String masked = null;
        if (key != null) {
            validateHeaderKey(key);
            AiCredentialCipher.EncryptedValue value = cipher.encryptScoped(scope(ownerId), ownerId, id, key);
            encrypted = value.ciphertext();
            iv = value.iv();
            masked = key.length() <= 4 ? "****" : "****" + key.substring(key.length() - 4);
        } else if (previous != null && !Boolean.TRUE.equals(request.clearKey()) && baseUrl.equals(previous.view().baseUrl())) {
            encrypted = previous.ciphertext();
            iv = previous.iv();
            masked = previous.view().maskedKey();
        }
        String name = request.name().strip();
        String model = request.activeModel().strip();
        String modelsJson = mapper.writeValueAsString(models);
        if (previous == null) {
            jdbc.update("""
                    INSERT INTO ai_model_providers (id, scope, owner_id, name, base_url, api_key_ciphertext,
                        api_key_iv, api_key_masked, active_model_id, models_json, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """, id, scope(ownerId), ownerId, name, baseUrl, encrypted, iv, masked, model, modelsJson, active);
        } else {
            jdbc.update("""
                    UPDATE ai_model_providers SET name = ?, base_url = ?, api_key_ciphertext = ?, api_key_iv = ?,
                        api_key_masked = ?, active_model_id = ?, models_json = ?, is_active = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """, name, baseUrl, encrypted, iv, masked, model, modelsJson, active, id);
        }
        recordGlobal(actor, ownerId, "ADMIN_SAVE_AI_PROVIDER", id);
        return catalog(ownerId, find(ownerId, id).view());
    }

    @Transactional
    public Catalog activate(String actor, String ownerId, String id) {
        lockScope(ownerId);
        find(ownerId, id);
        deactivate(ownerId);
        jdbc.update("UPDATE ai_model_providers SET is_active = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = ?", id);
        recordGlobal(actor, ownerId, "ADMIN_ACTIVATE_AI_PROVIDER", id);
        return catalog(ownerId, null);
    }

    @Transactional
    public Catalog useDefault(String ownerId) {
        lockScope(ownerId);
        deactivate(ownerId);
        return catalog(ownerId, null);
    }

    @Transactional
    public Catalog delete(String actor, String ownerId, String id) {
        lockScope(ownerId);
        find(ownerId, id);
        jdbc.update("DELETE FROM ai_model_providers WHERE id = ?", id);
        recordGlobal(actor, ownerId, "ADMIN_DELETE_AI_PROVIDER", id);
        return catalog(ownerId, null);
    }

    public FetchResult fetch(String actor, String ownerId, Fetch request) {
        Stored stored = trimmed(request.providerId()) == null ? null : find(ownerId, request.providerId());
        String baseUrl = trimmed(request.baseUrl()) == null && stored != null
                ? stored.view().baseUrl() : normalizeBaseUrl(request.baseUrl());
        String key = trimmed(request.apiKey());
        if (key == null && stored != null && stored.view().keyConfigured()) {
            if (!baseUrl.equals(stored.view().baseUrl())) {
                throw new IllegalArgumentException("更改地址后必须提供新的 API Key");
            }
            key = decrypt(ownerId, stored);
        }
        if (key != null) {
            validateHeaderKey(key);
        }
        ProviderModelsClient.Discovery discovery = modelsClient.fetch(baseUrl, key);
        recordGlobal(actor, ownerId, "ADMIN_FETCH_AI_MODELS", stored == null ? "models" : stored.view().id());
        return new FetchResult(discovery.resolvedBaseUrl(), discovery.models(), discovery.models().size());
    }

    @Transactional(readOnly = true)
    public Resolution resolve(String ownerId) {
        return effectiveProvider(ownerId)
                .map(effective -> resolution(effective.ownerId(), effective.provider()))
                .orElseGet(() -> new Resolution(false, "NONE", null, null, null, null, null, null, null, null));
    }

    @Transactional(readOnly = true)
    public Optional<EffectiveModelStatus> effectiveModelStatus(String ownerId) {
        return effectiveProvider(ownerId).map(effective -> {
            Provider provider = effective.provider().view();
            return new EffectiveModelStatus(scope(effective.ownerId()), provider.name(), provider.activeModel());
        });
    }

    private Optional<EffectiveProvider> effectiveProvider(String ownerId) {
        Stored personal = ownerId == null ? null : effective(ownerId);
        if (personal != null) {
            return Optional.of(new EffectiveProvider(ownerId, personal));
        }
        return Optional.ofNullable(effective(null)).map(global -> new EffectiveProvider(null, global));
    }

    private Catalog catalog(String ownerId, Provider saved) {
        List<Provider> providers = listStored(ownerId).stream().map(Stored::view).toList();
        Provider active = providers.stream().filter(Provider::active).findFirst().orElse(null);
        String activeProviderId = active == null ? null : active.id();
        if (ownerId == null) {
            return new Catalog(activeProviderId, providers, saved, null, null);
        }
        Stored global = effective(null);
        String source = active != null && active.keyConfigured() ? "USER" : global == null ? "NONE" : "GLOBAL_DEFAULT";
        GlobalDefault summary = global == null ? new GlobalDefault(false, null, null)
                : new GlobalDefault(true, global.view().name(), global.view().activeModel());
        return new Catalog(activeProviderId, providers, saved, source, summary);
    }

    private Resolution resolution(String ownerId, Stored stored) {
        Provider provider = stored.view();
        Model model = provider.models().stream().filter(m -> m.id().equals(provider.activeModel())).findFirst().orElse(null);
        return new Resolution(true, scope(ownerId), provider.id(), provider.name(), provider.baseUrl(),
                provider.activeModel(), decrypt(ownerId, stored), model == null || model.reasoningEffort() == null
                ? "off" : model.reasoningEffort().name(), model == null ? null : model.contextWindow(),
                model == null ? null : model.maxTokens());
    }

    private String decrypt(String ownerId, Stored stored) {
        return cipher.decryptScoped(scope(ownerId), ownerId, stored.view().id(), stored.ciphertext(), stored.iv());
    }

    private Stored effective(String ownerId) {
        return jdbc.query(SELECT + scopePredicate(ownerId) +
                " AND is_active = TRUE AND api_key_ciphertext IS NOT NULL ORDER BY updated_at DESC, id LIMIT 1",
                rows(), scopeArgs(ownerId)).stream().findFirst().orElse(null);
    }

    private List<Stored> listStored(String ownerId) {
        return jdbc.query(SELECT + scopePredicate(ownerId) + " ORDER BY created_at, id", rows(), scopeArgs(ownerId));
    }

    private Stored find(String ownerId, String id) {
        Object[] params = ownerId == null ? new Object[]{id} : new Object[]{ownerId, id};
        return jdbc.query(SELECT + scopePredicate(ownerId) + " AND id = ?", rows(), params).stream().findFirst()
                .orElseThrow(() -> new ResourceNotFoundException("模型提供商不存在"));
    }

    private RowMapper<Stored> rows() {
        return (rs, row) -> {
            String key = rs.getString("api_key_ciphertext");
            List<Model> models = mapper.readValue(rs.getString("models_json"), new TypeReference<>() {});
            Provider provider = new Provider(rs.getString("id"), rs.getString("name"), rs.getString("base_url"),
                    rs.getString("active_model_id"), models, key != null, rs.getString("api_key_masked"),
                    rs.getBoolean("is_active"), rs.getTimestamp("updated_at").toInstant());
            return new Stored(provider, key, rs.getString("api_key_iv"));
        };
    }

    private void deactivate(String ownerId) {
        jdbc.update("UPDATE ai_model_providers SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP WHERE "
                + scopePredicate(ownerId) + " AND is_active = TRUE", scopeArgs(ownerId));
    }

    private void lockScope(String ownerId) {
        List<String> locked = ownerId == null
                ? jdbc.queryForList("SELECT id FROM app_users WHERE role = 'ADMIN' AND status = 'ACTIVE' ORDER BY id FOR UPDATE", String.class)
                : jdbc.queryForList("SELECT id FROM app_users WHERE id = ? FOR UPDATE", String.class, ownerId);
        if (locked.isEmpty()) {
            throw new ResourceNotFoundException("配置所属账号不存在");
        }
    }

    private void recordGlobal(String actor, String ownerId, String action, String id) {
        if (ownerId == null) {
            audit.record(actor, action, "AI_MODEL_PROVIDER", id);
        }
    }

    private static String scope(String ownerId) {
        return ownerId == null ? "GLOBAL_DEFAULT" : "USER";
    }

    private static String scopePredicate(String ownerId) {
        return ownerId == null ? "scope = 'GLOBAL_DEFAULT' AND owner_id IS NULL" : "scope = 'USER' AND owner_id = ?";
    }

    private static Object[] scopeArgs(String ownerId) {
        return ownerId == null ? new Object[0] : new Object[]{ownerId};
    }

    private static String trimmed(String value) {
        return value == null || value.isBlank() ? null : value.strip();
    }

    private static void validateHeaderKey(String key) {
        if (!key.chars().allMatch(ch -> ch > 32 && ch < 127)) {
            throw new IllegalArgumentException("API Key 格式无效");
        }
    }

    private static String normalizeBaseUrl(String text) {
        String base = Objects.toString(trimmed(text), "").replaceAll("/+$", "");
        URI uri = URI.create(base);
        if (base.length() > 512 || !base.startsWith("https://") || uri.getHost() == null
                || uri.getUserInfo() != null || uri.getRawQuery() != null || uri.getRawFragment() != null
                || uri.getPort() == 0 || uri.getPort() > 65535) {
            throw new IllegalArgumentException("baseUrl 必须是有效的 HTTPS 服务地址");
        }
        return base;
    }

    public enum ReasoningEffort { off, low, high, max }

    public record Model(@NotBlank @Size(max = 160) String id, ReasoningEffort reasoningEffort,
            @Min(1) Integer contextWindow, @Min(1) Integer maxTokens) {}

    public record Save(String id, @NotBlank @Size(max = 80) String name, @NotBlank @Size(max = 512) String baseUrl,
            @NotBlank @Size(max = 160) String activeModel, @Size(max = 2000) List<@NotNull @Valid Model> models,
            @Size(max = 8192) String apiKey, Boolean clearKey, Boolean activate) {}

    public record Fetch(@Size(max = 512) String baseUrl, @Size(max = 8192) String apiKey, String providerId) {}

    public record FetchResult(String baseUrl, List<String> models, int count) {}

    public record Provider(String id, String name, String baseUrl, String activeModel, List<Model> models,
            boolean keyConfigured, String maskedKey, boolean active, Instant updatedAt) {}

    public record Catalog(@JsonInclude(JsonInclude.Include.ALWAYS) String activeProviderId, List<Provider> providers,
            @JsonInclude(JsonInclude.Include.NON_NULL) Provider provider,
            @JsonInclude(JsonInclude.Include.NON_NULL) String effectiveSource,
            @JsonInclude(JsonInclude.Include.NON_NULL) GlobalDefault globalDefault) {}

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record GlobalDefault(boolean configured, String name, String model) {}

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record Resolution(boolean configured, String source, String providerId, String provider, String baseUrl,
            String model, String apiKey, String reasoningEffort, Integer contextWindow, Integer maxTokens) {}

    public record EffectiveModelStatus(String source, String provider, String model) {}

    private record EffectiveProvider(String ownerId, Stored provider) {}

    private record Stored(Provider view, String ciphertext, String iv) {}
}
