package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.agent.tool.AgentToolActionResponse;
import com.moxiao.studypilot.agent.tool.AgentToolActionService;
import com.moxiao.studypilot.agent.tool.AgentToolEffect;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationRequest;
import com.moxiao.studypilot.agent.tool.AgentToolRegistry;
import com.moxiao.studypilot.agent.tool.AgentToolRiskLevel;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.JsonNode;

@RestController
@ConditionalOnProperty(name = "studypilot.harness.task-actions-enabled", havingValue = "true")
@RequestMapping("/api/harness/business/task-actions")
public class HarnessTaskActionController {
    private static final String TASK_UPDATE = "learning.task.update";

    private final AgentToolActionService actions;

    private final AgentToolRegistry registry;

    public HarnessTaskActionController(AgentToolActionService actions, AgentToolRegistry registry) {
        this.actions = actions;
        this.registry = registry;
    }

    @PostMapping("/preview")
    public AgentToolActionResponse preview(
            @AuthenticationPrincipal AuthenticatedUser user,
            @RequestBody JsonNode request
    ) {
        JsonNode key = request.path("idempotencyKey");
        JsonNode arguments = request.path("arguments");
        if (!request.isObject() || request.size() != 2 || !key.isTextual()
                || !key.asText().matches("[a-zA-Z0-9:_-]{1,160}") || !arguments.isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "预览需要幂等键和任务参数");
        }
        boolean requiresConfirmation = registry.catalog().stream().anyMatch(tool ->
                TASK_UPDATE.equals(tool.name()) && tool.effect() == AgentToolEffect.WRITE
                        && tool.riskLevel() == AgentToolRiskLevel.HIGH);
        if (!requiresConfirmation) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "任务确认工具不可用");
        }
        try {
            return registry.invoke(TASK_UPDATE,
                    new AgentToolInvocationRequest(user.id(), key.asText(), arguments)).action();
        } catch (IllegalArgumentException error) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "任务参数无效", error);
        }
    }

    @PostMapping("/{actionId}/confirm")
    public AgentToolActionResponse confirm(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        actions.getOwnedAction(user.id(), actionId, TASK_UPDATE);
        return actions.confirm(user.id(), actionId);
    }

    @PostMapping("/{actionId}/reject")
    public AgentToolActionResponse reject(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        actions.getOwnedAction(user.id(), actionId, TASK_UPDATE);
        return actions.reject(user.id(), actionId);
    }

    @GetMapping("/{actionId}")
    public AgentToolActionResponse get(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        return actions.getOwnedAction(user.id(), actionId, TASK_UPDATE);
    }
}
