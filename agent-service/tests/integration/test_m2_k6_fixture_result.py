"""
RED/GREEN tests for the pure in-memory M2-K6 fixture-result JSON parser.

Owner: Kimi Code.  This file only exercises in-memory behavior of
agent-service/tests/integration/m2_fixture_result.py per the shared contract
m2-fixture-result-contract-20261112.md.  No runner / network / process / file
side effects beyond writing the verification evidence file.

Dual-cwd safe: the sibling module is imported via this file's own directory,
so the suite runs unchanged from both the agent-service root and the
integration directory.
"""

import json
import os
import sys
import traceback

import pytest

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

# Import the component under test (must exist for GREEN; import fails as RED).
from m2_fixture_result import parse_fixture_result


# A synthetic secret marker used only in test memory. It must NEVER appear in
# any exception string or formatted traceback, because the component never
# echoes the raw input.
_MARKER = b"SYNTH_SECRET_K6_9f2c"


def _payload(obj):
    return json.dumps(obj).encode("utf-8")


# ---------------------------------------------------------------------------
# 1. Valid reports preserved
# ---------------------------------------------------------------------------
def test_pretty_multiline_checks_preserved():
    doc = {
        "checks": {
            "build_passed": True,
            "tests_passed": True,
            "lint_passed": False,
        },
        "passed": 2,
        "total": 3,
        "status": "fail",
    }
    raw = json.dumps(doc, indent=2).encode("utf-8")
    out = parse_fixture_result(raw)
    assert out == doc
    assert out["checks"]["lint_passed"] is False


def test_single_line_with_surrounding_whitespace():
    raw = b"  \n\t " + _payload(
        {
            "checks": {"a": True},
            "passed": 1,
            "total": 1,
            "status": "ok",
        }
    ) + b"\r\n  "
    out = parse_fixture_result(raw)
    assert out["status"] == "ok"
    assert out["checks"] == {"a": True}


def test_valid_fail_is_returned_not_upgraded():
    doc = {
        "checks": {"a": False},
        "passed": 0,
        "total": 1,
        "status": "fail",
    }
    out = parse_fixture_result(_payload(doc))
    assert out["status"] == "fail"
    assert out == doc


def test_extra_fields_preserved():
    doc = {
        "checks": {"a": True},
        "passed": 1,
        "total": 1,
        "status": "ok",
        "observed": {"duration_ms": 42},
        "contextsClosed": ["ctx-1", "ctx-2"],
    }
    out = parse_fixture_result(_payload(doc))
    assert out["observed"] == {"duration_ms": 42}
    assert out["contextsClosed"] == ["ctx-1", "ctx-2"]
    # contextsClosed is preserved but is NOT treated as a cleanup proof:
    # a failing check still yields status 'fail'.
    doc2 = dict(doc)
    doc2["checks"] = {"a": False}
    doc2["passed"] = 0
    doc2["status"] = "fail"
    out2 = parse_fixture_result(_payload(doc2))
    assert out2["status"] == "fail"
    assert out2["contextsClosed"] == ["ctx-1", "ctx-2"]


# ---------------------------------------------------------------------------
# 2. Type / flag guards
# ---------------------------------------------------------------------------
def test_data_not_bytes_rejected():
    with pytest.raises(TypeError):
        parse_fixture_result("not bytes")  # type: ignore[arg-type]


def test_data_bytearray_rejected():
    with pytest.raises(TypeError):
        parse_fixture_result(bytearray(b"{}"))  # type: ignore[arg-type]


def test_truncated_not_bool_rejected():
    with pytest.raises(TypeError):
        parse_fixture_result(b"{}", truncated=1)  # type: ignore[arg-type]


def test_truncated_true_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(b"{}", truncated=True)


# ---------------------------------------------------------------------------
# 3. Size guard
# ---------------------------------------------------------------------------
def test_overflow_rejected():
    big = b'{"checks":{"a":true},"passed":1,"total":1,"status":"ok"}' * 3000
    assert len(big) > 65536
    with pytest.raises(ValueError):
        parse_fixture_result(big)


def test_exact_limit_accepted():
    payload = _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    )
    # pad up to exactly 65536 bytes with trailing spaces (whitespace is legal)
    pad = b" " * (65536 - len(payload))
    assert len(payload + pad) == 65536
    out = parse_fixture_result(payload + pad)
    assert out["status"] == "ok"


# ---------------------------------------------------------------------------
# 4. Decode / parse rejection (fixed message, no input echo)
# ---------------------------------------------------------------------------
def test_invalid_utf8_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(b"\xff\xfe\x00")


def test_prefix_log_line_rejected():
    raw = b"[INFO] starting harness\n" + _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    )
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_second_document_rejected():
    raw = _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    ) + b"\n" + _payload({"another": "doc"})
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_trailing_garbage_rejected():
    raw = _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    ) + b" not json"
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_top_level_array_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(b'[{"a":true}]')


def test_top_level_scalar_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(b'"just a string"')


# ---------------------------------------------------------------------------
# 5. Structure validation
# ---------------------------------------------------------------------------
def test_missing_checks_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload({"passed": 0, "total": 0, "status": "ok"})
        )


