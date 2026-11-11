"""
RED-phase tests for the pure in-memory BoundedCapture component (M2-J5).

Owner: MiniMax Code.  This file only exercises in-memory behavior of
agent-service/tests/integration/m2_bounded_capture.py per the contract
m2-bounded-capture-contract-20261111.md.  No runner / network / process / file
side effects beyond writing this evidence file.
"""

import os
import sys

import pytest

# Cwd-independent import: resolve the sibling module under this file's dir,
# without relying on an external PYTHONPATH. Works from both the
# agent-service root and the integration directory.
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

# Import the component under test (must exist for GREEN; fails as RED).
from m2_bounded_capture import BoundedCapture


def _mod_attr(name, default=None):
    """Helper: read an attribute off the live module if present (unused in assertions)."""
    return default


# ---------------------------------------------------------------------------
# 1. Multi-chunk cross-boundary tail bytes precise
# ---------------------------------------------------------------------------
def test_multi_chunk_tail_precise():
    cap = BoundedCapture(max_bytes=6)
    cap.feed(b"AAAA")
    cap.feed(b"BBBB")
    snap = cap.snapshot()
    assert snap["data"] == b"AABBBB"
    assert snap["total_bytes"] == 8
    assert snap["retained_bytes"] == 6
    assert snap["dropped_bytes"] == 2


def test_three_chunk_overlap_tail():
    cap = BoundedCapture(max_bytes=4)
    cap.feed(b"XX")
    cap.feed(b"YY")
    cap.feed(b"ZZ")
    snap = cap.snapshot()
    # last 4 bytes of XXYYZZ -> YYZZ
    assert snap["data"] == b"YYZZ"
    assert snap["total_bytes"] == 6
    assert snap["retained_bytes"] == 4
    assert snap["dropped_bytes"] == 2


# ---------------------------------------------------------------------------
# 2. One far-over-capacity chunk (no newline): retained <= cap, counts consistent
# ---------------------------------------------------------------------------
def test_single_oversized_chunk_tail_only():
    cap = BoundedCapture(max_bytes=5)
    big = b"abcdefghij" * 10  # 100 bytes, no newline
    cap.feed(big)
    snap = cap.snapshot()
    assert snap["data"] == b"abcdefghij"[-5:]  # b"fghij"
    assert snap["total_bytes"] == 100
    assert snap["retained_bytes"] == 5
    assert snap["dropped_bytes"] == 95
    assert snap["retained_bytes"] <= cap._max_bytes


def test_oversized_chunk_never_keeps_full():
    # capacity 3, 100-byte chunk -> retained exactly 3, never the whole chunk
    cap = BoundedCapture(max_bytes=3)
    cap.feed(b"X" * 100)
    snap = cap.snapshot()
    assert snap["data"] == b"XXX"
    assert snap["total_bytes"] == 100
    assert snap["retained_bytes"] == 3
    assert len(cap._buf) <= 3


# ---------------------------------------------------------------------------
# 3. capacity 0 valid / empty chunk / input & capacity errors
# ---------------------------------------------------------------------------
def test_capacity_zero_drops_all_but_counts():
    cap = BoundedCapture(max_bytes=0)
    cap.feed(b"hello")
    snap = cap.snapshot()
    assert snap["data"] == b""
    assert snap["total_bytes"] == 5
    assert snap["retained_bytes"] == 0
    assert snap["dropped_bytes"] == 5


def test_empty_chunk_noop():
    cap = BoundedCapture(max_bytes=10)
    cap.feed(b"abc")
    cap.feed(b"")
    cap.feed(b"")
    snap = cap.snapshot()
    assert snap["data"] == b"abc"
    assert snap["total_bytes"] == 3
    assert snap["retained_bytes"] == 3
    assert snap["dropped_bytes"] == 0


def test_capacity_negative_rejected():
    with pytest.raises(ValueError):
        BoundedCapture(max_bytes=-1)


def test_capacity_str_rejected():
    with pytest.raises(TypeError):
        BoundedCapture(max_bytes="10")


def test_capacity_float_rejected():
    with pytest.raises(TypeError):
        BoundedCapture(max_bytes=3.5)


