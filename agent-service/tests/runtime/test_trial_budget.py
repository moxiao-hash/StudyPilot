"""Unit tests for TrialBudgetManager (TDD RED).

Rules:
- Hard cap: 5.000000 CNY total budget for batch 'deepseek-official-first-trial'.
- File-backed atomic persistence with flock: survives process restarts and worker reloads.
- Pre-dispatch reservation: reserves worst-case spend before sending request.
- Concurrent requests safely serialize on reservation.
- Unknown usage keeps reservation (fail-closed, never releases to 0).
"""
from __future__ import annotations

import concurrent.futures
from decimal import Decimal
from pathlib import Path

import pytest

from app.runtime.trial_budget import (
    TOTAL_TRIAL_BUDGET_CNY,
    BudgetExhausted,
    TrialBudgetManager,
    calculate_worst_case_reservation,
)


@pytest.fixture()
def budget_file(tmp_path: Path) -> Path:
    return tmp_path / "trial_budget" / "budget.json"


def test_initial_state(budget_file):
    mgr = TrialBudgetManager(budget_file)
    state = mgr.get_state()
    assert state.batch_id == "deepseek-official-first-trial"
    assert state.total_budget_cny == Decimal("5.000000")
    assert state.spent_cny == Decimal("0.000000")
    assert state.reserved_cny == Decimal("0.000000")
    assert state.remaining_cny == Decimal("5.000000")
    assert state.dispatches == 0


def test_reservation_and_settlement(budget_file):
    mgr = TrialBudgetManager(budget_file)
    res_id = mgr.reserve(Decimal("0.250000"), session_id="sess-1", model="deepseek-flash")
    state = mgr.get_state()
    assert state.reserved_cny == Decimal("0.250000")
    assert state.spent_cny == Decimal("0.000000")
    assert state.remaining_cny == Decimal("4.750000")
    assert state.dispatches == 1

    # Settle actual usage (e.g. actual cost 0.005 CNY)
    mgr.settle(res_id, actual_cny=Decimal("0.005000"))
    state = mgr.get_state()
    assert state.reserved_cny == Decimal("0.000000")
    assert state.spent_cny == Decimal("0.005000")
    assert state.remaining_cny == Decimal("4.995000")


def test_survives_process_restart(budget_file):
    mgr1 = TrialBudgetManager(budget_file)
    res1 = mgr1.reserve(Decimal("0.500000"), session_id="sess-1")
    mgr1.settle(res1, actual_cny=Decimal("0.123456"))

    # Reload manager from same disk file (simulating service restart)
    mgr2 = TrialBudgetManager(budget_file)
    state2 = mgr2.get_state()
    assert state2.spent_cny == Decimal("0.123456")
    assert state2.remaining_cny == Decimal("5.000000") - Decimal("0.123456")
    assert state2.dispatches == 1


def test_budget_exhaustion_raises_cleanly(budget_file):
    mgr = TrialBudgetManager(budget_file)
    # Reserve 5.00 CNY
    mgr.reserve(Decimal("5.000000"), session_id="sess-1")
    # Next reservation must fail closed
    with pytest.raises(BudgetExhausted, match="budget exhausted"):
        mgr.reserve(Decimal("0.000001"), session_id="sess-2")


def test_unknown_usage_keeps_conservative_reservation(budget_file):
    mgr = TrialBudgetManager(budget_file)
    res_id = mgr.reserve(Decimal("0.250000"), session_id="sess-1")
    # Stream interrupted or cancelled with unknown usage
    mgr.settle_unknown_or_failed(res_id)
    state = mgr.get_state()
    # Reservation is converted into conservative spent (never released to zero!)
    assert state.reserved_cny == Decimal("0.000000")
    assert state.spent_cny == Decimal("0.250000")
    assert state.remaining_cny == Decimal("4.750000")


def test_concurrent_reservations_cannot_exceed_total_budget(budget_file):
    mgr = TrialBudgetManager(budget_file)
    # 25 concurrent threads each trying to reserve 0.25 CNY (25 * 0.25 = 6.25 > 5.00)
    # Exactly 20 should succeed (20 * 0.25 = 5.00), and 5 must fail with BudgetExhausted!
    successes = 0
    failures = 0

    def worker(i: int):
        m = TrialBudgetManager(budget_file)
        try:
            m.reserve(Decimal("0.250000"), session_id=f"sess-{i}")
            return True
        except BudgetExhausted:
            return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futures = [ex.submit(worker, i) for i in range(25)]
        for f in concurrent.futures.as_completed(futures):
            if f.result():
                successes += 1
            else:
                failures += 1

    assert successes == 20
    assert failures == 5
    final_state = mgr.get_state()
    assert final_state.reserved_cny == Decimal("5.000000")
    assert final_state.remaining_cny == Decimal("0.000000")


def test_calculate_worst_case_reservation():
    # Peak pricing: 2 CNY / 1M input, 8 CNY / 1M output
    # Input 8000 tokens: 8000 * 0.000002 = 0.016 CNY
    # Output 2048 tokens: 2048 * 0.000008 = 0.016384 CNY
    # Total ~ 0.032384 CNY, with conservative margin (e.g. min 0.10 or fixed 0.25 CNY)
    cost = calculate_worst_case_reservation(max_input_tokens=8000, max_output_tokens=2048)
    assert cost >= Decimal("0.032384")
    assert cost <= Decimal("0.500000")
