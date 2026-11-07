package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.agent.application.HarnessBusinessService;
import com.moxiao.studypilot.agent.tool.AgentToolDescriptor;
import com.moxiao.studypilot.agent.tool.AgentToolInvocationResponse;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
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
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;

/**
 * M2-J1 Java 真实身份与只读业务桥。
 * 端点冻结给后续 Python 消费者；owner 只从 @AuthenticationPrincipal AuthenticatedUser.id 取，
 * 不接收任何外部 owner/identity/token 字段。仅暴露四工具只读白名单。
 * 调用请求只允许 {@code arguments} 一个顶层字段；ownerId/requester/identity/url/effect/token
 * 等额外顶层字段一律拒绝（HTTP 400）。
 */
@RestController
@RequestMapping("/api/harness/business")
public class HarnessBusinessController {

    private static final List<String> FORBIDDEN_TOP_LEVEL_KEYS = List.of(
            "ownerId", "requester", "identity", "url", "effect", "token");

    private final HarnessBusinessService service;
    private final ObjectMapper objectMapper;

    public HarnessBusinessController(
            HarnessBusinessService service,
            ObjectMapper objectMapper
    ) {
        this.service = service;
        this.objectMapper = objectMapper;
    }

    @GetMapping("/identity")
    public HarnessBusinessIdentityResponse identity(
            @AuthenticationPrincipal AuthenticatedUser user
    ) {
        return new HarnessBusinessIdentityResponse(
                service.resolveOwnerId(user),
                HarnessBusinessService.ALLOWED_TOOLS);
    }

    @GetMapping("/tools")
    public List<AgentToolDescriptor> tools(
            @AuthenticationPrincipal AuthenticatedUser user
    ) {
        return service.allowedDescriptors();
    }

    @PostMapping("/tools/{toolName}/invoke")
    public AgentToolInvocationResponse invoke(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String toolName,
            @RequestBody String body
    ) {
        JsonNode root;
        try {
            root = objectMapper.readTree(body);
        } catch (Exception e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体不是合法 JSON");
        }
        if (!root.isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体必须是 JSON 对象");
        }

        // 拒绝任意伪造/注入的顶层身份或控制字段
        List<String> extra = new ArrayList<>();
        for (String key : root.propertyNames()) {
            if (!"arguments".equals(key) || FORBIDDEN_TOP_LEVEL_KEYS.contains(key)) {
                extra.add(key);
            }
        }
        if (!extra.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                    "请求仅允许 arguments 字段，拒绝额外顶层字段: " + extra);
        }

        JsonNode arguments = root.has("arguments") ? root.get("arguments") : objectMapper.createObjectNode();

        // 1. 仅对门面自身白名单与 READ 权限做校验并映射为 403 / 404
        try {
            service.validateAccess(toolName);
        } catch (HarnessBusinessService.ToolNotFoundException notFound) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, notFound.getMessage());
        } catch (HarnessBusinessService.ToolAccessDeniedException denied) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, denied.getMessage());
        }

        // 2. 调用底座与业务服务执行：参数错误由 registry 抛出 IllegalArgumentException 映射为 400；
        // 底层业务异常保持原样（不被通用 catch 误报为 403 权限不足）
        try {
            return service.invoke(user, toolName, arguments);
        } catch (IllegalArgumentException err) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, err.getMessage());
        }
    }
}
