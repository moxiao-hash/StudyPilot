package com.moxiao.studypilot.auth.application;

import io.micrometer.core.instrument.MeterRegistry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Supplier;

@Component
@ConditionalOnProperty(name = "studypilot.redis.enabled", havingValue = "true")
public class RedisAuthSessionCache implements AuthSessionCache {
    private static final Logger LOG = LoggerFactory.getLogger(RedisAuthSessionCache.class);
    private static final String TOKEN = "studypilot:auth:token:";
    private static final String INDEX = "studypilot:auth:user-tokens:";
    private static final String FENCE = "studypilot:auth:invalidation";
    private static final String EMPTY = "__NULL__";

    private static final RedisScript<List> READ = RedisScript.of("""
            local fence = redis.call('GET', KEYS[1]) or ''
            local value = redis.call('GET', KEYS[2])
            if value and value ~= ARGV[2] then
                local valid, entry = pcall(cjson.decode, value)
                if not valid or redis.call('SISMEMBER', ARGV[1] .. entry.user.id, KEYS[2]) == 0 then
                    value = false
                end
            end
            return { fence, value }
            """, List.class);

    // The fence prevents a DB read started before a commit from repopulating an evicted token.
    private static final RedisScript<Long> STORE = RedisScript.of("""
            if (redis.call('GET', KEYS[1]) or '') ~= ARGV[1] then return 0 end
            if #KEYS == 3 then
                redis.call('SADD', KEYS[3], KEYS[2])
                redis.call('PEXPIRE', KEYS[3], ARGV[4])
            end
            redis.call('SET', KEYS[2], ARGV[2], 'PX', ARGV[3])
            return 1
            """, Long.class);
    private static final RedisScript<Long> EVICT = RedisScript.of("""
            redis.call('SET', KEYS[1], ARGV[1])
            if ARGV[2] == 'user' then
                for _, token in ipairs(redis.call('SMEMBERS', KEYS[2])) do
                    redis.call('DEL', token)
                end
            else
                local value = redis.call('GET', KEYS[2])
                if value then
                    local valid, entry = pcall(cjson.decode, value)
                    if valid and type(entry) == 'table' and entry.user then
                        redis.call('SREM', ARGV[3] .. entry.user.id, KEYS[2])
                    end
                end
            end
            return redis.call('DEL', KEYS[2])
            """, Long.class);

    private final StringRedisTemplate redis;
    private final ObjectMapper json;
    private final MeterRegistry meters;
    private final Duration ttl;
    private final Duration jitter;
    private final Duration negativeTtl;
    private final Duration negativeJitter;

    public RedisAuthSessionCache(StringRedisTemplate redis, ObjectMapper json, MeterRegistry meters,
            @Value("${studypilot.auth.cache.ttl:5m}") Duration ttl,
            @Value("${studypilot.auth.cache.jitter:60s}") Duration jitter,
            @Value("${studypilot.auth.cache.negative-ttl:30s}") Duration negativeTtl,
            @Value("${studypilot.auth.cache.negative-jitter:10s}") Duration negativeJitter) {
        this.redis = redis;
        this.json = json;
        this.meters = meters;
        this.ttl = ttl;
        this.jitter = jitter;
        this.negativeTtl = negativeTtl;
        this.negativeJitter = negativeJitter;
    }

    @Override
    public Optional<Session> get(String tokenHash, Supplier<Optional<Session>> load) {
        String key = TOKEN + tokenHash;
        String fence;
        try {
            List<?> values = redis.execute(READ, List.of(FENCE, key), INDEX, EMPTY);
            fence = (String) values.get(0);
            String value = (String) values.get(1);
            if (EMPTY.equals(value)) {
                count("negative_hit");
                return Optional.empty();
            }
            if (value != null) {
                Session session = json.readValue(value, Session.class);
                if (session.isValid()) {
                    count("hit");
                    return Optional.of(session);
                }
            }
        } catch (RuntimeException error) {
            fallback(error);
            return load.get();
        }
        count("miss");
        Optional<Session> loaded = load.get().filter(Session::isValid);
        try {
            if (loaded.isEmpty()) {
                redis.execute(STORE, List.of(FENCE, key), fence, EMPTY,
                        Long.toString(jitteredMillis(negativeTtl, negativeJitter)));
            } else {
                Session session = loaded.get();
                long millis = Math.min(jitteredMillis(ttl, jitter),
                        Duration.between(Instant.now(), session.expiresAt()).toMillis());
                if (millis > 0) {
                    redis.execute(STORE, List.of(FENCE, key, INDEX + session.user().id()), fence,
                            json.writeValueAsString(session), Long.toString(millis),
                            Long.toString(ttl.plus(jitter).toMillis()));
                }
            }
        } catch (RuntimeException error) {
            fallback(error);
        }
        return loaded;
    }

    @Override
    public void evictToken(String tokenHash) {
        evict(TOKEN + tokenHash, "token");
    }

    @Override
    public void evictUser(String userId) {
        evict(INDEX + userId, "user");
    }

    private void evict(String key, String scope) {
        try {
            redis.execute(EVICT, List.of(FENCE, key), UUID.randomUUID().toString(), scope, INDEX);
        } catch (RuntimeException error) {
            fallback(error);
        }
    }

    private static long jitteredMillis(Duration base, Duration jitter) {
        return base.toMillis() + ThreadLocalRandom.current().nextLong(jitter.toMillis() + 1);
    }

    private void fallback(RuntimeException error) {
        count("error_fallback");
        LOG.warn("Session cache unavailable ({})", error.getClass().getSimpleName());
    }

    private void count(String result) {
        meters.counter("studypilot_auth_cache", "result", result).increment();
    }
}
