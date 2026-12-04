package com.moxiao.studypilot.auth.config;

import com.moxiao.studypilot.auth.security.BearerTokenAuthenticationFilter;
import com.moxiao.studypilot.auth.security.InternalServiceTokenFilter;
import com.moxiao.studypilot.agent.application.AgentRateLimitFilter;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.CorsConfigurationSource;
import org.springframework.web.cors.UrlBasedCorsConfigurationSource;

import jakarta.servlet.DispatcherType;

import java.util.List;

@Configuration
public class SecurityConfig {

    @Bean
    SecurityFilterChain securityFilterChain(
            HttpSecurity http,
            BearerTokenAuthenticationFilter bearerTokenAuthenticationFilter,
            InternalServiceTokenFilter internalServiceTokenFilter,
            AgentRateLimitFilter agentRateLimitFilter,
            @Value("${studypilot.observability.prometheus-public:false}") boolean prometheusPublic
    ) throws Exception {
        return http
                .csrf(csrf -> csrf.disable())
                .cors(cors -> {
                })
                .sessionManagement(session ->
                        session.sessionCreationPolicy(SessionCreationPolicy.STATELESS)
                )
                .exceptionHandling(exceptions -> exceptions
                        .authenticationEntryPoint((request, response, exception) ->
                                response.sendError(HttpStatus.UNAUTHORIZED.value())
                        )
                )
                .authorizeHttpRequests(authorize -> {
                    if (prometheusPublic) {
                        authorize.requestMatchers("/actuator/prometheus").permitAll();
                    } else {
                        authorize.requestMatchers("/actuator/prometheus").denyAll();
                    }
                    authorize
                        // 允许容器把未匹配路由转发给 /error，保留原始 404。
                        // 否则 ERROR 分发会再次被认证链拦截，前端会把“接口不存在”误判为登录过期。
                        .dispatcherTypeMatchers(DispatcherType.ERROR).permitAll()
                        // Task 29：SSE 在 ASYNC 分发阶段重新进入过滤链。此时初始 REQUEST
                        // 已经通过 Bearer 鉴权，无状态会话不会携带 SecurityContext，
                        // 若不放开会让事件流在第一次分发后被 403 中断。
                        .dispatcherTypeMatchers(DispatcherType.ASYNC).permitAll()
                        .requestMatchers("/api/auth/register", "/api/auth/login").permitAll()
                        .requestMatchers("/actuator/health").permitAll()
                        .requestMatchers("/internal/**").permitAll()
                        .requestMatchers("/api/admin/**").hasRole("ADMIN")
                        .anyRequest().authenticated();
                })
                .addFilterBefore(
                        internalServiceTokenFilter,
                        UsernamePasswordAuthenticationFilter.class
                )
                .addFilterAfter(
                        bearerTokenAuthenticationFilter,
                        InternalServiceTokenFilter.class
                )
                .addFilterAfter(
                        agentRateLimitFilter,
                        BearerTokenAuthenticationFilter.class
                )
                .build();
    }

    /**
     * 该过滤器只应在 Spring Security 链中执行（Bearer 认证之后），禁止 Servlet
     * 容器把 Component 过滤器再注册一次。
     */
    @Bean
    FilterRegistrationBean<AgentRateLimitFilter> disableAgentRateLimitAutoRegistration(
            AgentRateLimitFilter filter
    ) {
        FilterRegistrationBean<AgentRateLimitFilter> registration =
                new FilterRegistrationBean<>(filter);
        registration.setEnabled(false);
        return registration;
    }

    @Bean
    PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    CorsConfigurationSource corsConfigurationSource(
            @Value("${studypilot.cors.allowed-origins}") List<String> allowedOrigins
    ) {
        CorsConfiguration configuration = new CorsConfiguration();
        configuration.setAllowedOrigins(allowedOrigins);
        configuration.setAllowedMethods(List.of("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"));
        // Task 29：浏览器用 fetch 消费 SSE 时必须显式携带 Last-Event-ID 续传，
        // 预检（OPTIONS）会校验该请求头，缺失会被浏览器直接拦掉。
        configuration.setAllowedHeaders(List.of(
                "Authorization",
                "Content-Type",
                "Last-Event-ID"
        ));
        configuration.setExposedHeaders(List.of("Location", "Retry-After", "X-Request-ID"));
        configuration.setMaxAge(3600L);
        UrlBasedCorsConfigurationSource source = new UrlBasedCorsConfigurationSource();
        source.registerCorsConfiguration("/api/**", configuration);
        return source;
    }
}
