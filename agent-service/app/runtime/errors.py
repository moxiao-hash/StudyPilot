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


class WorkerCapacityConflict(Conflict):
    """A capacity conflict that may be retried once a worker becomes available."""

    def __init__(self, message: str, *, retry_in: float | None = None) -> None:
        super().__init__(message)
        self.retry_in = retry_in


class CapacityExhausted(RuntimeErrorBase):
    code = 'CAPACITY_EXHAUSTED'
    retry_after = 1


class CircuitOpen(RuntimeErrorBase):
    code = 'UPSTREAM_CIRCUIT_OPEN'

    def __init__(self, retry_after: int) -> None:
        super().__init__('upstream circuit is open')
        self.retry_after = retry_after
