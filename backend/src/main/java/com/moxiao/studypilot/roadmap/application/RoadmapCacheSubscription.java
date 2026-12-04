package com.moxiao.studypilot.roadmap.application;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.connection.Message;
import org.springframework.data.redis.connection.MessageListener;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.connection.SubscriptionListener;
import org.springframework.data.redis.listener.ChannelTopic;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;

import java.nio.charset.StandardCharsets;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "studypilot.redis.enabled", havingValue = "true")
class RoadmapCacheSubscription {
    private static final Logger LOG = LoggerFactory.getLogger(RoadmapCacheSubscription.class);

    @Bean
    RedisMessageListenerContainer roadmapCacheListener(RedisConnectionFactory factory, RoadmapCatalogCache cache) {
        var listener = new RedisMessageListenerContainer() {
            @Override
            public void start() {
                try {
                    super.start();
                } catch (RuntimeException error) {
                    // The container keeps retrying the subscription in the background.
                    LOG.warn("Roadmap cache subscription unavailable at startup ({})", error.getClass().getSimpleName());
                }
            }
        };
        listener.setMaxSubscriptionRegistrationWaitingTime(1000);
        listener.setConnectionFactory(factory);
        listener.addMessageListener(new InvalidationListener(cache), new ChannelTopic(RoadmapCatalogCache.CHANNEL));
        return listener;
    }

    private record InvalidationListener(RoadmapCatalogCache cache) implements MessageListener, SubscriptionListener {
        @Override
        public void onMessage(Message message, byte[] pattern) {
            new String(message.getBody(), StandardCharsets.UTF_8).lines().forEach(cache::invalidateLocal);
        }

        @Override
        public void onChannelSubscribed(byte[] channel, long count) {
            cache.invalidateAllLocal();
        }
    }
}
