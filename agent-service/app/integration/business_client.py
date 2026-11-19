"""Fixed Java business client (M2-Z2).

Strictly communicates with the Java backend at http://127.0.0.1:8081 over loopback.
Exposes only identity, tools, and the four frozen read tools invoke endpoints.
Rejects port 8080, non-whitelisted tools, redirects, proxies, and forbidden extra keys.
"""
from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
import urllib.request

ALLOWED_BUSINESS_TOOLS = (
    "roadmap.current.get",
    "roadmap.node.get",
    "learning.tasks.list",
    "assessment.mastery.list",
    "schedule.today.get",
    "schedule.unfinished.get",
    "settings.learning.get",
    "learning.context.get",
    "assessment.wrong_questions.summary",
)
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2MB
DEFAULT_TIMEOUT_SECONDS = 15.0


class BusinessClientError(Exception):
    code = "BUSINESS_CLIENT_ERROR"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class BusinessAuthError(BusinessClientError):
    code = "UNAUTHORIZED"


class BusinessAccessError(BusinessClientError):
    code = "FORBIDDEN"


class BusinessNotFoundError(BusinessClientError):
    code = "NOT_FOUND"


class BusinessValidationError(BusinessClientError):
    code = "INVALID_ARGUMENT"


class BusinessServerError(BusinessClientError):
    code = "UPSTREAM_FAILED"


class BusinessNetworkError(BusinessClientError):
    code = "UNAVAILABLE"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise BusinessNetworkError("HTTP redirect is blocked")


