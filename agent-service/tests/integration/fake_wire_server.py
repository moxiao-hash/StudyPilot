"""Offline fake wire server simulating DeepSeek official chat-completions endpoint.

Runs strictly on 127.0.0.1 on an ephemeral port.
Validates:
- Target endpoint: POST /chat/completions
- Authorization: Bearer <STUDYPILOT_DEEPSEEK_KEY>
- Emits realistic official DeepSeek SSE streams (text deltas, tool_calls, usage, [DONE]).
- Supports programmable error injection: 401 UNAUTHORIZED, 429 RATE_LIMIT, timeout.
- NO external network calls are made. Zero API spend.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable


class FakeWireHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress routine noisy HTTP server logs during tests
        pass

    @property
    def fake_wire(self) -> FakeWireServer:
        return getattr(self.server, "fake_wire")

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8")
        auth_header = self.headers.get("Authorization", "")
        parsed = json.loads(body) if body else {}

        self.fake_wire.requests.append({
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": parsed,
            "at": time.time(),
        })

        if self.fake_wire.handler_fn:
            response = self.fake_wire.handler_fn(self.path, auth_header, parsed)
            if response is not None:
                status, headers, stream_data = response
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                if stream_data:
                    for chunk in stream_data:
                        if isinstance(chunk, str):
                            chunk = chunk.encode("utf-8")
                        self.wfile.write(chunk)
                        self.wfile.flush()
                return

        # Default handler: if auth header is missing or empty, return 401
        if not auth_header.startswith("Bearer sk-"):
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {"message": "Authentication failed", "type": "authentication_error", "code": "invalid_api_key"}
            }).encode("utf-8"))
            return

        # Check if last message is prompt or tool result
        messages = parsed.get("messages", [])
        last_msg = messages[-1] if messages else {}

        # Mode A: If last message contains "取消演示", stream prefix and pause
        prompt_text = str(messages[-1].get("content") or "") if messages else ""
        if "取消演示" in prompt_text:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self._send_sse({
                "id": "cmpl-cancel-01",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": "deepseek-flash",
                "choices": [{"index": 0, "delta": {"content": "正在整理长答案"}, "finish_reason": None}],
            })
            time.sleep(5.0)  # wait for client cancel
            return

        # Mode B: Tool loop simulation
        # If tool results are present in messages, emit final answer
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        if not has_tool_result and ("进度" in prompt_text or "roadmap" in prompt_text):
            # Emit tool call for roadmap.current.get
            self._send_sse({
                "id": "cmpl-tool-01",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": "deepseek-flash",
                "choices": [{
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "tool_calls": [{
                            "index": 0,
                            "id": "call_wire_001",
                            "type": "function",
                            "function": {"name": "roadmap.current.get", "arguments": "{}"},
                        }],
                    },
                    "finish_reason": None,
                }],
            })
            self._send_sse({
                "id": "cmpl-tool-01",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": "deepseek-flash",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 25, "total_tokens": 105},
            })
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        else:
            # Final textual response
            ans = "系统记录：当前学习路线《Java 后端学习路线（离线合成）》必修完成 3/8。"
            if "30 分钟" in prompt_text or "三十分钟" in prompt_text:
                ans = "你本轮给出的限制是 30 分钟（用户输入，不是系统记录）。"
            self._send_sse({
                "id": "cmpl-text-01",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": "deepseek-flash",
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": ans}, "finish_reason": None}],
            })
            self._send_sse({
                "id": "cmpl-text-01",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": "deepseek-flash",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 240,
                    "completion_tokens": 48,
                    "total_tokens": 288,
                    "prompt_cache_hit_tokens": 50,
                    "prompt_cache_miss_tokens": 190,
                },
            })
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    def _send_sse(self, payload: dict) -> None:
        raw = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        self.wfile.write(raw)
        self.wfile.flush()


class FakeWireServer:
    """Threaded local HTTP server simulating official DeepSeek API."""

    def __init__(self, port: int = 0, handler_fn: Callable | None = None) -> None:
        self.port = port
        self.handler_fn = handler_fn
        self.requests: list[dict] = []
        self._server = HTTPServer(("127.0.0.1", port), FakeWireHandler)
        self._server.fake_wire = self
        self.port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> FakeWireServer:
        self._thread.start()
        return self

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
