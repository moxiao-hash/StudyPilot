from __future__ import annotations

import concurrent.futures
import json
import multiprocessing
from decimal import Decimal
from pathlib import Path

import pytest

from app.runtime.trial_budget import (
    TOTAL_TRIAL_BUDGET_CNY,
    BudgetExhausted,
    TrialBudgetManager,
    calculate_actual_cost,
    calculate_worst_case_reservation,
)


@pytest.fixture()
def budget_file(tmp_path: Path) -> Path:
    return tmp_path / "trial_budget" / "budget.json"


def fresh(path):
    return TrialBudgetManager(path, bootstrap=True)


def test_initial_state(budget_file):
    state = fresh(budget_file).get_state()
    assert state.batch_id == "deepseek-official-first-trial"
    assert state.total_budget_cny == TOTAL_TRIAL_BUDGET_CNY == Decimal("5")
    assert state.spent_cny == state.reserved_cny == 0
    assert state.remaining_cny == 5
    assert state.dispatches == 0


def test_missing_never_bootstrapped_requires_explicit_provisioning(budget_file):
    with pytest.raises(BudgetExhausted):
        TrialBudgetManager(budget_file)
    assert not budget_file.exists()
    assert fresh(budget_file).get_state().remaining_cny == 5


def test_reservation_and_settlement_survives_restart(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session-1")
    assert manager.get_state().dispatches == 1
    assert manager.get_state().reserved_cny == Decimal("0.25")
    manager.settle(reservation, Decimal("0.005"))
    state = TrialBudgetManager(budget_file).get_state()
    assert state.spent_cny == Decimal("0.005")
    assert state.reserved_cny == 0
    assert state.remaining_cny == Decimal("4.995")
    assert state.dispatches == 1


def test_budget_exhaustion(budget_file):
    manager = fresh(budget_file)
    manager.reserve(Decimal("5"), "drain")
    with pytest.raises(BudgetExhausted):
        manager.reserve(Decimal("0.25"), "blocked")


@pytest.mark.parametrize("amount", [Decimal("-1"), Decimal("NaN"), Decimal("Infinity"),
                                   Decimal("-Infinity"), True, None, "garbage", {},
                                   Decimal("0.00000001"), Decimal("1e10000")])
@pytest.mark.parametrize("operation", ["reserve", "settle"])
def test_invalid_amounts_preserve_ledger(budget_file, amount, operation):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    before = budget_file.read_bytes()
    with pytest.raises((ValueError, BudgetExhausted)):
        if operation == "reserve":
            manager.reserve(amount, "bad")
        else:
            manager.settle(reservation, amount)
    assert budget_file.read_bytes() == before


@pytest.mark.parametrize("damage", ["delete", "empty", "invalid-json", "duplicate-key"])
def test_ledger_damage_never_resets_budget(budget_file, damage):
    manager = fresh(budget_file)
    manager.reserve(Decimal("5"), "drain")
    if damage == "delete":
        budget_file.unlink()
    elif damage == "empty":
        budget_file.write_text("")
    elif damage == "invalid-json":
        budget_file.write_text("{broken")
    else:
        text = budget_file.read_text()
        budget_file.write_text(text.replace('"spent_cny":', '"spent_cny": "0", "spent_cny":'))
    for action in (manager.get_state, lambda: manager.reserve(Decimal("0.25"), "no"),
                   lambda: TrialBudgetManager(budget_file), lambda: fresh(budget_file)):
        with pytest.raises(BudgetExhausted):
            action()


@pytest.mark.parametrize("field,value", [
    ("batch_id", "another-batch"), ("total_budget_cny", "50"),
    ("spent_cny", "NaN"), ("spent_cny", "-0.1"), ("spent_cny", "Infinity"),
    ("spent_cny", True), ("spent_cny", "0.00000001"), ("spent_cny", "0.1"),
    ("reserved_cny", "0"), ("reserved_cny", "-0.25"),
    ("dispatches", -1), ("dispatches", True), ("dispatches", "1"),
    ("dispatches", 0), ("active_reservations", []), ("settlements", []),
    ("blocked", "false"), ("ledger_id", "replaced"), ("schema_version", True),
])
def test_invalid_ledger_fields_fail_closed(budget_file, field, value):
    manager = fresh(budget_file)
    manager.reserve(Decimal("0.25"), "session")
    data = json.loads(budget_file.read_text())
    data[field] = value
    budget_file.write_text(json.dumps(data))
    with pytest.raises(BudgetExhausted):
        manager.reserve(Decimal("0.25"), "blocked")
    with pytest.raises(BudgetExhausted):
        fresh(budget_file)


@pytest.mark.parametrize("field", ["batch_id", "total_budget_cny", "spent_cny", "reserved_cny",
                                  "dispatches", "active_reservations", "settlements", "ledger_id",
                                  "schema_version", "blocked"])
def test_missing_required_ledger_fields_fail_closed(budget_file, field):
    manager = fresh(budget_file)
    data = json.loads(budget_file.read_text())
    del data[field]
    budget_file.write_text(json.dumps(data))
    with pytest.raises(BudgetExhausted):
        manager.get_state()


@pytest.mark.parametrize("field,value", [("amount", "-0.25"), ("amount", "NaN"),
                                       ("sessionId", ""), ("model", ""), ("amount", True)])
def test_invalid_reservation_entry_fails_closed(budget_file, field, value):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    data = json.loads(budget_file.read_text())
    data["active_reservations"][reservation][field] = value
    budget_file.write_text(json.dumps(data))
    with pytest.raises(BudgetExhausted):
        manager.settle(reservation, Decimal("0.001"))


@pytest.mark.parametrize("target", ["marker", "lock", "both"])
def test_missing_guard_never_reinitializes(budget_file, target):
    manager = fresh(budget_file)
    manager.reserve(Decimal("5"), "drain")
    if target in ("marker", "both"):
        manager._marker_path.unlink()
    if target == "lock":
        manager._lock_path.unlink()
    if target == "both":
        budget_file.unlink()
    with pytest.raises(BudgetExhausted):
        manager.get_state()
    with pytest.raises(BudgetExhausted):
        TrialBudgetManager(budget_file)
    with pytest.raises(BudgetExhausted):
        fresh(budget_file)


def test_interrupted_bootstrap_cannot_be_retried_as_fresh(budget_file, monkeypatch):
    def fail_write(self, data):
        raise OSError("simulated disk failure")
    with monkeypatch.context() as patch:
        patch.setattr(TrialBudgetManager, "_write_json", fail_write)
        with pytest.raises((OSError, BudgetExhausted)):
            fresh(budget_file)
    with pytest.raises(BudgetExhausted):
        fresh(budget_file)


def test_corrupt_marker_fails_closed(budget_file):
    manager = fresh(budget_file)
    manager._marker_path.write_text("{}")
    with pytest.raises(BudgetExhausted):
        manager.reserve(Decimal("0.25"), "blocked")


def test_unknown_usage_retains_active_reservation(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    manager.settle_unknown_or_failed(reservation)
    manager.settle_unknown_or_failed(reservation)
    state = TrialBudgetManager(budget_file).get_state()
    assert state.spent_cny == 0
    assert state.reserved_cny == Decimal("0.25")
    assert state.remaining_cny == Decimal("4.75")
    assert state.dispatches == 1


def test_settlement_idempotent_but_conflicting_or_unknown_rejected(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    manager.settle(reservation, Decimal("0.001"))
    manager = TrialBudgetManager(budget_file)
    before = budget_file.read_bytes()
    manager.settle(reservation, Decimal("0.001"))
    assert budget_file.read_bytes() == before
    with pytest.raises(BudgetExhausted):
        manager.settle(reservation, Decimal("0.002"))
    with pytest.raises(BudgetExhausted):
        manager.settle("unknown", Decimal("0"))
    with pytest.raises(BudgetExhausted):
        manager.settle_unknown_or_failed("unknown")
    assert manager.get_state().spent_cny == Decimal("0.001")


def test_overspend_retains_reservation_and_blocks_future_dispatch_after_restart(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    with pytest.raises(BudgetExhausted):
        manager.settle(reservation, Decimal("0.2500005"))
    restarted = TrialBudgetManager(budget_file)
    assert restarted.get_state().reserved_cny == Decimal("0.25")
    assert restarted.get_state().remaining_cny == 0
    with pytest.raises(BudgetExhausted):
        restarted.reserve(Decimal("0.25"), "blocked")


def test_release_requires_proven_not_sent_and_reverts_dispatch_count(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "not-sent")
    with pytest.raises((ValueError, BudgetExhausted)):
        manager.release_not_sent(reservation)
    assert manager.get_state().reserved_cny == Decimal("0.25")
    manager.release_not_sent(reservation, proven_not_sent=True)
    manager.release_not_sent(reservation, proven_not_sent=True)
    state = manager.get_state()
    assert state.spent_cny == state.reserved_cny == state.dispatches == 0
    assert state.remaining_cny == 5
    with pytest.raises(BudgetExhausted):
        manager.settle(reservation, Decimal("0"))


@pytest.mark.parametrize("usage,expected", [
    ({"prompt_tokens": 1000, "completion_tokens": 10}, "0.002080"),
    ({"prompt_tokens": 1000, "completion_tokens": 10,
      "prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200}, "0.000880"),
    ({"prompt_tokens": 1000, "completion_tokens": 10,
      "prompt_tokens_details": {"cached_tokens": 800}}, "0.000880"),
    ({"prompt_tokens": 1, "completion_tokens": 0,
      "prompt_cache_hit_tokens": 1}, "0.0000005"),
    ({"prompt_tokens": 0, "completion_tokens": 0}, "0"),
])
def test_raw_wire_usage_bills_prompt_inclusive_of_cache_once(budget_file, usage, expected):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    assert manager.settle_wire_usage(reservation, usage) is True
    assert manager.settle_wire_usage(reservation, usage) is True
    assert manager.get_state().spent_cny == Decimal(expected)
    assert manager.get_state().reserved_cny == 0


@pytest.mark.parametrize("usage", [
    None, [], {}, {"inputTokens": 1000, "outputTokens": 10},
    {"prompt_tokens": 1000}, {"completion_tokens": 10},
    {"prompt_tokens": True, "completion_tokens": 10},
    {"prompt_tokens": "1000", "completion_tokens": 10},
    {"prompt_tokens": -1, "completion_tokens": 10},
    {"prompt_tokens": 1.0, "completion_tokens": 10},
    {"prompt_tokens": 1000, "completion_tokens": None},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_cache_hit_tokens": 1001},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_cache_miss_tokens": 999},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_cache_hit_tokens": 800,
     "prompt_cache_miss_tokens": 201},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_tokens_details": None},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": -1}},
    {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_cache_hit_tokens": 800,
     "prompt_tokens_details": {"cached_tokens": 700}},
    {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 1011},
    {"prompt_tokens": 10**100, "completion_tokens": 0},
])
def test_malformed_usage_never_releases_reservation(budget_file, usage):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    before = budget_file.read_bytes()
    assert manager.settle_wire_usage(reservation, usage) is False
    assert budget_file.read_bytes() == before
    assert manager.get_state().reserved_cny == Decimal("0.25")


def test_wire_usage_conflict_and_overspend_fail_closed(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    manager.settle_wire_usage(reservation, {"prompt_tokens": 1, "completion_tokens": 1})
    with pytest.raises(BudgetExhausted):
        manager.settle_wire_usage(reservation, {"prompt_tokens": 2, "completion_tokens": 1})
    with pytest.raises(BudgetExhausted):
        manager.settle_wire_usage("unknown", {"prompt_tokens": 1, "completion_tokens": 1})
    second = manager.reserve(Decimal("0.25"), "session")
    with pytest.raises(BudgetExhausted):
        manager.settle_wire_usage(second, {"prompt_tokens": 0, "completion_tokens": 40000})
    with pytest.raises(BudgetExhausted):
        manager.reserve(Decimal("0.25"), "blocked")


def test_exact_cost_never_rounds_down_half_microyuan():
    assert calculate_actual_cost(1, 0, 1) == Decimal("0.0000005")
    assert calculate_actual_cost(1000, 10, 800) == Decimal("0.000880")
    with pytest.raises(ValueError):
        calculate_actual_cost(1, 0, 2)
    with pytest.raises(ValueError):
        calculate_actual_cost(-1, 0)


def test_calculate_worst_case_reservation():
    assert calculate_worst_case_reservation() == Decimal("0.25")


def test_default_path_is_project_scoped_and_cwd_independent(monkeypatch, tmp_path):
    from app.runtime.trial_budget import DEFAULT_BUDGET_PATH
    assert DEFAULT_BUDGET_PATH.is_absolute()
    assert DEFAULT_BUDGET_PATH.name == "deepseek-official-first-trial.json"
    assert ".studypilot-runtime" in DEFAULT_BUDGET_PATH.parts
    seen = []
    def observe(self, bootstrap):
        seen.append(self.file_path)
    monkeypatch.setattr(TrialBudgetManager, "_initialize", observe)
    TrialBudgetManager()
    monkeypatch.chdir(tmp_path)
    TrialBudgetManager()
    assert seen == [DEFAULT_BUDGET_PATH, DEFAULT_BUDGET_PATH]


def _reserve_last_slot(path, barrier):
    manager = TrialBudgetManager(path)
    barrier.wait(timeout=15)
    try:
        manager.reserve(Decimal("0.25"), "process")
        return True
    except BudgetExhausted:
        return False


def test_multiprocess_last_slot_only_one_dispatch(budget_file):
    manager = fresh(budget_file)
    drain = manager.reserve(Decimal("4.75"), "drain")
    manager.settle(drain, Decimal("4.75"))
    context = multiprocessing.get_context("spawn")
    with context.Manager() as shared:
        barrier = shared.Barrier(6)
        with concurrent.futures.ProcessPoolExecutor(max_workers=6, mp_context=context) as pool:
            results = list(pool.map(_reserve_last_slot, [budget_file] * 6, [barrier] * 6))
    assert results.count(True) == 1
    assert results.count(False) == 5
    state = TrialBudgetManager(budget_file).get_state()
    assert state.dispatches == 2
    assert state.remaining_cny == 0
    assert state.reserved_cny == Decimal("0.25")


def test_replaced_lock_is_not_accepted(budget_file):
    manager = fresh(budget_file)
    manager.reserve(Decimal("5"), "drain")
    replacement = manager._lock_path.with_suffix(".replacement")
    replacement.write_text("")
    replacement.replace(manager._lock_path)
    with pytest.raises(BudgetExhausted):
        TrialBudgetManager(budget_file)
    with pytest.raises(BudgetExhausted):
        manager.get_state()


def test_legacy_ledger_is_never_silently_migrated_or_reset(budget_file):
    budget_file.parent.mkdir(parents=True)
    budget_file.write_text(json.dumps({
        "batch_id": "deepseek-official-first-trial", "total_budget_cny": "5",
        "spent_cny": "5", "reserved_cny": "0", "dispatches": 1,
        "active_reservations": {},
    }))
    before = budget_file.read_bytes()
    with pytest.raises(BudgetExhausted):
        fresh(budget_file)
    assert budget_file.read_bytes() == before


@pytest.mark.parametrize("field,value", [("actual_cny", "-1"), ("actual_cny", "NaN"),
                                       ("actual_cny", "0.26"), ("status", "unknown"),
                                       ("amount", "-1"), ("sessionId", None)])
def test_corrupt_settlement_history_fails_closed(budget_file, field, value):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    manager.settle(reservation, Decimal("0.001"))
    data = json.loads(budget_file.read_text())
    data["settlements"][reservation][field] = value
    budget_file.write_text(json.dumps(data))
    with pytest.raises(BudgetExhausted):
        TrialBudgetManager(budget_file)


def test_concurrent_settlement_is_applied_once(budget_file):
    manager = fresh(budget_file)
    reservation = manager.reserve(Decimal("0.25"), "session")
    def settle(_):
        TrialBudgetManager(budget_file).settle(reservation, Decimal("0.001"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(settle, range(16)))
    assert manager.get_state().spent_cny == Decimal("0.001")
    assert manager.get_state().dispatches == 1


def test_concurrent_threads_cannot_exceed_total(budget_file):
    manager = fresh(budget_file)
    def attempt(index):
        try:
            TrialBudgetManager(budget_file).reserve(Decimal("0.25"), f"session-{index}")
            return True
        except BudgetExhausted:
            return False
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(25)))
    assert sum(results) == 20
    assert manager.get_state().reserved_cny == 5
