package com.moxiao.studypilot.agent.application;

import com.moxiao.studypilot.agent.tool.AgentToolDescriptor;
import com.moxiao.studypilot.agent.tool.AgentToolEffect;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationResponse;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.stereotype.Service;
import tools.jackson.databind.JsonNode;

import java.util.List;

/**
 * M2/M3 只读业务桥薄服务。
 * 复用真实 Registry，暴露经核查的只读工具白名单；白名单外（WRITE/LOCAL/coding/
 * developer/runner/未交付占位评审 artifacts.evaluate）显式拒绝且不调用 Registry 执行。
 * 日程查询（schedule.today.get / schedule.unfinished.get）走 RoadmapScheduleService
 * 真正只读查询（readOnlyWindow / readOnlyUnfinished），绝不触发 getOrCreate 或 refresh。
 */
@Service
public class HarnessBusinessService {

    public static final List<String> ALLOWED_TOOLS = List.of(
            "roadmap.current.get",
            "roadmap.node.get",
            "learning.tasks.list",
            "assessment.mastery.list",
            "schedule.today.get",
            "schedule.unfinished.get",
            "settings.learning.get",
            "learning.context.get",
            "assessment.wrong_questions.summary");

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
     * 校验工具访问权限（白名单与只读检查）。
     * 区分未注册工具与注册但非白名单（如写工具、coding 工具、占位评审）。
     */
    public void validateAccess(String toolName) {
        if (!ALLOWED_TOOLS.contains(toolName)) {
            boolean isKnownRegisteredTool = registry.catalog().stream()
                    .anyMatch(d -> d.name().equals(toolName));
            if (isKnownRegisteredTool) {
                throw new ToolAccessDeniedException("禁止调用非只读白名单工具: " + toolName);
            }
            throw new ToolNotFoundException("未注册工具: " + toolName);
        }
        AgentToolDescriptor descriptor = findDescriptor(toolName);
        if (descriptor.effect() != AgentToolEffect.READ) {
            throw new ToolAccessDeniedException("仅允许 READ 工具，当前为: " + descriptor.effect());
        }
    }

    /**
     * 执行工具调用。所有工具复用 Registry 校验及只读处理器；底层异常保持原样向上抛出，
     * 不在门面层通用捕获并误报为 403。
     */
    public AgentToolInvocationResponse invoke(
            AuthenticatedUser user, String toolName,
            JsonNode arguments
    ) {
        return registry.invoke(toolName,
                new AgentToolInvocationRequest(user.id(), null, arguments));
    }

    /**
     * 组合权限校验与执行入口。
     */
    public AgentToolInvocationResponse invokeAllowed(
            AuthenticatedUser user, String toolName,
            JsonNode arguments
    ) {
        validateAccess(toolName);
        return invoke(user, toolName, arguments);
    }

    public boolean isForbiddenTopLevelKey(String key) {
        return FORBIDDEN_KEYS.contains(key);
    }

    private AgentToolDescriptor findDescriptor(String toolName) {
        return registry.catalog().stream()
                .filter(d -> d.name().equals(toolName))
                .findFirst()
                .orElseThrow(() -> new ToolNotFoundException("未注册工具: " + toolName));
    }

    public static class ToolAccessDeniedException extends RuntimeException {
        public ToolAccessDeniedException(String message) {
            super(message);
        }
    }

    public static class ToolNotFoundException extends RuntimeException {
        public ToolNotFoundException(String message) {
            super(message);
        }
    }
}
