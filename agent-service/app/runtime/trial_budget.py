"""Persistent, fail-closed accounting for the fixed DeepSeek first-trial batch.

Provision a genuinely new batch once with ``bootstrap=True``. Normal restarts
must open the existing ledger without that flag. Never automatically recover a
missing ledger, initialization marker, or lock: recovery requires operator
reconciliation of actual historical spend, outside this development ledger.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .errors import RuntimeErrorBase

BATCH_ID = "deepseek-official-first-trial"
TOTAL_TRIAL_BUDGET_CNY = Decimal("5.000000")
PRICE_INPUT_CACHE_MISS_PER_TOKEN = Decimal("0.000002")
PRICE_INPUT_CACHE_HIT_PER_TOKEN = Decimal("0.0000005")
PRICE_OUTPUT_PER_TOKEN = Decimal("0.000008")
DEFAULT_WORST_CASE_RESERVATION = Decimal("0.250000")
_QUANTUM = Decimal("0.0000001")
_MAX_AMOUNT = Decimal("1000000000000")
_MAX_TOKENS = 10**12


def _project_root() -> Path:
    root = Path(__file__).resolve().parents[3]
    git_file = root / ".git"
    if git_file.is_file():
        text = git_file.read_text().strip()
        if text.startswith("gitdir: "):
            git_dir = (root / text.removeprefix("gitdir: ")).resolve()
            common = git_dir / "commondir"
            if common.is_file():
                return (git_dir / common.read_text().strip()).resolve().parent
    return root


DEFAULT_BUDGET_PATH = (
    _project_root() / ".studypilot-runtime" / "trial_budget" / f"{BATCH_ID}.json"
)


class BudgetExhausted(RuntimeErrorBase):
    """No dispatch permitted: exhausted, inconsistent, or unavailable ledger."""

    code = "BUDGET_EXHAUSTED"


@dataclass(frozen=True)
class BudgetState:
    batch_id: str
    total_budget_cny: Decimal
    spent_cny: Decimal
    reserved_cny: Decimal
    remaining_cny: Decimal
    dispatches: int


def _amount(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, str, int, float)):
        raise ValueError("amount must be a finite nonnegative decimal")
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0 or result > _MAX_AMOUNT:
            raise ValueError("amount must be finite, nonnegative, and bounded")
        if result != result.quantize(_QUANTUM):
            raise ValueError("amount must be an exact multiple of 0.0000001 CNY")
    except InvalidOperation as exc:
        raise ValueError("invalid amount") from exc
    return result


def _tokens(value) -> int:
    if type(value) is not int or not 0 <= value <= _MAX_TOKENS:
        raise ValueError("token counts must be bounded nonnegative integers")
    return value


def calculate_worst_case_reservation(
    max_input_tokens: int = 8000,
    max_output_tokens: int = 2048,
    fixed_slot: Decimal = DEFAULT_WORST_CASE_RESERVATION,
) -> Decimal:
    return max(
        Decimal(_tokens(max_input_tokens)) * PRICE_INPUT_CACHE_MISS_PER_TOKEN
        + Decimal(_tokens(max_output_tokens)) * PRICE_OUTPUT_PER_TOKEN,
        _amount(fixed_slot),
    )


def calculate_actual_cost(
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
) -> Decimal:
    """Input is total prompt tokens, INCLUDING cache hits; retain half-micro CNY."""
    prompt, output, hit = map(_tokens, (input_tokens, output_tokens, cache_read_tokens))
    if hit > prompt:
        raise ValueError("cache hit tokens exceed prompt tokens")
    return (
        Decimal(prompt - hit) * PRICE_INPUT_CACHE_MISS_PER_TOKEN
        + Decimal(hit) * PRICE_INPUT_CACHE_HIT_PER_TOKEN
        + Decimal(output) * PRICE_OUTPUT_PER_TOKEN
    )


def _wire_cost(usage: dict) -> Decimal:
    if not isinstance(usage, dict):
        raise ValueError("usage must be an OpenAI usage object")
    prompt = _tokens(usage["prompt_tokens"])
    completion = _tokens(usage["completion_tokens"])
    hit = _tokens(usage["prompt_cache_hit_tokens"]) if "prompt_cache_hit_tokens" in usage else 0
    if "prompt_tokens_details" in usage:
        details = usage["prompt_tokens_details"]
        if not isinstance(details, dict):
            raise ValueError("invalid prompt token details")
        if "cached_tokens" in details:
            cached = _tokens(details["cached_tokens"])
            if "prompt_cache_hit_tokens" in usage and cached != hit:
                raise ValueError("conflicting cache counts")
            hit = cached
    if "prompt_cache_miss_tokens" in usage:
        miss = _tokens(usage["prompt_cache_miss_tokens"])
        if miss + hit != prompt:
            raise ValueError("cache hit + miss must equal total prompt tokens")
    if "total_tokens" in usage and _tokens(usage["total_tokens"]) != prompt + completion:
        raise ValueError("inconsistent total tokens")
    return calculate_actual_cost(prompt, completion, hit)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _load_json(path: Path) -> dict:
    data = json.loads(path.read_text(), object_pairs_hook=_unique_object)
    if not isinstance(data, dict):
        raise ValueError("expected JSON object")
    return data


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


class TrialBudgetManager:
    """One locked ledger shared by all sessions, workers, and service restarts.

    reserve() counts one dispatch conservatively before send. Only a provably
    unsent request may undo that count. Failed/aborted requests retain occupancy.
    The initialization marker is durable before the first ledger write; partial
    initialization therefore fails closed instead of minting a new allowance.
    """

    def __init__(self, file_path: Path | str | None = None, *, bootstrap: bool = False) -> None:
        self.file_path = Path(file_path if file_path is not None else DEFAULT_BUDGET_PATH).absolute()
        self._lock_path = self.file_path.with_suffix(".lock")
        self._marker_path = self.file_path.with_suffix(".initialized")
        self._initialize(bootstrap)

    def _initialize(self, bootstrap: bool) -> None:
        created = False
        try:
            if bootstrap:
                self.file_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    fd = os.open(self._lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.fsync(fd)
                    os.close(fd)
                    self._sync_directory()
                    created = True
            with self._locked_file():
                if created:
                    if self.file_path.exists() or self._marker_path.exists():
                        raise BudgetExhausted("existing batch artifacts require reconciliation")
                    ledger_id = secrets.token_hex(16)
                    lock_stat = self._lock_path.stat()
                    marker = {
                        "batch_id": BATCH_ID, "ledger_id": ledger_id,
                        "lock_device": lock_stat.st_dev, "lock_inode": lock_stat.st_ino,
                    }
                    with self._marker_path.open("x") as stream:
                        json.dump(marker, stream)
                        stream.flush()
                        os.fsync(stream.fileno())
                    self._sync_directory()
                    self._write_json({
                        "schema_version": 1,
                        "ledger_id": ledger_id,
                        "batch_id": BATCH_ID,
                        "total_budget_cny": str(TOTAL_TRIAL_BUDGET_CNY),
                        "spent_cny": "0",
                        "reserved_cny": "0",
                        "dispatches": 0,
                        "active_reservations": {},
                        "settlements": {},
                        "blocked": False,
                    })
                self._read_json()
        except (OSError, ValueError) as exc:
            raise BudgetExhausted("ledger initialization unavailable; explicit reconciliation required") from exc

    @contextmanager
    def _locked_file(self):
        try:
            fd = os.open(self._lock_path, os.O_RDWR | os.O_NOFOLLOW)
            with os.fdopen(fd, "r+") as stream:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                locked = os.fstat(stream.fileno())
                current = self._lock_path.stat()
                if (locked.st_dev, locked.st_ino) != (current.st_dev, current.st_ino):
                    raise BudgetExhausted("budget lock replaced; reconciliation required")
                try:
                    yield
                finally:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        except OSError as exc:
            raise BudgetExhausted("budget storage/lock unavailable; dispatch denied") from exc

    def _read_json(self) -> dict:
        try:
            marker = _load_json(self._marker_path)
            if marker.get("batch_id") != BATCH_ID or not _text(marker.get("ledger_id")):
                raise ValueError("invalid initialization marker")
            lock_stat = self._lock_path.stat()
            if (type(marker.get("lock_device")) is not int
                    or type(marker.get("lock_inode")) is not int
                    or (marker["lock_device"], marker["lock_inode"]) != (lock_stat.st_dev, lock_stat.st_ino)):
                raise ValueError("lock differs from initialized batch")
            data = _load_json(self.file_path)
            if data["ledger_id"] != marker["ledger_id"]:
                raise ValueError("ledger does not match initialization marker")
            self._validate(data)
            return data
        except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            raise BudgetExhausted("missing or corrupt budget ledger/marker; dispatch denied") from exc

    @staticmethod
    def _validate(data: dict) -> None:
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("unsupported ledger schema")
        if data["batch_id"] != BATCH_ID or not _text(data["ledger_id"]):
            raise ValueError("invalid batch identity")
        if _amount(data["total_budget_cny"]) != TOTAL_TRIAL_BUDGET_CNY:
            raise ValueError("trial budget must remain exactly 5 CNY")
        spent, reserved = _amount(data["spent_cny"]), _amount(data["reserved_cny"])
        if spent + reserved > TOTAL_TRIAL_BUDGET_CNY:
            raise ValueError("ledger exceeds hard cap")
        if type(data["blocked"]) is not bool:
            raise ValueError("invalid blocked flag")
        dispatches = data["dispatches"]
        if type(dispatches) is not int or dispatches < 0:
            raise ValueError("invalid dispatch count")
        active, history = data["active_reservations"], data["settlements"]
        if not isinstance(active, dict) or not isinstance(history, dict) or active.keys() & history.keys():
            raise ValueError("invalid reservation history")
        active_sum = Decimal(0)
        spent_sum = Decimal(0)
        settled_count = 0
        for entries, completed in ((active, False), (history, True)):
            for res_id, entry in entries.items():
                if not _text(res_id) or not isinstance(entry, dict):
                    raise ValueError("invalid reservation entry")
                amount = _amount(entry["amount"])
                if amount > TOTAL_TRIAL_BUDGET_CNY or not _text(entry["sessionId"]) or not _text(entry["model"]):
                    raise ValueError("invalid reservation fields")
                if completed:
                    cost = _amount(entry["actual_cny"])
                    if entry["status"] not in ("settled", "released") or cost > amount:
                        raise ValueError("invalid settlement")
                    if entry["status"] == "released" and cost != 0:
                        raise ValueError("released reservation has cost")
                    spent_sum += cost
                    settled_count += entry["status"] == "settled"
                else:
                    active_sum += amount
        if reserved != active_sum or spent != spent_sum or dispatches != len(active) + settled_count:
            raise ValueError("ledger totals do not match reservation history")

    def _sync_directory(self) -> None:
        fd = os.open(self.file_path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _write_json(self, data: dict) -> None:
        self._validate(data)
        fd, name = tempfile.mkstemp(prefix=self.file_path.name + ".", suffix=".tmp", dir=self.file_path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.file_path)
            self._sync_directory()
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def get_state(self) -> BudgetState:
        with self._locked_file():
            data = self._read_json()
            spent, reserved = _amount(data["spent_cny"]), _amount(data["reserved_cny"])
            return BudgetState(
                batch_id=BATCH_ID,
                total_budget_cny=TOTAL_TRIAL_BUDGET_CNY,
                spent_cny=spent,
                reserved_cny=reserved,
                remaining_cny=Decimal(0) if data["blocked"] else TOTAL_TRIAL_BUDGET_CNY - spent - reserved,
                dispatches=data["dispatches"],
            )

    def reserve(self, amount_cny: Decimal, session_id: str, model: str = "deepseek-flash") -> str:
        """Count and reserve one actual network attempt immediately before send."""
        amount = _amount(amount_cny)
        if not _text(session_id) or not _text(model):
            raise ValueError("session_id and model are required")
        with self._locked_file():
            data = self._read_json()
            reserved, spent = _amount(data["reserved_cny"]), _amount(data["spent_cny"])
            if data["blocked"] or spent + reserved + amount > TOTAL_TRIAL_BUDGET_CNY:
                raise BudgetExhausted("budget exhausted or blocked; dispatch denied")
            res_id = f"res-{secrets.token_hex(16)}"
            data["active_reservations"][res_id] = {
                "amount": str(amount), "sessionId": session_id, "model": model,
            }
            data["reserved_cny"] = str(reserved + amount)
            data["dispatches"] += 1
            self._write_json(data)
            return res_id

    def settle(self, res_id: str, actual_cny: Decimal) -> None:
        """Settle once; exact-cost replay is harmless, all other replay is rejected.

        A cost exceeding its reservation disproves the pre-send bound. Persist
        a blocked latch and keep the entire reservation, requiring reconciliation
        before further dispatch. Never silently release it or underreport spend.
        """
        actual = _amount(actual_cny)
        with self._locked_file():
            data = self._read_json()
            previous = data["settlements"].get(res_id)
            if previous is not None:
                if previous["status"] == "settled" and _amount(previous["actual_cny"]) == actual:
                    return
                raise BudgetExhausted("conflicting settlement")
            entry = data["active_reservations"].get(res_id)
            if entry is None:
                raise BudgetExhausted("unknown reservation")
            amount = _amount(entry["amount"])
            if actual > amount:
                data["blocked"] = True
                self._write_json(data)
                raise BudgetExhausted("actual cost exceeds reservation; batch blocked for reconciliation")
            if data["blocked"]:
                raise BudgetExhausted("batch blocked for reconciliation")
            del data["active_reservations"][res_id]
            data["settlements"][res_id] = {**entry, "status": "settled", "actual_cny": str(actual)}
            data["reserved_cny"] = str(_amount(data["reserved_cny"]) - amount)
            data["spent_cny"] = str(_amount(data["spent_cny"]) + actual)
            self._write_json(data)

    def settle_wire_usage(self, res_id: str, usage: dict) -> bool:
        """Use raw OpenAI usage ONLY after successful HTTP and complete SSE DONE.

        Return False for unknown/malformed usage, retaining the active slot.
        Return True for settlement or identical-cost replay. Ledger corruption,
        unknown IDs, conflicts, and bound violations raise BudgetExhausted.
        """
        try:
            cost = _wire_cost(usage)
        except (ValueError, KeyError, TypeError, InvalidOperation):
            self.settle_unknown_or_failed(res_id)
            return False
        self.settle(res_id, cost)
        return True

    def settle_unknown_or_failed(self, res_id: str) -> None:
        """Retain conservative in-flight occupancy; do not invent actual spend."""
        with self._locked_file():
            data = self._read_json()
            if res_id not in data["active_reservations"] and res_id not in data["settlements"]:
                raise BudgetExhausted("unknown reservation")

    def release_not_sent(self, res_id: str, *, proven_not_sent: bool = False) -> None:
        """Undo only a request proven never sent; never use after fetch/abort."""
        if proven_not_sent is not True:
            raise ValueError("explicit proof of no network send required")
        with self._locked_file():
            data = self._read_json()
            previous = data["settlements"].get(res_id)
            if previous is not None:
                if previous["status"] == "released":
                    return
                raise BudgetExhausted("cannot release settled dispatch")
            entry = data["active_reservations"].get(res_id)
            if entry is None or data["blocked"]:
                raise BudgetExhausted("unknown reservation or blocked batch")
            del data["active_reservations"][res_id]
            data["settlements"][res_id] = {**entry, "status": "released", "actual_cny": "0"}
            data["reserved_cny"] = str(_amount(data["reserved_cny"]) - _amount(entry["amount"]))
            data["dispatches"] -= 1
            self._write_json(data)
