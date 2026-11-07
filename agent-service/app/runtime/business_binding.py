"""In-memory session business identity binding manager (M2-Z2).

Binds Java business bearer tokens to Agent sessions in memory.
Resolves true principal directly from Java backend; rejects owner mismatch.
Tokens live strictly in memory and are never serialized or persisted.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.integration.business_client import JavaBusinessClient


class BusinessBindingError(Exception):
    """Base error for business binding failures."""
    pass


class BusinessBindingOwnerMismatch(BusinessBindingError):
    """Raised when token's resolved owner does not match expected session owner."""
    pass


@dataclass(frozen=True, repr=False)
class SessionBusinessBinding:
    session_id: str
    owner_id: str
    token: str
    bound_at: float

    def __repr__(self) -> str:
        # 保护凭据不进入日志或调试输出
        return f"<SessionBusinessBinding session_id={self.session_id!r} owner_id={self.owner_id!r}>"


class BusinessBindingManager:
    """Thread-safe, strictly in-memory session business binding registry."""

    def __init__(self, client: JavaBusinessClient) -> None:
        self.client = client
        self._bindings: dict[str, SessionBusinessBinding] = {}
        self._lock = threading.Lock()

    def bind(
        self,
        session_id: str,
        token: str,
        expected_owner: str | None = None,
    ) -> SessionBusinessBinding:
        """Verify token with Java backend and bind to session_id in memory."""
        if not session_id or not token:
            raise BusinessBindingError("session_id and token are required for business binding")

        identity_res = self.client.identity(token)
        owner_id = identity_res.get("ownerId")
        if not owner_id or not isinstance(owner_id, str):
            raise BusinessBindingError("Java backend returned invalid ownerId")

        # 生产消费路径：实际核验 Java 真实 /tools 能力目录完整性与只读契约
        self.client.tools(token)

        # 校验 allowedTools 若提供必须匹配四项只读白名单
        from app.integration.business_client import ALLOWED_BUSINESS_TOOLS, BusinessServerError
        allowed_tools = identity_res.get("allowedTools")
        if allowed_tools is not None and set(allowed_tools) != set(ALLOWED_BUSINESS_TOOLS):
            raise BusinessServerError(
                f"Java identity allowedTools mismatch: expected {list(ALLOWED_BUSINESS_TOOLS)}, got {allowed_tools}"
            )

        if expected_owner is not None and owner_id != expected_owner:
            raise BusinessBindingOwnerMismatch(
                f"Resolved Java owner '{owner_id}' does not match expected session owner '{expected_owner}'"
            )

        binding = SessionBusinessBinding(
            session_id=session_id,
            owner_id=owner_id,
            token=token,
            bound_at=time.time(),
        )
        with self._lock:
            self._bindings[session_id] = binding
        return binding

    def get(self, session_id: str) -> SessionBusinessBinding | None:
        with self._lock:
            return self._bindings.get(session_id)

    def unbind(self, session_id: str) -> None:
        with self._lock:
            self._bindings.pop(session_id, None)

    def unbind_owner(self, owner_id: str) -> None:
        with self._lock:
            to_remove = [sid for sid, b in self._bindings.items() if b.owner_id == owner_id]
            for sid in to_remove:
                del self._bindings[sid]

    def clear_all(self) -> None:
        with self._lock:
            self._bindings.clear()
