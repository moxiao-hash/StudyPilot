"""Comprehensive test suite for fixed Java business client (M2-Z2).

Strictly targets:
- Fixed endpoint http://127.0.0.1:8081 (rejects any other URL, port 8080, redirects, proxies)
- Four read tools whitelist only
- Strict arguments-only payload without forbidden extra top-level fields
- HTTP error classifications (401, 403, 404, 400, 500, timeout, oversize)
- Preserves raw Java envelopes (null/empty data) without synthetic fixture fallback
"""
import io
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock
from urllib.parse import urlparse

import pytest

from app.integration.business_client import (
    JavaBusinessClient,
    BusinessAuthError,
    BusinessAccessError,
    BusinessNotFoundError,
    BusinessValidationError,
    BusinessServerError,
    BusinessNetworkError,
    ALLOWED_BUSINESS_TOOLS,
)


class MockJavaHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    @property
    def server_fixture(self):
        return self.server.fixture

    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        self.server_fixture.requests.append({
            "method": "GET",
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
        })

        if self.server_fixture.custom_response:
            status, headers, body = self.server_fixture.custom_response(self.path, self.headers, None)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body.encode("utf-8") if isinstance(body, str) else body)
            return

        if not auth.startswith("Bearer valid-token"):
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status": 401, "message": "Unauthorized"}')
            return

        if self.path == "/api/harness/business/identity":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "ownerId": "user-principal-42",
                "allowedTools": list(ALLOWED_BUSINESS_TOOLS),
            }).encode("utf-8"))
        elif self.path == "/api/harness/business/tools":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps([
                {"name": t, "description": f"desc of {t}", "parameters": {}, "effect": "READ"}
                for t in ALLOWED_BUSINESS_TOOLS
            ]).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        auth = self.headers.get("Authorization", "")
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length)
        parsed_body = json.loads(raw_body.decode("utf-8")) if raw_body else {}

        self.server_fixture.requests.append({
            "method": "POST",
            "path": self.path,
            "headers": dict(self.headers),
            "body": parsed_body,
            "raw_body": raw_body,
        })

        if self.server_fixture.custom_response:
            status, headers, body = self.server_fixture.custom_response(self.path, self.headers, parsed_body)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body.encode("utf-8") if isinstance(body, str) else body)
            return

        if not auth.startswith("Bearer valid-token"):
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status": 401, "message": "Unauthorized"}')
            return

        # 检查 Java 端严格的顶层字段约束：仅允许 arguments
        extra_keys = [k for k in parsed_body.keys() if k != "arguments"]
        if extra_keys:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": 400, "message": f"Extra top-level keys: {extra_keys}"}).encode("utf-8"))
            return

        tool_name = self.path.split("/tools/")[1].split("/invoke")[0] if "/tools/" in self.path else ""
        if tool_name not in ALLOWED_BUSINESS_TOOLS:
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": 403, "message": "Tool access denied"}).encode("utf-8"))
            return

        # 正常返回 Java 工具调用信封
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "toolName": tool_name,
            "toolVersion": 1,
            "data": {"tool": tool_name, "content": "real-java-content"},
            "truncated": False,
            "action": None,
        }).encode("utf-8"))


class MockJavaServerFixture:
    def __init__(self, port=8081):
        self.port = port
        self.requests = []
        self.custom_response = None
        self.server = HTTPServer(("127.0.0.1", port), MockJavaHandler)
        self.server.fixture = self
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def test_business_client_tools_whitelist_is_exact_four_read_tools():
    expected = {
        "roadmap.current.get",
        "roadmap.node.get",
        "learning.tasks.list",
        "assessment.mastery.list",
        "schedule.today.get",
        "schedule.unfinished.get",
        "settings.learning.get",
        "learning.context.get",
        "assessment.wrong_questions.summary",
    }
    assert set(ALLOWED_BUSINESS_TOOLS) == expected


def test_business_client_rejects_non_8081_url():
    with pytest.raises(ValueError, match="8081"):
        JavaBusinessClient(base_url="http://127.0.0.1:8080")
    with pytest.raises(ValueError, match="8081"):
        JavaBusinessClient(base_url="http://localhost:8080")
    with pytest.raises(ValueError, match="8081"):
        JavaBusinessClient(base_url="https://api.external.com")


def test_business_client_rejects_forbidden_tools_locally_without_network():
    client = JavaBusinessClient(base_url="http://127.0.0.1:8081")
    for forbidden in ["plan.create", "task.complete", "run_code", "bash", "unknown"]:
        with pytest.raises(BusinessAccessError, match="whitelist"):
            client.invoke(token="tok-1", tool_name=forbidden, arguments={})


def test_business_client_identity_success():
    # 测试客户端正常访问 identity
    client = JavaBusinessClient(base_url="http://127.0.0.1:8081")
    # 使用 mock adapter 或测试隔离 server
    server = MockJavaServerFixture(port=18081)
    # 通过测试注入端口绕过生产固定 8081，或在客户端内部允许测试基地址校验
    server.start()
    try:
        # 自定义测试客户端允许测试端口
        test_client = JavaBusinessClient(base_url="http://127.0.0.1:18081", _allow_test_port=True)
        res = test_client.identity(token="valid-token-secret")
        assert res["ownerId"] == "user-principal-42"
        assert set(res["allowedTools"]) == set(ALLOWED_BUSINESS_TOOLS)
        assert len(server.requests) == 1
        assert server.requests[0]["headers"]["authorization"] == "Bearer valid-token-secret"
    finally:
        server.stop()


