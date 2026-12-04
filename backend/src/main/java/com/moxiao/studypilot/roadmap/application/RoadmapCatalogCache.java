package com.moxiao.studypilot.roadmap.application;

import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.Expiry;
import com.moxiao.studypilot.roadmap.admin.AdminResourceService.NodeResource;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapModuleJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodeJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapNodePrerequisiteJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapStageJpaRepository;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateJpaRepository;
import com.moxiao.studypilot.shared.cache.AfterCommit;
import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.stereotype.Component;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Supplier;
import java.util.stream.Collectors;

import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Module;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Node;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Prerequisite;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Stage;
import com.moxiao.studypilot.roadmap.application.CachedRoadmapTemplateSnapshot.Template;

@Component
public class RoadmapCatalogCache {
    static final String CHANNEL = "studypilot:cache:evict:roadmap";
    private static final Logger LOG = LoggerFactory.getLogger(RoadmapCatalogCache.class);
    private static final String TEMPLATE = "studypilot:roadmap:template:";
    private static final String RESOURCE = "studypilot:roadmap:node-resources:";
    private static final String FENCE = "studypilot:roadmap:invalidation";
    private static final String EMPTY = "__NULL__";
    private static final RedisScript<Long> STORE = RedisScript.of("""
            if (redis.call('GET', KEYS[1]) or '') ~= ARGV[1] then return 0 end
            redis.call('SET', KEYS[2], ARGV[2], 'PX', ARGV[3])
            return 1
            """, Long.class);
    private static final RedisScript<Long> EVICT = RedisScript.of("""
            redis.call('SET', KEYS[1], ARGV[1])
            for index = 2, #KEYS do
                redis.call('DEL', KEYS[index])
            end
            return 1
            """, Long.class);

    private final RoadmapTemplateJpaRepository templates;
    private final RoadmapStageJpaRepository stages;
    private final RoadmapModuleJpaRepository modules;
    private final RoadmapNodeJpaRepository nodes;
    private final RoadmapNodePrerequisiteJpaRepository prerequisites;
    private final StringRedisTemplate redis;
    private final ObjectMapper json;
    private final MeterRegistry meters;
    private final Cache<String, Optional<?>> local;
    private final Duration l2Ttl;
    private final Duration jitter;
    private final Duration negativeTtl;
    private final Object[] stripes = new Object[64];

    @Autowired
    public RoadmapCatalogCache(RoadmapTemplateJpaRepository templates, RoadmapStageJpaRepository stages,
            RoadmapModuleJpaRepository modules, RoadmapNodeJpaRepository nodes,
            RoadmapNodePrerequisiteJpaRepository prerequisites, ObjectProvider<StringRedisTemplate> redisProvider,
            ObjectMapper json, MeterRegistry meters,
            @Value("${studypilot.redis.enabled:false}") boolean redisEnabled,
            @Value("${studypilot.roadmap.cache.maximum-size:64}") long size,
            @Value("${studypilot.roadmap.cache.l1-ttl:60s}") Duration l1Ttl,
            @Value("${studypilot.roadmap.cache.l2-ttl:600s}") Duration l2Ttl,
            @Value("${studypilot.roadmap.cache.jitter:120s}") Duration jitter,
            @Value("${studypilot.roadmap.cache.negative-ttl:30s}") Duration negativeTtl) {
        this(templates, stages, modules, nodes, prerequisites, redisEnabled ? redisProvider.getObject() : null,
                json, meters, size, l1Ttl, l2Ttl, jitter, negativeTtl);
    }

    RoadmapCatalogCache(RoadmapTemplateJpaRepository templates, RoadmapStageJpaRepository stages,
            RoadmapModuleJpaRepository modules, RoadmapNodeJpaRepository nodes,
            RoadmapNodePrerequisiteJpaRepository prerequisites, StringRedisTemplate redis,
            ObjectMapper json, MeterRegistry meters, long size, Duration l1Ttl, Duration l2Ttl,
            Duration jitter, Duration negativeTtl) {
        this.templates = templates;
        this.stages = stages;
        this.modules = modules;
        this.nodes = nodes;
        this.prerequisites = prerequisites;
        this.redis = redis;
        this.json = json;
        this.meters = meters;
        this.l2Ttl = l2Ttl;
        this.jitter = jitter;
        this.negativeTtl = negativeTtl;
        Duration localNegativeTtl = l1Ttl.compareTo(negativeTtl) < 0 ? l1Ttl : negativeTtl;
        local = Caffeine.newBuilder().maximumSize(size)
                .expireAfter(Expiry.<String, Optional<?>>creating((key, value) ->
                        value.isEmpty() ? localNegativeTtl : l1Ttl)).build();
        Arrays.setAll(stripes, ignored -> new Object());
    }

    Optional<CachedRoadmapTemplateSnapshot> template(String id) {
        return get(TEMPLATE + id, CachedRoadmapTemplateSnapshot.class, () -> readTemplate(id));
    }

    List<NodeResource> resources(String nodeId, Supplier<List<NodeResource>> load) {
        return get(RESOURCE + nodeId, CachedNodeResources.class, () -> {
            List<NodeResource> items = load.get();
            return items.isEmpty() ? Optional.empty() : Optional.of(new CachedNodeResources(items));
        }).map(CachedNodeResources::items).orElseGet(List::of);
    }