def test_empty_checks_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload({"checks": {}, "passed": 0, "total": 0, "status": "ok"})
        )


def test_numeric_looking_key_is_accepted_as_str():
    # JSON object keys are always strings; a key that looks numeric still parses
    # as a non-empty str and must be accepted (the non-str guard is defensive
    # only — a non-str key cannot arise from valid JSON).
    out = parse_fixture_result(
        _payload(
            {"checks": {"1": True}, "passed": 1, "total": 1, "status": "ok"}
        )
    )
    assert out["checks"] == {"1": True}


def test_empty_check_key_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {"checks": {"": True}, "passed": 1, "total": 1, "status": "ok"}
            )
        )


def test_non_bool_check_value_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": "yes"},
                    "passed": 1,
                    "total": 1,
                    "status": "ok",
                }
            )
        )


def test_bool_count_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": True},
                    "passed": True,  # bool, not int
                    "total": 1,
                    "status": "ok",
                }
            )
        )


def test_total_bool_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": True},
                    "passed": 1,
                    "total": True,  # bool, not int
                    "status": "ok",
                }
            )
        )


def test_total_mismatch_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": True, "b": True},
                    "passed": 2,
                    "total": 3,  # wrong
                    "status": "ok",
                }
            )
        )


def test_passed_mismatch_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": True, "b": False},
                    "passed": 2,  # wrong, should be 1
                    "total": 2,
                    "status": "fail",
                }
            )
        )


def test_status_mismatch_rejected():
    with pytest.raises(ValueError):
        parse_fixture_result(
            _payload(
                {
                    "checks": {"a": True, "b": True},
                    "passed": 2,
                    "total": 2,
                    "status": "fail",  # wrong, should be ok
                }
            )
        )


# ---------------------------------------------------------------------------
# 6. Duplicate keys / non-finite numbers
# ---------------------------------------------------------------------------
def test_duplicate_key_rejected():
    raw = b'{"checks": {"a": true, "a": false}, "passed": 1, "total": 1, "status": "ok"}'
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_nan_rejected():
    raw = b'{"checks": {"a": true}, "passed": 1, "total": 1, "status": "ok", "score": NaN}'
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_infinity_rejected():
    raw = b'{"checks": {"a": true}, "passed": 1, "total": 1, "status": "ok", "score": Infinity}'
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


# ---------------------------------------------------------------------------
# 7. Secret marker must never leak into exceptions
# ---------------------------------------------------------------------------
def test_marker_not_in_exception_str():
    raw = b"[obfuscated log] " + _MARKER + b"\n" + _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    )
    with pytest.raises(ValueError) as exc:
        parse_fixture_result(raw)
    assert _MARKER not in exc.value.args[0].encode("utf-8")


def test_marker_not_in_format_exception():
    raw = b"garbage-prefix-" + _MARKER + b"-suffix " + _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    )
    try:
        parse_fixture_result(raw)
        assert False, "expected ValueError"
    except ValueError as exc:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        assert _MARKER not in tb.encode("utf-8")


# ---------------------------------------------------------------------------
# 8. R1: deep nesting within cap and non-finite overflow floats
# ---------------------------------------------------------------------------
def test_deep_array_within_cap_rejected_as_value_error():
    # 10000-deep array, 20001 bytes (within the 65536 cap) — must NOT raise a
    # raw RecursionError; the component must convert it to a fixed ValueError.
    raw = b"[" * 10000 + b"0" + b"]" * 10000
    assert len(raw) <= 65536
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_overflow_float_rejected():
    raw = (
        b'{"checks":{"a":true},"passed":1,"total":1,"status":"ok","score":1e999}'
    )
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_negative_overflow_float_rejected():
    raw = (
        b'{"checks":{"a":true},"passed":1,"total":1,"status":"ok","score":-1e999}'
    )
    with pytest.raises(ValueError):
        parse_fixture_result(raw)


def test_finite_float_preserved():
    doc = {
        "checks": {"a": True},
        "passed": 1,
        "total": 1,
        "status": "ok",
        "score": 1.5,
        "ratio": -3.25,
    }
    out = parse_fixture_result(_payload(doc))
    assert out["score"] == 1.5
    assert out["ratio"] == -3.25


if __name__ == "__main__":
    raw = b"garbage-prefix-" + _MARKER + b"-suffix " + _payload(
        {"checks": {"a": True}, "passed": 1, "total": 1, "status": "ok"}
    )
    try:
        parse_fixture_result(raw)
        assert False, "expected ValueError"
    except ValueError as exc:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        assert _MARKER not in tb.encode("utf-8")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


def test_deep_valid_report_never_leaks_recursion_error():
    # The C decoder can accept depths that a Python post-parse walk cannot.
    data = (b'{"status":"ok","checks":{"x":true},"passed":1,"total":1,"observed":'
            + b'[' * 2000 + b'0' + b']' * 2000 + b'}')
    try:
        result = parse_fixture_result(data)
    except ValueError as exc:
        assert str(exc) == "invalid fixture result"
    else:
        assert result["checks"] == {"x": True}
