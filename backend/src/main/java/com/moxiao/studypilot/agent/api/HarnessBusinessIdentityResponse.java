package com.moxiao.studypilot.agent.api;

import java.util.List;

/**
 * M2-J1 身份响应：仅返回真实 principal ID 与当前冻结的只读白名单。
 * 不返回 token、密钥或任何凭据。
 */
public record HarnessBusinessIdentityResponse(
        String ownerId,
        List<String> allowedTools
) {
}