class JavaBusinessClient:
    """Fixed-endpoint loopback client for Java Harness business bridge."""

    def __init__(self, base_url: str = "http://127.0.0.1:8081", _allow_test_port: bool = False) -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urlsplit(self.base_url)
        if not _allow_test_port:
            if self.base_url != "http://127.0.0.1:8081":
                raise ValueError(
                    f"Java business client must target http://127.0.0.1:8081, got {self.base_url}"
                )
        else:
            if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1", "localhost") or parsed.port == 8080:
                raise ValueError(
                    f"Java business client rejects port 8080 and non-loopback addresses, got {self.base_url}"
                )

        # 禁用系统代理与重定向，确保仅直连本机目标
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    def _sanitize(self, message: str, token: str) -> str:
        if not message:
            return ""
        if token and token in message:
            message = message.replace(token, "[REDACTED]")
        return message[:500]

    def _request(self, method: str, path: str, token: str, body: dict | None = None) -> dict | list:
        if not token or not isinstance(token, str):
            raise BusinessAuthError("Missing or invalid business Bearer token")

        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=DEFAULT_TIMEOUT_SECONDS) as resp:
                content = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(content) > MAX_RESPONSE_BYTES:
                    raise BusinessNetworkError(f"Response exceeded maximum size of {MAX_RESPONSE_BYTES} bytes")
                text = content.decode("utf-8")
                return json.loads(text) if text else {}
        except HTTPError as err:
            err_body = err.read(MAX_RESPONSE_BYTES + 1).decode("utf-8", errors="replace")
            clean_msg = err_body or err.reason or str(err.code)
            try:
                parsed_err = json.loads(err_body)
                if isinstance(parsed_err, dict) and "message" in parsed_err:
                    clean_msg = str(parsed_err["message"])
            except Exception:
                pass
            # 必须在 JSON 解析后再进行脱敏，防止 Unicode 转义序列在 loads 后还原出敏感 Token
            clean_msg = self._sanitize(clean_msg, token)

            if err.code == 401:
                raise BusinessAuthError(clean_msg or "Unauthorized") from err
            elif err.code == 403:
                raise BusinessAccessError(clean_msg or "Forbidden") from err
            elif err.code == 404:
                raise BusinessNotFoundError(clean_msg or "Not Found") from err
            elif err.code == 400:
                raise BusinessValidationError(clean_msg or "Bad Request") from err
            elif 500 <= err.code < 600:
                raise BusinessServerError(clean_msg or f"Java server error {err.code}") from err
            else:
                raise BusinessClientError(f"HTTP error {err.code}: {clean_msg}") from err
        except URLError as err:
            clean_msg = self._sanitize(str(err.reason or err), token)
            raise BusinessNetworkError(f"Cannot connect to Java backend at {self.base_url}: {clean_msg}") from err
        except BusinessClientError:
            raise
        except Exception as err:
            clean_msg = self._sanitize(str(err), token)
            raise BusinessClientError(f"Unexpected error: {clean_msg}") from err

    def identity(self, token: str) -> dict:
        """GET /api/harness/business/identity -> {ownerId, allowedTools}"""
        res = self._request("GET", "/api/harness/business/identity", token)
        if not isinstance(res, dict) or "ownerId" not in res:
            raise BusinessServerError("Invalid identity response from Java backend")
        return res

    def tools(self, token: str) -> list[dict]:
        """GET /api/harness/business/tools -> list of AgentToolDescriptor"""
        res = self._request("GET", "/api/harness/business/tools", token)
        if not isinstance(res, list):
            raise BusinessServerError("Invalid tools response from Java backend")

        seen = set()
        for desc in res:
            if not isinstance(desc, dict):
                raise BusinessServerError("Descriptor must be a dictionary")
            name = desc.get("name")
            effect = desc.get("effect")
            if name not in ALLOWED_BUSINESS_TOOLS:
                raise BusinessAccessError(f"Catalog contains forbidden non-whitelisted tool: {name}")
            if effect != "READ":
                raise BusinessAccessError(f"Catalog contains non-READ tool: {name} (effect={effect})")
            if name in seen:
                raise BusinessServerError(f"Duplicate tool descriptor in catalog: {name}")
            seen.add(name)

        if seen != set(ALLOWED_BUSINESS_TOOLS):
            missing = set(ALLOWED_BUSINESS_TOOLS) - seen
            raise BusinessServerError(f"Catalog is missing required read tools: {missing}")
        return res

    def invoke(self, token: str, tool_name: str, arguments: dict | None = None) -> dict:
        """POST /api/harness/business/tools/{tool_name}/invoke

        Payload strictly contains only {"arguments": arguments}.
        Rejects non-whitelisted tools locally without dispatching network calls.
        Validates real Java AgentToolInvocationResponse envelope.
        """
        if tool_name not in ALLOWED_BUSINESS_TOOLS:
            raise BusinessAccessError(
                f"Tool '{tool_name}' is not in the allowed business read tools whitelist: {ALLOWED_BUSINESS_TOOLS}"
            )
        args_payload = arguments if arguments is not None else {}
        if not isinstance(args_payload, dict):
            raise BusinessValidationError("Tool arguments must be a dictionary")

        body = {"arguments": args_payload}
        res = self._request("POST", f"/api/harness/business/tools/{tool_name}/invoke", token, body=body)
        if not isinstance(res, dict):
            raise BusinessServerError("Invalid tool invocation envelope: response must be a JSON object")

        # 拒绝虚构的 status/result 伪成功信封
        if "status" in res or "result" in res:
            raise BusinessServerError("Invalid tool invocation envelope: fabricated status/result not allowed")

        # 真实 Java 合同 (AgentToolInvocationResponse):
        # toolName (string), toolVersion (int), data (any), truncated (bool), action (string or None)
        if res.get("toolName") != tool_name:
            raise BusinessServerError(
                f"Tool name mismatch in Java response: expected {tool_name}, got {res.get('toolName')}"
            )

        if not isinstance(res.get("toolVersion"), int):
            raise BusinessServerError("Invalid tool invocation envelope: missing or non-integer toolVersion")

        if "data" not in res:
            raise BusinessServerError("Invalid tool invocation envelope: missing 'data' field")

        if not isinstance(res.get("truncated"), bool):
            raise BusinessServerError("Invalid tool invocation envelope: missing or non-boolean 'truncated' field")

        action = res.get("action")
        if action is not None and not isinstance(action, str):
            raise BusinessServerError("Invalid tool invocation envelope: 'action' must be string or None")

        return res