    private Optional<CachedRoadmapTemplateSnapshot> readTemplate(String id) {
        return templates.findById(id).map(row -> {
            List<Stage> templateStages = stages.findAllByTemplateIdOrderByStageOrderAsc(id)
                    .stream().map(Stage::from).toList();
            var stageOrder = templateStages.stream().collect(Collectors.toMap(Stage::id, Stage::stageOrder));
            List<Node> templateNodes = nodes.findAllByTemplateIdOrderByStageIdAscNodeOrderAsc(id)
                    .stream().map(Node::from)
                    .sorted(Comparator.comparingInt((Node node) -> stageOrder.getOrDefault(node.stageId(), Integer.MAX_VALUE))
                            .thenComparingInt(Node::nodeOrder)).toList();
            return new CachedRoadmapTemplateSnapshot(Template.from(row), templateStages,
                    modules.findAllByTemplateIdOrderByStageIdAscModuleOrderAsc(id).stream().map(Module::from).toList(),
                    templateNodes, prerequisites.findAllByTemplateId(id).stream().map(Prerequisite::from).toList());
        });
    }

    private <T> Optional<T> get(String key, Class<T> type, Supplier<Optional<T>> load) {
        Integer isolation = TransactionSynchronizationManager.getCurrentTransactionIsolationLevel();
        if (TransactionSynchronizationManager.isActualTransactionActive()
                && (!TransactionSynchronizationManager.isCurrentTransactionReadOnly()
                    || !Integer.valueOf(TransactionDefinition.ISOLATION_READ_COMMITTED).equals(isolation))) {
            // A caller may hold a historical DB snapshot or uncommitted writes.
            return loadFromDatabase(load);
        }
        Optional<?> cached = local.getIfPresent(key);
        if (cached != null) {
            count("l1", cached.isEmpty() ? "negative_hit" : "hit");
            return cached.map(type::cast);
        }
        synchronized (stripe(key)) {
            cached = local.getIfPresent(key);
            if (cached != null) {
                count("l1", cached.isEmpty() ? "negative_hit" : "hit");
                return cached.map(type::cast);
            }
            count("l1", "miss");
            Optional<T> value = loadShared(key, type, load);
            local.put(key, value);
            return value;
        }
    }

    private <T> Optional<T> loadShared(String key, Class<T> type, Supplier<Optional<T>> load) {
        String fence = null;
        if (redis != null) {
            try {
                List<String> values = redis.opsForValue().multiGet(List.of(FENCE, key));
                String value = values.get(1);
                if (EMPTY.equals(value)) {
                    count("l2", "negative_hit");
                    return Optional.empty();
                }
                if (value != null) {
                    T result = json.readValue(value, type);
                    count("l2", "hit");
                    return Optional.of(result);
                }
                fence = values.get(0) == null ? "" : values.get(0);
                count("l2", "miss");
            } catch (RuntimeException error) {
                fallback(error);
            }
        }
        Optional<T> result = loadFromDatabase(load);
        if (fence != null) {
            try {
                long millis = result.isEmpty() ? negativeTtl.toMillis()
                        : l2Ttl.toMillis() + ThreadLocalRandom.current().nextLong(jitter.toMillis() + 1);
                redis.execute(STORE, List.of(FENCE, key), fence,
                        result.map(json::writeValueAsString).orElse(EMPTY), Long.toString(millis));
            } catch (RuntimeException error) {
                fallback(error);
            }
        }
        return result;
    }

    private <T> Optional<T> loadFromDatabase(Supplier<Optional<T>> load) {
        Optional<T> result = load.get();
        count("db", result.isPresent() ? "hit" : "miss");
        return result;
    }

    public void evictTemplateAfterCommit(String id) {
        AfterCommit.run(() -> evict(List.of(TEMPLATE + id)));
    }

    public void evictNodeResourcesAfterCommit(String id) {
        if (id != null) {
            evictNodeResourcesAfterCommit(List.of(id));
        }
    }

    public void evictNodeResourcesAfterCommit(List<String> ids) {
        if (!ids.isEmpty()) {
            List<String> keys = ids.stream().map(id -> RESOURCE + id).toList();
            AfterCommit.run(() -> evict(keys));
        }
    }

    private void evict(List<String> keys) {
        boolean sharedEvicted = false;
        if (redis != null) {
            var scriptKeys = new ArrayList<String>(keys.size() + 1);
            scriptKeys.add(FENCE);
            scriptKeys.addAll(keys);
            try {
                redis.execute(EVICT, scriptKeys, UUID.randomUUID().toString());
                sharedEvicted = true;
            } catch (RuntimeException error) {
                fallback(error);
            }
        }
        keys.forEach(this::invalidateLocal);
        if (sharedEvicted) {
            try {
                redis.convertAndSend(CHANNEL, String.join("\n", keys));
            } catch (RuntimeException error) {
                fallback(error);
            }
        }
    }

    void invalidateLocal(String key) {
        synchronized (stripe(key)) {
            local.invalidate(key);
        }
    }

    void invalidateAllLocal() {
        local.invalidateAll();
    }

    private Object stripe(String key) {
        return stripes[Math.floorMod(key.hashCode(), stripes.length)];
    }

    private void fallback(RuntimeException error) {
        count("l2", "error_fallback");
        LOG.warn("Roadmap Redis cache unavailable ({})", error.getClass().getSimpleName());
    }

    private void count(String layer, String result) {
        meters.counter("studypilot_roadmap_cache", "layer", layer, "result", result).increment();
    }

    private record CachedNodeResources(List<NodeResource> items) {
        private CachedNodeResources {
            items = List.copyOf(items);
        }
    }
}
