package com.moxiao.studypilot.agent.application;

import com.moxiao.studypilot.agent.tool.AgentToolDescriptor;
import com.moxiao.studypilot.agent.tool.AgentToolEffect;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationResponse;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.stereotype.Service;

import java.util.List;

/**
 * M2-J1 只读业务桥薄服务。
 * 复用真实 Registry，仅暴露冻结的四工具只读白名单；白名单外（WRITE/LOCAL/coding/
 * developer/runner）显式拒绝且不调用 Registry 执行。owner 仅从 principal 注入，
 * 幂等键固定为 null（首包只做只读）。
 */
@Service
public class HarnessBusinessService {

    public static final List<String> ALLOWED_TOOLS = List.of(
            "roadmap.current.get",
            "roadmap.node.get",
            "learning.tasks.list",
            "assessment.mastery.list");

    private static final List<String> FORBIDDEN_KEYS = List.of(
            "ownerId", "requester", "identity", "url", "effect", "token");

    private final AgentToolRegistry registry;

    public HarnessBusinessService(AgentToolRegistry registry) {
        this.registry = registry;
    }

    public String resolveOwnerId(AuthenticatedUser user) {
        return user.id();
    }

    public List<AgentToolDescriptor> allowedDescriptors() {
        return registry.catalog().stream()
                .filter(d -> ALLOWED_TOOLS.contains(d.name()))
                .toList();
    }

    /**
     * 执行白名单内只读工具。非白名单工具抛 IllegalArgumentException（映射 404）；
     * 白名单内但 effect 非 READ 的工具抛 IllegalStateException（映射 403）。
     * 若工具已在 Java 注册但属于非允许工具（如 WRITE / coding），显式抛出 IllegalStateException（映射 403），
     * 绝不调用 Registry 执行。
     */
    public AgentToolInvocationResponse invokeAllowed(
            AuthenticatedUser user, String toolName,
            tools.jackson.databind.JsonNode arguments
    ) {
        if (!ALLOWED_TOOLS.contains(toolName)) {
            // 区分未知工具与已知但非白名单（如 WRITE / coding 工具）
            boolean isKnownRegisteredTool = registry.catalog().stream()
                    .anyMatch(d -> d.name().equals(toolName));
            if (isKnownRegisteredTool) {
                throw new IllegalStateException("禁止调用非只读白名单工具: " + toolName);
            }
            throw new IllegalArgumentException("未注册工具: " + toolName);
        }
        AgentToolDescriptor descriptor = registry.catalog().stream()
                .filter(d -> d.name().equals(toolName))
                .findFirst()
                .orElseThrow(() -> new IllegalArgumentException("未注册工具: " + toolName));
        if (descriptor.effect() != AgentToolEffect.READ) {
            throw new IllegalStateException("仅允许 READ 工具，当前为: " + descriptor.effect());
        }
        return registry.invoke(toolName,
                new AgentToolInvocationRequest(user.id(), null, arguments));
    }

    public boolean isForbiddenTopLevelKey(String key) {
        return FORBIDDEN_KEYS.contains(key);
    }
}
