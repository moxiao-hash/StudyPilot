"""
M2-K6 纯内存 helper JSON 结果解析组件 (parse_fixture_result) — v1.

Owner: Kimi Code.  Single Owner of this file: Kimi Code.
This is a brand-new, non-overlapping, pure in-memory component.  It does NOT
recover any previous K5/Z10/R1/WIP work and does NOT wire into any runner.

It fixes the old runner's defect of parsing only the last pretty-JSON line and
dropping `checks`: the whole document is parsed as JSON and `checks` is fully
validated.  This component is verified in isolation only; passing these tests
does not prove any runner / browser / B1-B3 / M2 behavior.

Contract: m2-fixture-result-contract-20261112.md
  - parse_fixture_result(data: bytes, *, truncated: bool = False) -> dict
  - Standard library only.  Pure in-memory: no I/O, thread, network,
    subprocess, or other side effects.
  - data must be exact bytes; truncated must be exact bool (TypeError else).
  - truncated=True is rejected with ValueError (bounded tail is never treated
    as a complete result).
  - raw input over 65536 bytes is rejected with ValueError.
  - strict UTF-8 decode (no BOM); the entire document is parsed as one JSON
    value; leading/trailing whitespace is allowed, but prefix logs, trailing
    garbage, and a second document are rejected.
  - NaN / Infinity and duplicate keys at any depth are rejected.
  - parse / validation failures raise a fixed safe ValueError message that
    never echoes the raw input or the underlying JSONDecodeError; the low
    level chain is suppressed via `from None`.
  - top-level must be a dict; `checks` must be a non-empty dict with non-empty
    str keys and exact-bool values.
  - `passed` / `total` must be exact int (bool rejected); total == len(checks),
    passed == count of True checks.
  - `status` must be 'ok' (all checks True) or 'fail' (any check False) and
    consistent; a legal `fail` report is returned as-is, never upgraded to ok.
  - extra fields (e.g. `observed`, `contextsClosed`) are preserved and are NOT
    treated as cleanup proof.
  - the return value should not be written to logs directly; this package's
    tests use only synthetic data with no secrets.
"""

from __future__ import annotations

import json
import math

__all__ = ("parse_fixture_result",)

_MAX_BYTES = 65536

# Fixed, safe messages only — none of these ever contain the raw input or the
# underlying JSONDecodeError text.
_MSG_DATA_TYPE = "data must be bytes"
_MSG_TRUNCATED_TYPE = "truncated must be bool"
_MSG_TRUNCATED_TRUE = "truncated input is not supported"
_MSG_SIZE = "fixture result exceeds size limit"
_MSG_INVALID = "invalid fixture result"


def _no_duplicate_pairs(pairs):
    """object_pairs_hook: reject duplicate keys at any depth."""
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError(_MSG_INVALID)
        seen.add(key)
    return dict(pairs)


def _reject_constant(_token: str):
    """parse_constant hook: reject NaN / Infinity / -Infinity."""
    raise ValueError(_MSG_INVALID)


def _reject_non_finite(node) -> None:
    """Recursively reject non-finite floats (inf / -inf); finite values kept.

    Legitimate JSON has no NaN/Infinity literal, but large exponents such as
    "1e999" deserialize silently to inf under the C parser.  We walk the parsed
    structure (dict / list / scalar) so an overflow hidden inside any field is
    still caught, while ordinary finite floats/ints are preserved.
    """
    if type(node) is float:
        if not math.isfinite(node):
            raise ValueError(_MSG_INVALID)
    elif type(node) is dict:
        for value in node.values():
            _reject_non_finite(value)
    elif type(node) is list:
        for item in node:
            _reject_non_finite(item)


def parse_fixture_result(data: bytes, *, truncated: bool = False) -> dict:
    # --- precise type guards (TypeError, fixed safe message) ---
    if type(data) is not bytes:
        raise TypeError(_MSG_DATA_TYPE)
    if type(truncated) is not bool:
        raise TypeError(_MSG_TRUNCATED_TYPE)

    # A truncated tail must never be treated as a complete result.
    if truncated:
        raise ValueError(_MSG_TRUNCATED_TRUE)

    # Bounded size guard on raw bytes.
    if len(data) > _MAX_BYTES:
        raise ValueError(_MSG_SIZE)

    # Strict UTF-8 decode (no BOM). Failure must not echo the input.
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError(_MSG_INVALID) from None

    # Parse the entire document; reject NaN/Infinity and duplicate keys,
    # prefix logs, trailing garbage, and a second document. The low-level
    # error chain is suppressed so nothing about the input leaks. A
    # capacity-bounded document can still blow the C-level JSON recursion
    # limit (e.g. a 10000-deep array): that must surface as the same fixed
    # ValueError, never a raw RecursionError.
    try:
        doc = json.loads(
            text,
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_reject_constant,
        )
    except RecursionError:
        raise ValueError(_MSG_INVALID) from None
    except (ValueError, json.JSONDecodeError):
        raise ValueError(_MSG_INVALID) from None

    # Reject non-finite numbers that slipped past the parser (e.g. "1e999"
    # deserializes silently to inf). Finite floats/ints are preserved.
    _reject_non_finite(doc)

    if type(doc) is not dict:
        raise ValueError(_MSG_INVALID)

    # --- checks validation ---
    checks = doc.get("checks")
    if type(checks) is not dict or len(checks) == 0:
        raise ValueError(_MSG_INVALID)
    true_count = 0
    for key, value in checks.items():
        if type(key) is not str or key == "":
            raise ValueError(_MSG_INVALID)
        if type(value) is not bool:
            raise ValueError(_MSG_INVALID)
        if value is True:
            true_count += 1

    # --- passed / total validation (exact int; bool rejected) ---
    passed = doc.get("passed")
    total = doc.get("total")
    if type(passed) is not int or type(total) is not int:
        raise ValueError(_MSG_INVALID)
    if total != len(checks) or passed != true_count:
        raise ValueError(_MSG_INVALID)

    # --- status validation ---
    status = doc.get("status")
    expected_status = "ok" if true_count == len(checks) else "fail"
    if status not in ("ok", "fail") or status != expected_status:
        raise ValueError(_MSG_INVALID)

    # Return the report as-is (extra fields preserved; a legal 'fail' is never
    # upgraded to 'ok'). Top-level dict is already a fresh object from the hook.
    return doc
