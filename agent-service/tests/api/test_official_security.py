"""R-O3/R-O4 actual API authorization regressions; fake credentials only."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.runtime.trial_budget import TrialBudgetManager
from tests.fakes import FakeControlWorker

TOKEN = "fake-local-control-token-0123456789abcdef"
ORIGIN = "http://localhost:5173"
KEY = "sk-fake-security-test-0123456789"
OWNER = "fixed-dev-owner"


def trial_config(**overrides):
    return {
        "enabled": True,
        "owner": OWNER,
        "access_token": TOKEN,
        "allowed_origins": [ORIGIN],
        "allowed_hosts": ["testserver"],
        **overrides,
    }


@pytest.fixture
def secured(tmp_path):
    budget = TrialBudgetManager(tmp_path / "budget.json", bootstrap=True)
    app = create_app(
        state_dir=tmp_path / "state",
        worker_factory=FakeControlWorker,
        official_trial=trial_config(),
        official_test_client_hosts=("testclient",),
        trial_budget_manager=budget,
    )
    with TestClient(app, headers={"Origin": ORIGIN, "Authorization": f"Bearer {TOKEN}"}) as client:
        yield client


def configure(client):
    r = client.post("/agent/v1/settings/key", json={"key": KEY})
    assert r.status_code == 200, r.text


def create_official(client):
    configure(client)
    r = client.post("/agent/v1/sessions", json={"mode": "deepseek-official"})
    assert r.status_code == 200, r.text
    return r.json()["session"]["sessionId"]


def test_disabled_service_denies_anonymous_key_write(tmp_path):
    app = create_app(state_dir=tmp_path)
    with TestClient(app) as client:
        r = client.post("/agent/v1/settings/key", json={"owner": "fake-victim", "key": KEY})
        assert r.status_code == 403
        assert not app.state.secret_store.get_key("fake-victim")


@pytest.mark.parametrize("method,path", [("get", "/settings/key"), ("post", "/settings/key"), ("delete", "/settings/key"), ("post", "/settings/key/clear"), ("post", "/settings/logout")])
def test_every_settings_operation_requires_token(secured, method, path):
    configure(secured)
    kwargs = {"headers": {"Authorization": "Bearer incorrect"}}
    if method == "post":
        kwargs["json"] = {"key": KEY}
    r = getattr(secured, method)("/agent/v1" + path, **kwargs)
    assert r.status_code == 401
    assert secured.app.state.secret_store.get_key(OWNER) == KEY


@pytest.mark.parametrize("headers", [
    {"Origin": "http://localhost:9999"}, {"Origin": "https://localhost:5173"},
    {"Origin": "http://127.0.0.1:5173"}, {"Origin": "null"}, {"Origin": ""},
    {"Origin": "http://localhost:5173/"}, {"Origin": "http://localhost:5173.evil"},
    {"Host": "testserver:99"}, {"Host": "evil.invalid"}, {"Host": ""},
])
def test_exact_origin_and_host_fail_without_mutation(secured, headers):
    configure(secured)
    r = secured.delete("/agent/v1/settings/key", headers=headers)
    assert r.status_code == 403
    assert secured.app.state.secret_store.get_key(OWNER) == KEY


def test_missing_origin_is_denied(secured):
    secured.headers.pop("origin")
    assert secured.get("/agent/v1/settings/key").status_code == 403


@pytest.mark.parametrize("method,path,body", [
    ("get", "/settings/key?owner=victim", None),
    ("post", "/settings/key", {"owner": "victim", "key": KEY}),
    ("post", "/settings/key/clear", {"owner": "victim"}),
    ("post", "/sessions", {"mode": "deepseek-official", "requester": {"owner": "victim"}}),
    ("post", "/sessions", {"mode": "deepseek-official", "identity": {"subjectRef": "victim"}}),
])
def test_caller_cannot_select_another_owner(secured, method, path, body):
    configure(secured)
    kwargs = {"json": body} if body is not None else {}
    r = getattr(secured, method)("/agent/v1" + path, **kwargs)
    assert r.status_code == 403, r.text
    assert secured.app.state.secret_store.get_key(OWNER) == KEY
    assert not secured.app.state.secret_store.get_key("victim")


@pytest.mark.parametrize("operation", ["resume", "prompt", "stop", "close", "snapshot", "events/range", "events"])
def test_all_official_session_operations_require_authentication(secured, operation):
    sid = create_official(secured)
    root = f"/agent/v1/sessions/{sid}/{operation}"
    headers = {"Authorization": ""}
    if operation in ("snapshot", "events/range", "events"):
        r = secured.get(root, headers=headers)
    else:
        r = secured.post(root, headers=headers, json={"prompt": {"messageId": "m1", "content": "synthetic"}})
    assert r.status_code == 401
    assert secured.app.state.manager.get(sid).owner == OWNER


def test_prompt_and_resume_reject_other_owner_even_with_token(secured):
    sid = create_official(secured)
    for op in ("prompt", "resume"):
        r = secured.post(f"/agent/v1/sessions/{sid}/{op}", json={"owner": "victim", "prompt": {"messageId": "m1", "content": "synthetic"}})
        assert r.status_code == 403


def test_revoke_kills_worker_and_blocks_prompt_and_resume(secured):
    sid = create_official(secured)
    worker = secured.app.state.workers[sid]
    assert secured.delete("/agent/v1/settings/key").status_code == 200
    assert not worker.is_alive()
    for op in ("prompt", "resume"):
        r = secured.post(f"/agent/v1/sessions/{sid}/{op}", json={"prompt": {"messageId": "m1", "content": "synthetic"}})
        assert r.status_code == 401
    assert sid not in secured.app.state.workers


def test_logout_revokes_authorization_and_key(secured):
    sid = create_official(secured)
    worker = secured.app.state.workers[sid]
    assert secured.post("/agent/v1/settings/logout", json={}).status_code == 200
    assert not worker.is_alive()
    assert secured.get("/agent/v1/settings/key").status_code == 401
    assert secured.post("/agent/v1/settings/key", json={"key": KEY}).status_code == 401


def test_ipv6_exact_authorities_and_no_production_testserver_exception(tmp_path):
    app = create_app(state_dir=tmp_path, trial_budget_manager=TrialBudgetManager(tmp_path / "budget.json", bootstrap=True), official_trial=trial_config(allowed_origins=["http://[::1]:5173"], allowed_hosts=["[::1]:18100"]))
    headers = {"Origin": "http://[::1]:5173", "Authorization": f"Bearer {TOKEN}"}
    with TestClient(app, base_url="http://[::1]:18100", client=("::1", 50000), headers=headers) as client:
        assert client.post("/agent/v1/settings/key", json={"key": KEY}).status_code == 200
        assert client.get("/agent/v1/settings/key", headers={"Origin": "http://[::1]:9999"}).status_code == 403
        assert client.get("/agent/v1/settings/key", headers={"Host": "[::1]:18101"}).status_code == 403
        assert client.get("/agent/v1/settings/key", headers={"Host": "testserver"}).status_code == 403
    with TestClient(app, base_url="http://[::1]:18100", headers=headers) as client:
        assert client.get("/agent/v1/settings/key").status_code == 403
