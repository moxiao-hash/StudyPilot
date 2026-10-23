"""API 层快速测试用的假 worker（同 ControlWorker 接口；不启动真实进程）。

真实通道行为由 tests/integration/test_control_channel.py 用真实 dsh 验证。
"""
from __future__ import annotations


class FakeControlWorker:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.ready_info: dict = {"type": "ready", "plugin": "fake-plugin"}
        self.pid: int | None = 424242
        self.calls: list[tuple[str, dict]] = []
        self._alive = True

    def start(self) -> dict:
        return self.ready_info

    def call(self, op: str, params: dict, timeout_seconds: float | None = None) -> dict:
        self.calls.append((op, params))
        if op == "create":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id, "configVersion": params["configVersion"]}}
        if op == "resume":
            return {"status": "ACCEPTED", "session": {"sessionId": self.session_id, "configVersion": params["configVersion"]}}
        if op == "prompt":
            return {"status": "ACCEPTED", "turn": {"turnId": "turn-fake0001"}}
        return {"status": "ACCEPTED"}

    def is_alive(self) -> bool:
        return self._alive

    def shutdown(self) -> None:
        self._alive = False

    def kill(self) -> None:
        self._alive = False
