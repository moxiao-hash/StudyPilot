"""Tests for /agent/v1/pairing endpoints and pairing-authenticated official access."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.runtime.local_pairing import b64url_encode, b64url_decode, build_aad
from app.runtime.trial_budget import TrialBudgetManager
from tests.fakes import FakeControlWorker

ORIGIN = "http://localhost:5173"
HOST = "testserver"
OWNER = "test-owner"
KEY = "sk-fake-pairing-test-0123456789"


def generate_client():
    priv = ec.generate_private_key(ec.SECP256R1())
    raw_pub = priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    nonce = os.urandom(32)
    return priv, b64url_encode(raw_pub), b64url_encode(nonce), nonce


def create_pairing_app(tmp_path, pairing_enabled=True, **extra_trial):
    budget = TrialBudgetManager(tmp_path / "budget.json", bootstrap=True)
    trial_cfg = {
        "enabled": True,
        "owner": OWNER,
        "allowed_origins": [ORIGIN],
        "allowed_hosts": [HOST],
        **extra_trial,
    }
    return create_app(
        state_dir=tmp_path / "state",
        worker_factory=FakeControlWorker,
        official_trial=trial_cfg,
        official_test_client_hosts=("testclient",),
        trial_budget_manager=budget,
        official_only=True,
        pairing_enabled=pairing_enabled,
    )


def test_pairing_disabled_returns_404(tmp_path):
    app = create_pairing_app(tmp_path, pairing_enabled=False, access_token="fake-static-token-0123456789abcdef")
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        _, pub, nonce, _ = generate_client()
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce})
        assert r.status_code == 404


def test_pairing_start_enforces_origin_host_and_loopback(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app) as client:
        _, pub, nonce, _ = generate_client()
        # Missing origin
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce}, headers={"Host": HOST})
        assert r.status_code == 403

        # Wrong origin
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce}, headers={"Origin": "http://evil.com", "Host": HOST})
        assert r.status_code == 403

        # Wrong host
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce}, headers={"Origin": ORIGIN, "Host": "evil.com"})
        assert r.status_code == 403


def test_pairing_start_rejects_unknown_fields_and_owner_tampering(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        _, pub, nonce, _ = generate_client()
        # Extra owner field
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce, "owner": "victim"})
        assert r.status_code == 400

        # Extra unknown field
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce, "token": "secret"})
        assert r.status_code == 400

        # Missing nonce
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub})
        assert r.status_code == 400


def test_pairing_start_rate_limit(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        # First 5 calls (rejecting each to clear pending)
        for i in range(5):
            _, pub, nonce, _ = generate_client()
            r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce})
            assert r.status_code == 200, r.text
            app.state.local_pairing.reject(r.json()["compareCode"])
        # 6th call within same minute must be rate limited (429)
        _, pub, nonce, _ = generate_client()
        r = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce})
        assert r.status_code == 429


def test_full_pairing_flow_approval_one_retrieval_and_bound_bearer(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        client_priv, client_pub, client_nonce, raw_nonce = generate_client()

        # 1. Start pairing
        r_start = client.post("/agent/v1/pairing/start", json={"publicKey": client_pub, "nonce": client_nonce})
        assert r_start.status_code == 200
        assert r_start.headers.get("cache-control") == "no-store"
        start_data = r_start.json()
        assert start_data["version"] == "studypilot-local-pairing-v1"
        assert start_data["owner"] == OWNER
        assert start_data["origin"] == ORIGIN
        assert start_data["host"] == HOST
        pair_id = start_data["pairId"]
        compare_code = start_data["compareCode"]
        server_pub = start_data["serverPublicKey"]

        # Derive shared keys on client side
        server_pub_bytes = b64url_decode(server_pub)
        server_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_pub_bytes)
        shared_secret = client_priv.exchange(ec.ECDH(), server_ec_pub)
        aad = build_aad(
            start_data["version"], start_data["instanceId"], pair_id,
            client_pub, server_pub, client_nonce, ORIGIN, HOST, OWNER
        )
        hkdf = HKDF(hashes.SHA256(), 64, raw_nonce, aad)
        derived = hkdf.derive(shared_secret)
        aes_key, hmac_key = derived[:32], derived[32:64]

        # 2. Poll while pending
        proof_1 = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", pair_id, 1], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll1 = client.post("/agent/v1/pairing/poll", json={"pairId": pair_id, "counter": 1, "proof": proof_1})
        assert r_poll1.status_code == 200
        assert r_poll1.headers.get("cache-control") == "no-store"
        assert r_poll1.json() == {"status": "pending"}

        # Counter strictly increasing check
        r_poll_replay = client.post("/agent/v1/pairing/poll", json={"pairId": pair_id, "counter": 1, "proof": proof_1})
        assert r_poll_replay.status_code == 400

        # Wrong proof signature check
        r_poll_badproof = client.post("/agent/v1/pairing/poll", json={"pairId": pair_id, "counter": 2, "proof": "badproof"})
        assert r_poll_badproof.status_code == 403

        # 3. Approve via stdio / local_pairing manager
        assert app.state.local_pairing.approve(compare_code) is True

        # 4. Poll after approval -> retrieves encrypted credential
        proof_2 = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", pair_id, 2], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll2 = client.post("/agent/v1/pairing/poll", json={"pairId": pair_id, "counter": 2, "proof": proof_2})
        assert r_poll2.status_code == 200
        poll_approved = r_poll2.json()
        assert poll_approved["status"] == "approved"
        assert "iv" in poll_approved
        assert "ciphertext" in poll_approved

        # 5. ONE RETRIEVAL: 2nd poll with strictly increasing counter fails
        proof_3 = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", pair_id, 3], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll3 = client.post("/agent/v1/pairing/poll", json={"pairId": pair_id, "counter": 3, "proof": proof_3})
        assert r_poll3.status_code == 404

        # 6. Decrypt ciphertext with AES-256-GCM + AAD
        iv = b64url_decode(poll_approved["iv"])
        ct = b64url_decode(poll_approved["ciphertext"])
        aesgcm = AESGCM(aes_key)
        plaintext_bytes = aesgcm.decrypt(iv, ct, aad)
        cred = json.loads(plaintext_bytes.decode("utf-8"))
        assert cred["owner"] == OWNER
        assert cred["origin"] == ORIGIN
        assert cred["host"] == HOST
        token = cred["token"]
        assert len(token) >= 32

        # 7. Static token is NOT accepted in paired mode
        r_static = client.get("/agent/v1/settings/key", headers={"Authorization": "Bearer static-token-123456789012345678901234567890"})
        assert r_static.status_code == 401

        # 8. Pair bearer token is accepted
        r_key = client.get("/agent/v1/settings/key", headers={"Authorization": f"Bearer {token}"})
        assert r_key.status_code == 200
        assert r_key.json()["owner"] == OWNER
        assert r_key.json()["configured"] is False

        # Configure API key using pair bearer token
        r_setkey = client.post("/agent/v1/settings/key", json={"key": KEY}, headers={"Authorization": f"Bearer {token}"})
        assert r_setkey.status_code == 200

        # Check key configured
        r_key2 = client.get("/agent/v1/settings/key", headers={"Authorization": f"Bearer {token}"})
        assert r_key2.json()["configured"] is True


def test_logout_and_clear_key_revoke_and_allow_new_pairing(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        # Pair 1
        client_priv, client_pub, client_nonce, raw_nonce = generate_client()
        r_start = client.post("/agent/v1/pairing/start", json={"publicKey": client_pub, "nonce": client_nonce})
        pdata = r_start.json()
        app.state.local_pairing.approve(pdata["compareCode"])

        # Derive keys and retrieve token
        server_pub_bytes = b64url_decode(pdata["serverPublicKey"])
        server_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_pub_bytes)
        shared_secret = client_priv.exchange(ec.ECDH(), server_ec_pub)
        aad = build_aad(pdata["version"], pdata["instanceId"], pdata["pairId"], client_pub, pdata["serverPublicKey"], client_nonce, ORIGIN, HOST, OWNER)
        hkdf = HKDF(hashes.SHA256(), 64, raw_nonce, aad)
        derived1 = hkdf.derive(shared_secret)
        aes_key, hmac_key = derived1[:32], derived1[32:64]
        proof = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", pdata["pairId"], 1], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll = client.post("/agent/v1/pairing/poll", json={"pairId": pdata["pairId"], "counter": 1, "proof": proof})
        cred_bytes = AESGCM(aes_key).decrypt(b64url_decode(r_poll.json()["iv"]), b64url_decode(r_poll.json()["ciphertext"]), aad)
        token1 = json.loads(cred_bytes.decode("utf-8"))["token"]

        # Call logout
        r_logout = client.post("/agent/v1/settings/logout", json={}, headers={"Authorization": f"Bearer {token1}"})
        assert r_logout.status_code == 200

        # token1 is now revoked
        r_check_revoked = client.get("/agent/v1/settings/key", headers={"Authorization": f"Bearer {token1}"})
        assert r_check_revoked.status_code == 401

        # NEW PAIRING ON SAME INSTANCE MUST WORK AND SUCCEED (no permanent lockout flag)
        client_priv2, client_pub2, client_nonce2, raw_nonce2 = generate_client()
        r_start2 = client.post("/agent/v1/pairing/start", json={"publicKey": client_pub2, "nonce": client_nonce2})
        assert r_start2.status_code == 200
        pdata2 = r_start2.json()
        assert app.state.local_pairing.approve(pdata2["compareCode"]) is True

        # Complete second pairing
        s2_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(pdata2["serverPublicKey"]))
        shared2 = client_priv2.exchange(ec.ECDH(), s2_pub)
        aad2 = build_aad(pdata2["version"], pdata2["instanceId"], pdata2["pairId"], client_pub2, pdata2["serverPublicKey"], client_nonce2, ORIGIN, HOST, OWNER)
        hkdf2 = HKDF(hashes.SHA256(), 64, raw_nonce2, aad2).derive(shared2)
        aes2, hmac2 = hkdf2[:32], hkdf2[32:64]
        proof2 = b64url_encode(hmac.new(hmac2, json.dumps(["poll", pdata2["pairId"], 1], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll2 = client.post("/agent/v1/pairing/poll", json={"pairId": pdata2["pairId"], "counter": 1, "proof": proof2})
        assert r_poll2.status_code == 200
        token2 = json.loads(AESGCM(aes2).decrypt(b64url_decode(r_poll2.json()["iv"]), b64url_decode(r_poll2.json()["ciphertext"]), aad2).decode("utf-8"))["token"]

        # New token works!
        r_key_new = client.get("/agent/v1/settings/key", headers={"Authorization": f"Bearer {token2}"})
        assert r_key_new.status_code == 200


def test_python_server_pairs_with_node_webcrypto_cli(tmp_path):
    import os
    import socket
    import subprocess
    import threading
    import time
    import uvicorn

    default_cli = Path(__file__).resolve().parents[3] / "web" / "tests" / "floating-agent" / "fixtures" / "dist" / "pairingProbeCli.mjs"
    cli_path = Path(os.environ.get("STUDYPILOT_PAIRING_PROBE_CLI", str(default_cli)))
    assert cli_path.exists(), f"missing probe CLI at {cli_path}"

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    host_str = f"127.0.0.1:{port}"
    app = create_pairing_app(
        tmp_path,
        pairing_enabled=True,
        allowed_origins=[ORIGIN],
        allowed_hosts=[host_str],
    )

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()

    deadline = time.time() + 5
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "uvicorn server did not start in time"

    proc = subprocess.Popen(
        ["node", str(cli_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=dict(os.environ, PAIRING_TEST_ORIGIN=ORIGIN),
    )

    try:
        base_url = f"http://127.0.0.1:{port}/agent/v1"
        proc.stdin.write(json.dumps({"cmd": "start", "baseUrl": base_url, "origin": ORIGIN}) + "\n")
        proc.stdin.flush()

        line1 = proc.stdout.readline()
        assert line1, f"Node CLI exited early: {proc.stderr.read()}"
        out1 = json.loads(line1)
        assert out1.get("ok") is True, f"start failed: {out1}"
        assert out1["status"] == "pending"
        assert out1["owner"] == OWNER
        assert out1["origin"] == ORIGIN
        compare_code = out1["compareCode"]
        assert len(compare_code) == 9  # XXXX-XXXX

        assert app.state.local_pairing.approve(compare_code) is True

        proc.stdin.write(json.dumps({"cmd": "poll"}) + "\n")
        proc.stdin.flush()

        line2 = proc.stdout.readline()
        assert line2, "Node CLI did not respond to poll"
        out2 = json.loads(line2)
        assert out2["ok"] is True
        assert out2["status"] == "approved"
        assert out2["hasTrialAuthorization"] is True

        proc.stdin.write(json.dumps({"cmd": "check-auth"}) + "\n")
        proc.stdin.flush()

        line3 = proc.stdout.readline()
        assert line3, "Node CLI did not respond to check-auth"
        out3 = json.loads(line3)
        assert out3["ok"] is True
        assert out3["hasTrialAuthorization"] is True

    finally:
        try:
            proc.stdin.write(json.dumps({"cmd": "exit"}) + "\n")
            proc.stdin.flush()
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            pass
        server.should_exit = True
        t.join(timeout=3)


def test_approved_unclaimed_session_expires_and_swept(tmp_path):
    import time
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        _, pub, nonce, _ = generate_client()
        r_start = client.post("/agent/v1/pairing/start", json={"publicKey": pub, "nonce": nonce})
        assert r_start.status_code == 200
        pdata = r_start.json()
        pair_id = pdata["pairId"]
        compare_code = pdata["compareCode"]

        # Approve
        assert app.state.local_pairing.approve(compare_code) is True

        # Simulate time passing beyond pending_ttl_seconds (120s)
        manager = app.state.local_pairing
        future_time = time.time() + 200
        with manager._lock:
            manager._sweep_locked(future_time)
            pair = manager._pairings[pair_id]
            assert pair.status == "expired"

        # After 400s, session should be completely swept
        with manager._lock:
            manager._sweep_locked(time.time() + 400)
            assert pair_id not in manager._pairings


def test_sse_stream_terminates_on_paired_bearer_revocation(tmp_path):
    app = create_pairing_app(tmp_path)
    with TestClient(app, headers={"Origin": ORIGIN, "Host": HOST}) as client:
        client_priv, client_pub, client_nonce, raw_nonce = generate_client()
        r_start = client.post("/agent/v1/pairing/start", json={"publicKey": client_pub, "nonce": client_nonce})
        pdata = r_start.json()
        app.state.local_pairing.approve(pdata["compareCode"])

        s_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(pdata["serverPublicKey"]))
        shared = client_priv.exchange(ec.ECDH(), s_pub)
        aad = build_aad(pdata["version"], pdata["instanceId"], pdata["pairId"], client_pub, pdata["serverPublicKey"], client_nonce, ORIGIN, HOST, OWNER)
        derived = HKDF(hashes.SHA256(), 64, raw_nonce, aad).derive(shared)
        aes_key, hmac_key = derived[:32], derived[32:64]
        proof = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", pdata["pairId"], 1], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
        r_poll = client.post("/agent/v1/pairing/poll", json={"pairId": pdata["pairId"], "counter": 1, "proof": proof})
        token = json.loads(AESGCM(aes_key).decrypt(b64url_decode(r_poll.json()["iv"]), b64url_decode(r_poll.json()["ciphertext"]), aad).decode("utf-8"))["token"]

        client.post("/agent/v1/settings/key", json={"key": KEY}, headers={"Authorization": f"Bearer {token}"})
        r_sess = client.post("/agent/v1/sessions", json={"mode": "deepseek-official"}, headers={"Authorization": f"Bearer {token}"})
        assert r_sess.status_code == 200
        sid = r_sess.json()["session"]["sessionId"]

        with client.stream("GET", f"/agent/v1/sessions/{sid}/events?subscribeFrom=0", headers={"Authorization": f"Bearer {token}"}) as stream:
            lines = []
            it = iter(stream.iter_lines())
            lines.append(next(it))
            app.state.local_pairing.revoke_all()
            for line in it:
                lines.append(line)
            assert any(": connected" in l for l in lines)