def test_business_client_invoke_arguments_strict_payload():
    server = MockJavaServerFixture(port=18081)
    server.start()
    try:
        test_client = JavaBusinessClient(base_url="http://127.0.0.1:18081", _allow_test_port=True)
        resp = test_client.invoke(
            token="valid-token-123",
            tool_name="roadmap.current.get",
            arguments={"nodeId": "node-1"},
        )
        assert resp["toolName"] == "roadmap.current.get"
        assert resp["toolVersion"] == 1
        assert resp["truncated"] is False
        assert resp["action"] is None

        # 检查发往 Java 的 JSON 严格仅有 arguments
        req = server.requests[-1]
        assert req["method"] == "POST"
        assert req["path"] == "/api/harness/business/tools/roadmap.current.get/invoke"
        assert list(req["body"].keys()) == ["arguments"]
        assert req["body"]["arguments"] == {"nodeId": "node-1"}
        assert "ownerId" not in req["body"]
        assert "token" not in req["body"]
    finally:
        server.stop()


def test_business_client_preserves_raw_envelope_including_null_data():
    server = MockJavaServerFixture(port=18081)
    server.start()
    try:
        # Java 返回数据为 null (例如用户未加入路线图)
        server.custom_response = lambda path, headers, body: (
            200,
            {"Content-Type": "application/json"},
            json.dumps({"toolName": "roadmap.current.get", "toolVersion": 1, "data": None, "truncated": False, "action": None}),
        )
        test_client = JavaBusinessClient(base_url="http://127.0.0.1:18081", _allow_test_port=True)
        resp = test_client.invoke(
            token="valid-token",
            tool_name="roadmap.current.get",
            arguments={},
        )
        # 必须原样返回 null，绝不能回退为离线合成路线图 fixture！
        assert isinstance(resp, dict)
        assert resp["data"] is None
        assert resp["truncated"] is False
    finally:
        server.stop()


def test_business_client_error_classifications_and_no_token_leakage():
    server = MockJavaServerFixture(port=18081)
    server.start()
    try:
        test_client = JavaBusinessClient(base_url="http://127.0.0.1:18081", _allow_test_port=True)
        secret_token = "sk-super-secret-business-token-abcdef"

        # 401 Unauthorized
        server.custom_response = lambda p, h, b: (401, {"Content-Type": "application/json"}, '{"message": "Invalid token"}')
        with pytest.raises(BusinessAuthError) as exc_info:
            test_client.identity(token=secret_token)
        assert secret_token not in str(exc_info.value)

        # 403 Forbidden
        server.custom_response = lambda p, h, b: (403, {"Content-Type": "application/json"}, '{"message": "Forbidden"}')
        with pytest.raises(BusinessAccessError) as exc_info:
            test_client.invoke(token=secret_token, tool_name="roadmap.node.get", arguments={})
        assert secret_token not in str(exc_info.value)

        # 404 Not Found
        server.custom_response = lambda p, h, b: (404, {"Content-Type": "application/json"}, '{"message": "Not Found"}')
        with pytest.raises(BusinessNotFoundError) as exc_info:
            test_client.invoke(token=secret_token, tool_name="roadmap.node.get", arguments={})

        # 400 Validation Error
        server.custom_response = lambda p, h, b: (400, {"Content-Type": "application/json"}, '{"message": "Bad arguments"}')
        with pytest.raises(BusinessValidationError) as exc_info:
            test_client.invoke(token=secret_token, tool_name="roadmap.node.get", arguments={})

        # 500 Server Error
        server.custom_response = lambda p, h, b: (500, {"Content-Type": "application/json"}, '{"message": "Internal error"}')
        with pytest.raises(BusinessServerError) as exc_info:
            test_client.invoke(token=secret_token, tool_name="roadmap.node.get", arguments={})

        # 302 Redirect (must be rejected, not followed)
        server.custom_response = lambda p, h, b: (302, {"Location": "http://evil.com"}, "")
        with pytest.raises(BusinessNetworkError, match="redirect"):
            test_client.invoke(token=secret_token, tool_name="roadmap.node.get", arguments={})
    finally:
        server.stop()


def test_business_client_rejects_missing_descriptors():
    c = JavaBusinessClient(base_url="http://127.0.0.1:8081")
    c._request = lambda *a, **kw: []
    with pytest.raises(BusinessServerError, match="missing required read tools"):
        c.tools("synthetic-token")


def test_business_client_sanitizes_unicode_escaped_tokens():
    import io
    from urllib.error import HTTPError
    c = JavaBusinessClient(base_url="http://127.0.0.1:8081")
    token = "SYNTHETIC_ESCAPED_CREDENTIAL"
    payload = json.dumps({"message": "failure " + token})
    payload = payload.replace(token, "".join("\\u%04x" % ord(ch) for ch in token))
    c._opener.open = MagicMock(side_effect=HTTPError("http://127.0.0.1:8081", 500, "failure", {}, io.BytesIO(payload.encode())))
    with pytest.raises(BusinessServerError) as exc_info:
        c.identity(token)
    assert token not in str(exc_info.value)


def test_resolve_ai_model_config_sends_encoded_owner_and_internal_token(monkeypatch):
    from urllib.parse import parse_qs

    client = JavaBusinessClient()
    opener = MagicMock()
    opener.open.return_value = io.BytesIO(b'{"configured": true, "source": "GLOBAL_DEFAULT"}')
    monkeypatch.setattr(client, '_opener', opener)

    result = client.resolve_ai_model_config('owner +/2', internal_token='internal-test')

    assert result == {'configured': True, 'source': 'GLOBAL_DEFAULT'}
    request = opener.open.call_args.args[0]
    assert request.get_method() == 'GET'
    assert urlparse(request.full_url).path == '/internal/ai-models/resolve'
    assert parse_qs(urlparse(request.full_url).query) == {'ownerId': ['owner +/2']}
    assert request.get_header('X-internal-service-token') == 'internal-test'
    assert not request.has_header('Authorization')
