package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.agent.application.AgentRateLimiter;
import com.moxiao.studypilot.agent.application.RedisLuaRateLimiter;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateEntity;
import com.moxiao.studypilot.roadmap.infrastructure.RoadmapTemplateJpaRepository;
import com.moxiao.studypilot.shared.cache.LocalRedis;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIf;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static com.moxiao.studypilot.roadmap.application.RoadmapCatalogCacheTest.cache;
import static com.moxiao.studypilot.roadmap.application.RoadmapCatalogCacheTest.resource;
import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;
import static org.mockito.Mockito.*;

@EnabledIf("redisAvailable")
class HighConcurrencyRedisIntegrationTest {
    static boolean redisAvailable() {
        return LocalRedis.available();
    }

    @Test
    void sharedLuaWindowAdmitsExactlyTheConfiguredQuotaUnderConcurrency() throws Exception {
        try (var server = new LocalRedis(); var first = connection(server); var second = connection(server)) {
            var meters = new SimpleMeterRegistry();
            var window = Duration.ofSeconds(10);
            var one = limiter(template(first), meters, window);
            var two = limiter(template(second), meters, window);
            var pool = Executors.newFixedThreadPool(16);
            try {
                List<Future<AgentRateLimiter.Decision>> decisions = new ArrayList<>();
                for (int i = 0; i < 100; i++) {
                    var instance = i % 2 == 0 ? one : two;
                    decisions.add(pool.submit(() -> instance.tryAcquire("shared")));
                }
                int allowed = 0;
                for (var decision : decisions) {
                    var result = decision.get(5, TimeUnit.SECONDS);
                    if (result.allowed()) {
                        allowed++;
                    } else {
                        assertThat(result.retryAfterSeconds()).isBetween(1L, 10L);
                    }
                }
                assertThat(allowed).isEqualTo(13);
                assertThat(template(first).opsForZSet().size("studypilot:ratelimit:agent_all:shared")).isEqualTo(13);
                assertThat(two.tryAcquire("other").allowed()).isTrue();
            } finally {
                pool.shutdownNow();
            }
            var shortWindow = new RedisLuaRateLimiter(template(first), meters, "global", 1,
                    Duration.ofMillis(400), new AgentRateLimiter(1, window));
            assertThat(shortWindow.tryAcquire("all").allowed()).isTrue();
            assertThat(shortWindow.tryAcquire("all").allowed()).isFalse();
            await().pollInterval(Duration.ofMillis(50)).atMost(Duration.ofSeconds(3))
                    .until(() -> shortWindow.tryAcquire("all").allowed());
        }
    }

    @Test
    void l2SerializesResourcesAndBroadcastEvictsBothLocalCaches() throws Exception {
        try (var server = new LocalRedis(); var first = connection(server); var second = connection(server)) {
            var firstRedis = template(first);
            var meters = new SimpleMeterRegistry();
            var one = cache(firstRedis, meters);
            var two = cache(template(second), meters);
            var subscription = new RoadmapCacheSubscription();
            var listener1 = subscription.roadmapCacheListener(first, one);
            var listener2 = subscription.roadmapCacheListener(second, two);
            try (AutoCloseable stop1 = listener1::destroy; AutoCloseable stop2 = listener2::destroy) {
                listener1.afterPropertiesSet();
                listener2.afterPropertiesSet();
                listener1.start();
                listener2.start();
                assertThat(listener1.isListening() && listener2.isListening()).isTrue();
                var title = new AtomicReference<>("Old");
                assertThat(one.resources("shared", () -> List.of(resource(title.get())))).containsExactly(resource("Old"));
                assertThat(two.resources("shared", () -> { throw new AssertionError("expected L2 hit"); }))
                        .containsExactly(resource("Old"));
                assertThat(meters.counter("studypilot_roadmap_cache", "layer", "l2", "result", "hit").count()).isEqualTo(1);
                title.set("New");
                one.evictNodeResourcesAfterCommit("shared");
                await().atMost(Duration.ofSeconds(3)).untilAsserted(() ->
                        assertThat(two.resources("shared", () -> List.of(resource(title.get())))).containsExactly(resource("New")));
                assertThat(one.resources("shared", () -> List.of(resource(title.get())))).containsExactly(resource("New"));
            }

            var templates = mock(RoadmapTemplateJpaRepository.class);
            var missing = new RoadmapCatalogCache(templates, null, null, null, null, firstRedis, new ObjectMapper(), meters,
                    64, Duration.ofMinutes(1), Duration.ofMinutes(10), Duration.ZERO, Duration.ofSeconds(30));
            when(templates.findById("missing")).thenReturn(Optional.<RoadmapTemplateEntity>empty());
            assertThat(missing.template("missing")).isEmpty();
            assertThat(firstRedis.opsForValue().get("studypilot:roadmap:template:missing")).isEqualTo("__NULL__");
            assertThat(firstRedis.getExpire("studypilot:roadmap:template:missing")).isBetween(1L, 30L);
            assertThat(missing.template("missing")).isEmpty();
            verify(templates).findById("missing");
        }
    }

    private static TestConnection connection(LocalRedis server) {
        var factory = new TestConnection(server.port());
        factory.afterPropertiesSet();
        return factory;
    }

    private static StringRedisTemplate template(LettuceConnectionFactory factory) {
        return new StringRedisTemplate(factory);
    }

    private static RedisLuaRateLimiter limiter(StringRedisTemplate redis, SimpleMeterRegistry meters, Duration window) {
        return new RedisLuaRateLimiter(redis, meters, "agent_all", 13, window, new AgentRateLimiter(13, window));
    }
    private static class TestConnection extends LettuceConnectionFactory implements AutoCloseable {
        TestConnection(int port) {
            super("127.0.0.1", port);
        }

        @Override
        public void close() {
            destroy();
        }
    }
}
