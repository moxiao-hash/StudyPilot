"""Persistent atomic trial budget manager for DeepSeek official API (first trial batch).

User constraint:
- Batch ID: 'deepseek-official-first-trial'
- Hard limit: 5.000000 CNY across all sessions, workers, and process restarts.
- Pre-dispatch reservation: reserves worst-case spend before network attempt.
- Atomic file locking (fcntl.flock) ensures concurrent workers serialize safely.
- Unknown usage retains the conservative reservation (never released to zero).
- Pricing source: DeepSeek official Chinese pricing snapshot 2026-10-28:
    - Input (cache miss): 2.00 CNY / 1,000,000 tokens = 0.000002 CNY / token
    - Input (cache hit):  0.50 CNY / 1,000,000 tokens = 0.0000005 CNY / token
    - Output:             8.00 CNY / 1,000,000 tokens = 0.000008 CNY / token
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .errors import RuntimeErrorBase

BATCH_ID = "deepseek-official-first-trial"
TOTAL_TRIAL_BUDGET_CNY = Decimal("5.000000")

# Peak pricing per token (2026-10-28 official pricing)
PRICE_INPUT_CACHE_MISS_PER_TOKEN = Decimal("0.000002")
PRICE_INPUT_CACHE_HIT_PER_TOKEN = Decimal("0.0000005")
PRICE_OUTPUT_PER_TOKEN = Decimal("0.000008")

# Default worst-case reservation per actual network dispatch
DEFAULT_WORST_CASE_RESERVATION = Decimal("0.250000")


class BudgetExhausted(RuntimeErrorBase):
    code = "BUDGET_EXHAUSTED"


@dataclass(frozen=True)
class BudgetState:
    batch_id: str
    total_budget_cny: Decimal
    spent_cny: Decimal
    reserved_cny: Decimal
    remaining_cny: Decimal
    dispatches: int


def calculate_worst_case_reservation(
    max_input_tokens: int = 8000,
    max_output_tokens: int = 2048,
    fixed_slot: Decimal = DEFAULT_WORST_CASE_RESERVATION,
) -> Decimal:
    """Calculate worst-case cost for one request with peak pricing and conservative margin."""
    theoretical = (
        Decimal(max_input_tokens) * PRICE_INPUT_CACHE_MISS_PER_TOKEN
        + Decimal(max_output_tokens) * PRICE_OUTPUT_PER_TOKEN
    )
    # Return at least the theoretical worst case, using fixed conservative slot
    return max(theoretical, fixed_slot)


def calculate_actual_cost(
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
) -> Decimal:
    """Calculate exact actual cost from reported token usage."""
    miss_tokens = max(0, input_tokens - cache_read_tokens)
    cost = (
        Decimal(miss_tokens) * PRICE_INPUT_CACHE_MISS_PER_TOKEN
        + Decimal(cache_read_tokens) * PRICE_INPUT_CACHE_HIT_PER_TOKEN
        + Decimal(output_tokens) * PRICE_OUTPUT_PER_TOKEN
    )
    return cost.quantize(Decimal("0.000001"))


class TrialBudgetManager:
    """Persistent, file-backed atomic budget controller."""

    def __init__(self, file_path: Path | str) -> None:
        self.file_path = Path(file_path)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.file_path.with_suffix(".lock")
        self._ensure_file()

    def _ensure_file(self) -> None:
        if not self.file_path.exists():
            with self._locked_file():
                if not self.file_path.exists():
                    data = {
                        "batch_id": BATCH_ID,
                        "total_budget_cny": str(TOTAL_TRIAL_BUDGET_CNY),
                        "spent_cny": "0.000000",
                        "reserved_cny": "0.000000",
                        "dispatches": 0,
                        "active_reservations": {},
                    }
                    self._write_json(data)

    def _locked_file(self):
        class LockContext:
            def __init__(self, lock_path: Path):
                self.lock_path = lock_path
                self.fd = None

            def __enter__(self):
                self.fd = open(self.lock_path, "w")
                fcntl.flock(self.fd, fcntl.LOCK_EX)
                return self

            def __exit__(self, *args):
                if self.fd:
                    try:
                        fcntl.flock(self.fd, fcntl.LOCK_UN)
                        self.fd.close()
                    except Exception:
                        pass

        return LockContext(self._lock_path)

    def _read_json(self) -> dict:
        try:
            return json.loads(self.file_path.read_text())
        except Exception:
            return {
                "batch_id": BATCH_ID,
                "total_budget_cny": str(TOTAL_TRIAL_BUDGET_CNY),
                "spent_cny": "0.000000",
                "reserved_cny": "0.000000",
                "dispatches": 0,
                "active_reservations": {},
            }

    def _write_json(self, data: dict) -> None:
        tmp = self.file_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        os.replace(tmp, self.file_path)

    def get_state(self) -> BudgetState:
        with self._locked_file():
            data = self._read_json()
            total = Decimal(data["total_budget_cny"])
            spent = Decimal(data["spent_cny"])
            reserved = Decimal(data["reserved_cny"])
            remaining = max(Decimal("0.000000"), total - spent - reserved)
            return BudgetState(
                batch_id=data["batch_id"],
                total_budget_cny=total,
                spent_cny=spent,
                reserved_cny=reserved,
                remaining_cny=remaining,
                dispatches=int(data.get("dispatches", 0)),
            )

    def reserve(
        self,
        amount_cny: Decimal,
        session_id: str,
        model: str = "deepseek-flash",
    ) -> str:
        """Atomically reserve worst-case amount prior to network dispatch."""
        with self._locked_file():
            data = self._read_json()
            total = Decimal(data["total_budget_cny"])
            spent = Decimal(data["spent_cny"])
            reserved = Decimal(data["reserved_cny"])
            if spent + reserved + amount_cny > total:
                remaining = max(Decimal("0.000000"), total - spent - reserved)
                raise BudgetExhausted(
                    f"budget exhausted: needed {amount_cny} CNY, remaining {remaining} CNY "
                    f"(spent {spent} CNY, in-flight reserved {reserved} CNY of total {total} CNY)"
                )
            res_id = f"res-{secrets.token_hex(8)}"
            data["reserved_cny"] = str(reserved + amount_cny)
            data["dispatches"] = int(data.get("dispatches", 0)) + 1
            if "active_reservations" not in data:
                data["active_reservations"] = {}
            data["active_reservations"][res_id] = {
                "amount": str(amount_cny),
                "sessionId": session_id,
                "model": model,
            }
            self._write_json(data)
            return res_id

    def settle(self, res_id: str, actual_cny: Decimal) -> None:
        """Settle an existing reservation with actual incurred cost."""
        with self._locked_file():
            data = self._read_json()
            reservations = data.get("active_reservations", {})
            res_entry = reservations.pop(res_id, None)
            if res_entry is None:
                # Already settled or unknown
                return
            res_amount = Decimal(res_entry["amount"])
            reserved = Decimal(data["reserved_cny"])
            spent = Decimal(data["spent_cny"])

            new_reserved = max(Decimal("0.000000"), reserved - res_amount)
            new_spent = spent + actual_cny
            data["reserved_cny"] = str(new_reserved)
            data["spent_cny"] = str(new_spent)
            self._write_json(data)

    def settle_unknown_or_failed(self, res_id: str) -> None:
        """When usage is unknown / aborted, retain the conservative reservation as spent (fail-closed)."""
        with self._locked_file():
            data = self._read_json()
            reservations = data.get("active_reservations", {})
            res_entry = reservations.pop(res_id, None)
            if res_entry is None:
                return
            res_amount = Decimal(res_entry["amount"])
            reserved = Decimal(data["reserved_cny"])
            spent = Decimal(data["spent_cny"])

            new_reserved = max(Decimal("0.000000"), reserved - res_amount)
            # Retain reservation amount as spent (conservative accounting)
            new_spent = spent + res_amount
            data["reserved_cny"] = str(new_reserved)
            data["spent_cny"] = str(new_spent)
            self._write_json(data)
