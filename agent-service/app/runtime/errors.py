"""薄管理面共享错误类型。"""
from __future__ import annotations


class RuntimeErrorBase(Exception):
    code = "INTERNAL_ERROR"

    def __str__(self) -> str:
        return f"{self.code}: {super().__str__()}"


class Conflict(RuntimeErrorBase):
    code = "CONFLICT"


class CancelBlocked(RuntimeErrorBase):
    code = "CANCELLED"


class SequenceExpired(RuntimeErrorBase):
    code = "SEQUENCE_EXPIRED"


class QueueFull(RuntimeErrorBase):
    code = "CONFLICT"


class UpstreamFailed(RuntimeErrorBase):
    code = "UPSTREAM_FAILED"


class NotFound(RuntimeErrorBase):
    code = "NOT_FOUND"
