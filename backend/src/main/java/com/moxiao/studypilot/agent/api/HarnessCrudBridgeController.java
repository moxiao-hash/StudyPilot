package com.moxiao.studypilot.agent.api;

import com.moxiao.studypilot.agent.application.HarnessCrudBridgeService;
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
import tools.jackson.databind.node.ObjectNode;

import java.util.Set;

/**
 * M5 全站 CRUD 双轨权限业务桥控制器。
 *
 * <ul>
 *   <li>{@code POST /api/harness/business/crud/tools/{toolName}/invoke}：用于全部「查」与「增」免审批直通执行；</li>
 *   <li>{@code POST /api/harness/business/crud/actions/preview}：用于全部「改」与「删」生成人话确认卡片；</li>
 *   <li>{@code POST /api/harness/business/crud/actions/{actionId}/confirm}：用户点击「确认修改/确认删除」后执行；</li>
 *   <li>{@code POST /api/harness/business/crud/actions/{actionId}/reject}：用户点击「取消」后拒绝；</li>
 *   <li>{@code GET  /api/harness/business/crud/actions/{actionId}}：查询动作最新状态。</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/harness/business/crud")
public class HarnessCrudBridgeController {

    private static final Set<String> FORBIDDEN_TOP_LEVEL_KEYS = Set.of(
            "ownerId", "requester", "identity", "url", "effect", "token"
    );

    private final HarnessCrudBridgeService service;
    private final ObjectMapper objectMapper;

    public HarnessCrudBridgeController(
            HarnessCrudBridgeService service,
            ObjectMapper objectMapper
    ) {
        this.service = service;
        this.objectMapper = objectMapper;
    }

    @PostMapping("/tools/{toolName}/invoke")
    public AgentToolInvocationResponse invokeDirect(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String toolName,
            @RequestBody String body
    ) {
        JsonNode root = parseJsonObject(body);
        for (String key : root.propertyNames()) {
            if (!"arguments".equals(key) || FORBIDDEN_TOP_LEVEL_KEYS.contains(key)) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求仅允许 arguments 字段");
            }
        }
        if (!service.isDirectTool(toolName)) {
            if (service.isGovernedTool(toolName)) {
                throw new ResponseStatusException(HttpStatus.FORBIDDEN, "修改或删除操作必须经由审批预览通道执行: " + toolName);
            }
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未注册的直通工具: " + toolName);
        }
        JsonNode arguments = root.has("arguments") ? root.get("arguments") : objectMapper.createObjectNode();
        try {
            return service.invokeDirect(user.id(), toolName, arguments);
        } catch (IllegalArgumentException err) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, err.getMessage(), err);
        }
    }

    @PostMapping("/actions/preview")
    public ObjectNode preview(
            @AuthenticationPrincipal AuthenticatedUser user,
            @RequestBody JsonNode request
    ) {
        if (request == null || !request.isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体必须是 JSON 对象");
        }
        for (String key : request.propertyNames()) {
            if (FORBIDDEN_TOP_LEVEL_KEYS.contains(key)
                    || !Set.of("toolName", "idempotencyKey", "arguments").contains(key)) {
                throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "包含非法顶层字段: " + key);
            }
        }
        String toolName = request.hasNonNull("toolName")
                ? request.get("toolName").asText().trim()
                : "learning.task.update";
        JsonNode key = request.path("idempotencyKey");
        JsonNode arguments = request.path("arguments");
        if (!key.isTextual() || !key.asText().matches("[a-zA-Z0-9:._-]{1,160}") || !arguments.isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "预览请求需要合法的幂等键和参数对象");
        }
        try {
            return service.previewGovernedAction(user.id(), toolName, key.asText(), arguments);
        } catch (IllegalArgumentException err) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, err.getMessage(), err);
        }
    }

    @PostMapping("/actions/{actionId}/confirm")
    public ObjectNode confirm(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        return service.confirmGovernedAction(user.id(), actionId);
    }

    @PostMapping("/actions/{actionId}/reject")
    public ObjectNode reject(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        return service.rejectGovernedAction(user.id(), actionId);
    }

    @GetMapping("/actions/{actionId}")
    public ObjectNode get(
            @AuthenticationPrincipal AuthenticatedUser user,
            @PathVariable String actionId
    ) {
        return service.getGovernedAction(user.id(), actionId);
    }

    private JsonNode parseJsonObject(String body) {
        JsonNode root;
        try {
            root = objectMapper.readTree(body);
        } catch (Exception e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体不是合法 JSON");
        }
        if (root == null || !root.isObject()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请求体必须是 JSON 对象");
        }
        return root;
    }
}