def test_capacity_bool_rejected():
    # bool is a subclass of int; must NOT be silently accepted
    with pytest.raises(TypeError):
        BoundedCapture(max_bytes=True)


def test_feed_str_rejected():
    cap = BoundedCapture(max_bytes=10)
    with pytest.raises(TypeError):
        cap.feed("not bytes")


def test_feed_int_rejected():
    cap = BoundedCapture(max_bytes=10)
    with pytest.raises(TypeError):
        cap.feed(123)


def test_feed_none_rejected():
    cap = BoundedCapture(max_bytes=10)
    with pytest.raises(TypeError):
        cap.feed(None)


def test_feed_bytearray_rejected_and_state_unchanged():
    # Contract: chunk must be raw bytes only; bytearray and memoryview must be
    # rejected (R1). Rejection must happen BEFORE touching total/data.
    cap = BoundedCapture(max_bytes=10)
    cap.feed(b"hello")
    before = cap.snapshot()
    with pytest.raises(TypeError):
        cap.feed(bytearray(b"cd"))
    # state must be exactly as before the rejected call
    after = cap.snapshot()
    assert after == before
    assert after["data"] == b"hello"
    assert after["total_bytes"] == 5


def test_feed_memoryview_rejected_and_state_unchanged():
    cap = BoundedCapture(max_bytes=10)
    cap.feed(b"hello")
    before = cap.snapshot()
    with pytest.raises(TypeError):
        cap.feed(memoryview(b"cd"))
    after = cap.snapshot()
    assert after == before


# ---------------------------------------------------------------------------
# 4. UTF8 multi-byte truncation still bytes and counts by byte
# ---------------------------------------------------------------------------
def test_utf8_boundary_truncation_keeps_bytes():
    cap = BoundedCapture(max_bytes=5)
    chunk = "你好".encode("utf-8")  # 6 bytes
    cap.feed(chunk)
    snap = cap.snapshot()
    # last 5 bytes (tail) of the 6-byte sequence, still raw bytes (not decoded)
    assert isinstance(snap["data"], bytes)
    assert snap["data"] == chunk[-5:]
    assert snap["total_bytes"] == 6
    assert snap["retained_bytes"] == 5
    assert snap["dropped_bytes"] == 1


def test_utf8_exact_capacity_multibyte():
    # 3 bytes (one CJK char), capacity 3 -> fully retained, no decode
    cap = BoundedCapture(max_bytes=3)
    cap.feed("你".encode("utf-8"))
    snap = cap.snapshot()
    assert snap["data"] == "你".encode("utf-8")
    assert snap["retained_bytes"] == 3


# ---------------------------------------------------------------------------
# 5. instance / snapshot isolation
# ---------------------------------------------------------------------------
def test_instance_isolation():
    a = BoundedCapture(max_bytes=4)
    b = BoundedCapture(max_bytes=4)
    a.feed(b"AAAA")
    b.feed(b"BBBB")
    assert a.snapshot()["data"] == b"AAAA"
    assert b.snapshot()["data"] == b"BBBB"


def test_snapshot_is_stable_copy():
    cap = BoundedCapture(max_bytes=4)
    cap.feed(b"AAAA")
    snap1 = cap.snapshot()
    cap.feed(b"BBBB")  # 4-byte chunk fully meets cap -> retained is BBBB (tail)
    snap2 = cap.snapshot()
    # earlier snapshot must be unchanged
    assert snap1["data"] == b"AAAA"
    assert snap2["data"] == b"BBBB"
    # mutate the returned bytes object must not affect the instance
    snap1["data"] = b"mutated"
    assert cap.snapshot()["data"] == b"BBBB"


def test_default_capacity_is_65536():
    cap = BoundedCapture()
    assert cap._max_bytes == 65536


def test_retained_never_exceeds_capacity_accumulated():
    cap = BoundedCapture(max_bytes=8)
    for _ in range(50):
        cap.feed(b"0123456789")  # 10 bytes each
    snap = cap.snapshot()
    assert snap["retained_bytes"] <= 8
    assert snap["total_bytes"] == 500
    assert snap["dropped_bytes"] == 500 - snap["retained_bytes"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
