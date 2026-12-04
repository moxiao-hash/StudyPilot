"""Production launcher for StudyPilot Agent Service (FastAPI + DSH Harness)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
DEPLOY_ROOT = SERVICE_ROOT.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

import uvicorn
from app.api.main import create_app
from app.integration.business_client import JavaBusinessClient
from app.runtime.business_binding import BusinessBindingManager
from app.runtime.trial_budget import TrialBudgetManager


def _csv_tuple(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def main() -> None:
    runtime_dir = Path(os.environ.get("AGENT_RUNTIME_DIR") or (DEPLOY_ROOT / "runtime" / "agent"))
    runtime_dir.mkdir(parents=True, exist_ok=True)

    harness_root = os.environ.get("HARNESS_ROOT") or str(DEPLOY_ROOT / "dsh" / "deepseek-harness")
    plugin_worktree = os.environ.get("PLUGIN_WORKTREE") or str(DEPLOY_ROOT / "dsh" / "studypilot-plugin")
    java_base_url = os.environ.get("JAVA_BACKEND_BASE_URL") or "http://127.0.0.1:18081"

    allowed_origins = _csv_tuple(
        os.environ.get("AGENT_ALLOWED_ORIGINS")
        or os.environ.get("CORS_ALLOWED_ORIGINS")
        or "http://127.0.0.1:8101,http://localhost:8101"
    )
    allowed_hosts = _csv_tuple(
        os.environ.get("AGENT_ALLOWED_HOSTS")
        or "127.0.0.1:18100,localhost:18100,127.0.0.1,localhost"
    )

    os.environ.setdefault("STUDYPILOT_AGENT_ATTACHMENTS_DIR", str(runtime_dir / "attachments"))

    business_client = JavaBusinessClient(base_url=java_base_url, _allow_test_port=True)
    binding_manager = BusinessBindingManager(client=business_client)
    ledger_path = runtime_dir / "official-live-ledger.json"
    budget_manager = TrialBudgetManager(file_path=ledger_path, bootstrap=not ledger_path.exists())

    require_business_auth = (
        os.environ.get("AGENT_REQUIRE_BUSINESS_AUTH", "1").strip().lower()
        not in ("0", "false", "no")
    )

    app = create_app(
        state_dir=runtime_dir / "agent-state",
        integration={
            "runtime_root": str(runtime_dir / "runtime-root"),
            "harness_root": harness_root,
            "plugin_worktree": plugin_worktree,
            "mock_requests": "",
        },
        official_trial={
            "enabled": True,
            "owner": os.environ.get("AGENT_OWNER") or "studypilot-prod-owner",
            "allowed_origins": allowed_origins,
            "allowed_hosts": allowed_hosts,
        },
        trial_budget_manager=budget_manager,
        official_only=True,
        pairing_enabled=False,
        local_direct_enabled=True,
        business_client=business_client,
        business_binding_manager=binding_manager,
        task_action_fixture=False,
        official_task_preview=True,
        require_business_auth=require_business_auth,
        worker_limit=16,
        per_owner_worker_limit=4,
        idle_seconds=600,
        admission_wait_seconds=2.0,
        backpressure_429=True,
    )

    host = os.environ.get("AGENT_HOST") or "127.0.0.1"
    port = int(os.environ.get("AGENT_PORT") or "18100")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
