"""
M2-J5 纯内存有界输出缓存组件 (BoundedCapture) — v1.

Owner: MiniMax Code.  Single Owner of this file: MiniMax Code.
This is a brand-new, non-overlapping, pure in-memory component.  It does NOT
recover any previous K5/Z10/R1 work and does NOT wire into any runner.

It is a memory-cap gate for a future test-process manager's output capture,
NOT a process-reclamation or pipe-drain contract.  Passing these tests only
proves the cache is bounded; it does not prove real PIPE drainage won't block
or that a process is reclaimed.

Contract: m2-bounded-capture-contract-20261111.md
  - BoundedCapture(max_bytes: int = 65536)
  - feed(chunk: bytes) -> None
  - snapshot() -> dict with fixed keys:
        data: bytes, total_bytes: int, retained_bytes: int, dropped_bytes: int
  - Capacity measured by raw bytes, not Unicode chars.
  - feed always keeps the most recent max_bytes bytes (tail).
  - total accumulates; dropped = total - retained.
  - chunk may be empty; multiple consecutive feeds may exceed cap.
  - capacity 0 is legal (everything dropped, still counted).
  - negative / non-int / bool capacity is rejected explicitly.
  - chunk must be bytes only (str/other -> TypeError).
  - UTF8 may be cut at a boundary; component returns raw bytes only,
    does NOT decode / replace / redact.
  - NEVER buffer full output or assemble a giant chunk then trim to cap:
    only access/retain the tail bytes needed, never replicate the whole chunk
    into an internal container.
  - total input volume and resident cache capacity are independent.
  - snapshot returns a stable copy of bytes; later feed does not change it.
  - instances fully isolated; no shared global container.
  - No thread / time / read-stream / file / log / process / network side effects.
  - No lifecycle or wholeTreeReclaimed field.
"""

from __future__ import annotations

__slots__ = ("_max_bytes", "_buf", "_total")


class BoundedCapture:
    def __init__(self, max_bytes: int = 65536):
        # bool is a subclass of int; reject it explicitly per contract.
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
            raise TypeError("max_bytes must be an int")
        if max_bytes < 0:
            raise ValueError("max_bytes must be >= 0")
        # _buf holds only the resident tail bytes (<= max_bytes).
        self._max_bytes = max_bytes
        self._buf = b""
        self._total = 0

    def feed(self, chunk: bytes) -> None:
        # Strict bytes-only (R1): reject bytearray / memoryview / any non-bytes
        # BEFORE touching total/data, so rejected calls leave state unchanged.
        # Only the exact `bytes` type is accepted; `bytearray` and `memoryview`
        # are NOT, even though they are buffer-like.
        if type(chunk) is not bytes:
            raise TypeError("chunk must be bytes")
        n = len(chunk)
        if n == 0:
            return
        self._total += n
        if self._max_bytes == 0:
            # capacity 0: drop everything, keep only counts.
            return
        # Tail-only update: keep at most the last max_bytes bytes.
        if n >= self._max_bytes:
            # Chunk alone meets/exceeds cap: retain ONLY its tail slice.
            # The internal container never holds more than max_bytes bytes;
            # the full oversized chunk is never replicated into it.
            self._buf = chunk[-self._max_bytes:]
        elif len(self._buf) + n <= self._max_bytes:
            self._buf = self._buf + chunk
        else:
            # Concatenate then take the exact tail. The internal container
            # only ever stores at most max_bytes bytes.
            self._buf = (self._buf + chunk)[-self._max_bytes:]

    def snapshot(self) -> dict:
        retained = len(self._buf)
        return {
            "data": bytes(self._buf),
            "total_bytes": self._total,
            "retained_bytes": retained,
            "dropped_bytes": self._total - retained,
        }
