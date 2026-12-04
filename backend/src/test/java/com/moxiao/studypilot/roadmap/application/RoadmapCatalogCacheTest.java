package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.roadmap.admin.AdminResourceService.NodeResource;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.*;

class RoadmapCatalogCacheTest {
    static RoadmapCatalogCache cache(StringRedisTemplate redis, SimpleMeterRegistry meters) {
        return new RoadmapCatalogCache(null, null, null, null, null, redis, new ObjectMapper(), meters,
                64, Duration.ofMinutes(1), Duration.ofMinutes(10), Duration.ZERO, Duration.ofSeconds(30));
    }

    @Test
    void redisFailureUsesSingleDatabaseLoadThenLocalHits() throws Exception {
        var redis = mock(StringRedisTemplate.class);
        ValueOperations<String, String> values = mock(ValueOperations.class);
        when(redis.opsForValue()).thenReturn(values);
        when(values.multiGet(anyList())).thenThrow(new RedisConnectionFailureException("test Redis unavailable"));
        var meters = new SimpleMeterRegistry();
        var cache = cache(redis, meters);
        var loads = new AtomicInteger();
        var ready = new CountDownLatch(8);
        var start = new CountDownLatch(1);
        var pool = Executors.newFixedThreadPool(8);
        try {
            var futures = new ArrayList<java.util.concurrent.Future<List<NodeResource>>>();
            for (int i = 0; i < 8; i++) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    if (!start.await(3, TimeUnit.SECONDS)) throw new IllegalStateException("start timeout");
                    return cache.resources("cold", () -> {
                        loads.incrementAndGet();
                        return List.of(resource("Fresh"));
                    });
                }));
            }
            assertThat(ready.await(3, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            for (var future : futures) assertThat(future.get(3, TimeUnit.SECONDS)).containsExactly(resource("Fresh"));
        } finally {
            pool.shutdownNow();
        }
        assertThat(loads.get()).isEqualTo(1);
        assertThat(meters.counter("studypilot_roadmap_cache", "layer", "l2", "result", "error_fallback").count()).isEqualTo(1);
        assertThat(meters.counter("studypilot_roadmap_cache", "layer", "l1", "result", "hit").count()).isEqualTo(7);
    }

    @Test
    void nodeResourceEvictionRunsAfterCommitAndNegativeEntriesAvoidRepeatedReads() {
        var meters = new SimpleMeterRegistry();
        var cache = cache(null, meters);
        assertThat(cache.resources("node", List::of)).isEmpty();
        TransactionSynchronizationManager.initSynchronization();
        try {
            cache.evictNodeResourcesAfterCommit("node");
            assertThat(cache.resources("node", () -> List.of(resource("New")))).isEmpty();
            TransactionSynchronizationManager.getSynchronizations().forEach(TransactionSynchronization::afterCommit);
        } finally {
            TransactionSynchronizationManager.clearSynchronization();
        }
        assertThat(cache.resources("node", () -> List.of(resource("New")))).containsExactly(resource("New"));
        assertThat(meters.counter("studypilot_roadmap_cache", "layer", "l1", "result", "negative_hit").count()).isEqualTo(1);
    }

    static NodeResource resource(String title) {
        return new NodeResource("ref", title, "LINK", null, "https://example.test", null, null, null, null);
    }
}
