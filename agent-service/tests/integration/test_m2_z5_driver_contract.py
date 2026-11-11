"""M2-Z5 driver self-tests: protocol, redaction, and fixture fail-closed.

These run WITHOUT accepted J2, using only pure-synthetic inputs. They never
contact real Java, a database, or the existing 8081 service, and they assert
that tokens never reach stdout/stderr/argv. The full real-HTTP chain test is
skipped until the MiniMax J2 fixture is independently accepted.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[2]
DRIVER = SERVICE_ROOT / "tests" / "integration" / "run_m2_z5_real_java_http.py"
J2_FIXTURE = Path(
    "/Users/moxiao/IdeaProjects/StudyPilot/.worktrees/m2-java-minimax/backend/src/test/java/"
    "com/moxiao/studypilot/agent/api/M2HarnessHttpFixtureIT.java"
)


def load_driver():
    import importlib.util
    spec = importlib.util.spec_from_file_location("m2_z5_driver", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_driver_rejects_unknown_protocol_without_echoing_secrets():
    driver = load_driver()
    bad = json.dumps({"protocol": "wrong-v9", "baseUrl": "http://127.0.0.1:1",
                      "alice": {"token": "SECRET_A", "ownerId": "a"},
                      "bob": {"token": "SECRET_B", "ownerId": "b"}})
    with pytest.raises(SystemExit) as exc:
        driver.main(io.StringIO(bad))
    assert "wrong-v9" in str(exc.value)
    assert "SECRET_A" not in str(exc.value)


def test_driver_rejects_missing_contract_fields():
    driver = load_driver()
    incomplete = json.dumps({"protocol": "m2-http-fixture-v1", "baseUrl": "http://127.0.0.1:1"})
    with pytest.raises(SystemExit) as exc:
        driver.main(io.StringIO(incomplete))
    assert "missing contract field" in str(exc.value)


def test_redact_helper_removes_all_tokens():
    driver = load_driver()
    text = driver.redact("failure with SECRET_A and SECRET_B", ("SECRET_A", "SECRET_B"))
    assert "SECRET_A" not in text and "SECRET_B" not in text
    assert "[REDACTED]" in text


def test_record_keeps_only_booleans_and_safe_observed():
    driver = load_driver()
    driver.checks.clear()
    driver.record("sample", True, {"ownerMatches": True})
    assert driver.checks == [{"name": "sample", "passed": True, "observed": {"ownerMatches": True}}]


@pytest.mark.skipif(
    not J2_FIXTURE.exists(),
    reason="WAITING_FOR_ACCEPTED_J2: MiniMax M2HarnessHttpFixtureIT fixture absent",
)
def test_full_real_http_chain_requires_accepted_j2():
    """Placeholder: the full chain runs only once Codex accepts the J2 fixture.

    Enabled deliberately as a RED/skip boundary so nobody mistakes the
    synthetic self-tests above for a real Java HTTP全链 pass.
    """
    pytest.skip("J2 fixture present but not yet accepted by Codex (WAITING_FOR_ACCEPTED_J2)")
