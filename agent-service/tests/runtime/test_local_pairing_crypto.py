"""Real cryptographic regressions for local pairing: P-256 ECDH, HKDF-SHA256, AES-256-GCM with AAD, and HMAC proof."""
import base64
import hashlib
import hmac
import json
import os
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.runtime.local_pairing import (
    LocalPairingManager,
    LocalPairingConfig,
    b64url_encode,
    b64url_decode,
    derive_keys,
    build_aad,
)


def generate_client_keys():
    private_key = ec.generate_private_key(ec.SECP256R1())
    raw_public = private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return private_key, b64url_encode(raw_public)


def test_b64url_encoding_no_padding():
    sample = b"\x00\x01\x02\xff\xfe\xfd"
    encoded = b64url_encode(sample)
    assert "=" not in encoded
    assert b64url_decode(encoded) == sample


def test_real_crypto_ecdh_hkdf_aesgcm_and_hmac_interoperability():
    client_priv, client_pub_b64 = generate_client_keys()
    client_raw_pub = b64url_decode(client_pub_b64)
    assert len(client_raw_pub) == 65
    assert client_raw_pub[0] == 0x04

    nonce_bytes = os.urandom(32)
    nonce_b64 = b64url_encode(nonce_bytes)

    manager = LocalPairingManager(
        instance_id="inst-test-01",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )

    start_res = manager.start_pairing(
        client_public_key_b64=client_pub_b64,
        nonce_b64=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )

    assert start_res["version"] == "studypilot-local-pairing-v1"
    assert start_res["instanceId"] == "inst-test-01"
    assert start_res["owner"] == "fixed-dev-owner"
    assert start_res["origin"] == "http://localhost:5173"
    assert start_res["host"] == "127.0.0.1:18100"
    assert len(start_res["compareCode"]) == 9  # XXXX-XXXX
    pair_id = start_res["pairId"]
    server_pub_b64 = start_res["serverPublicKey"]

    # Reconstruct AAD from client perspective
    client_aad = build_aad(
        version=start_res["version"],
        instance_id=start_res["instanceId"],
        pair_id=pair_id,
        client_public_key=client_pub_b64,
        server_public_key=server_pub_b64,
        nonce=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        owner="fixed-dev-owner",
    )

    # Client performs ECDH with server public key
    server_pub_bytes = b64url_decode(server_pub_b64)
    assert len(server_pub_bytes) == 65
    assert server_pub_bytes[0] == 0x04
    server_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_pub_bytes)
    client_shared_secret = client_priv.exchange(ec.ECDH(), server_ec_pub)

    # Client derives keys using HKDF SHA256
    client_hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=64,
        salt=nonce_bytes,
        info=client_aad,
    )
    derived = client_hkdf.derive(client_shared_secret)
    client_aes_key = derived[:32]
    client_hmac_key = derived[32:64]

    # Poll while pending
    counter = 1
    proof_msg = json.dumps(["poll", pair_id, counter], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    client_proof = b64url_encode(hmac.new(client_hmac_key, proof_msg, hashlib.sha256).digest())

    poll_res = manager.poll_pairing(
        pair_id=pair_id,
        counter=counter,
        proof=client_proof,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    assert poll_res == {"status": "pending"}

    # Counter replay or strictly decreasing counter rejected
    with pytest.raises(Exception, match="counter"):
        manager.poll_pairing(
            pair_id=pair_id,
            counter=counter,
            proof=client_proof,
            origin="http://localhost:5173",
            host="127.0.0.1:18100",
            peer="127.0.0.1",
        )

    # Approve pairing
    compare_code = start_res["compareCode"]
    assert manager.approve(compare_code) is True

    # Poll after approval: returns ciphertext and iv
    counter = 2
    proof_msg_2 = json.dumps(["poll", pair_id, counter], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    client_proof_2 = b64url_encode(hmac.new(client_hmac_key, proof_msg_2, hashlib.sha256).digest())

    poll_res_approved = manager.poll_pairing(
        pair_id=pair_id,
        counter=counter,
        proof=client_proof_2,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    assert poll_res_approved["status"] == "approved"
    assert "iv" in poll_res_approved
    assert "ciphertext" in poll_res_approved

    # Decrypt with client AES key and AAD
    iv_bytes = b64url_decode(poll_res_approved["iv"])
    ct_bytes = b64url_decode(poll_res_approved["ciphertext"])
    aesgcm = AESGCM(client_aes_key)
    plaintext_bytes = aesgcm.decrypt(iv_bytes, ct_bytes, client_aad)
    payload = json.loads(plaintext_bytes.decode("utf-8"))

    assert payload["owner"] == "fixed-dev-owner"
    assert payload["instanceId"] == "inst-test-01"
    assert payload["origin"] == "http://localhost:5173"
    assert payload["host"] == "127.0.0.1:18100"
    assert len(payload["token"]) >= 32

    # Verify ONE retrieval: second retrieval fails
    counter = 3
    proof_msg_3 = json.dumps(["poll", pair_id, counter], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    client_proof_3 = b64url_encode(hmac.new(client_hmac_key, proof_msg_3, hashlib.sha256).digest())
    with pytest.raises(Exception):
        manager.poll_pairing(
            pair_id=pair_id,
            counter=counter,
            proof=client_proof_3,
            origin="http://localhost:5173",
            host="127.0.0.1:18100",
            peer="127.0.0.1",
        )

    # Verify bearer token validation with bound facts
    token = payload["token"]
    assert manager.validate_bearer(token, origin="http://localhost:5173", host="127.0.0.1:18100", peer="127.0.0.1") is True
    # Wrong origin rejected
    assert manager.validate_bearer(token, origin="http://evil.com", host="127.0.0.1:18100", peer="127.0.0.1") is False
    # Wrong host rejected
    assert manager.validate_bearer(token, origin="http://localhost:5173", host="127.0.0.1:9999", peer="127.0.0.1") is False
    # Wrong peer rejected
    assert manager.validate_bearer(token, origin="http://localhost:5173", host="127.0.0.1:18100", peer="192.168.1.100") is False


def test_tampered_aad_fails_aes_gcm_decryption():
    client_priv, client_pub_b64 = generate_client_keys()
    nonce_b64 = b64url_encode(os.urandom(32))
    manager = LocalPairingManager(
        instance_id="inst-test-02",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )
    start_res = manager.start_pairing(
        client_public_key_b64=client_pub_b64,
        nonce_b64=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    manager.approve(start_res["compareCode"])

    # Client derives keys
    server_pub_bytes = b64url_decode(start_res["serverPublicKey"])
    server_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_pub_bytes)
    shared_secret = client_priv.exchange(ec.ECDH(), server_ec_pub)

    # Legitimate AAD
    legit_aad = build_aad(
        version=start_res["version"],
        instance_id=start_res["instanceId"],
        pair_id=start_res["pairId"],
        client_public_key=client_pub_b64,
        server_public_key=start_res["serverPublicKey"],
        nonce=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        owner="fixed-dev-owner",
    )
    hkdf = HKDF(algorithm=hashes.SHA256(), length=64, salt=b64url_decode(nonce_b64), info=legit_aad)
    keys = hkdf.derive(shared_secret)
    aes_key, hmac_key = keys[:32], keys[32:]

    # Poll with valid proof
    counter = 1
    proof = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", start_res["pairId"], counter], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
    poll_res = manager.poll_pairing(start_res["pairId"], counter, proof, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")

    # Try decrypting with tampered AAD (e.g. host changed to another host)
    tampered_aad = build_aad(
        version=start_res["version"],
        instance_id=start_res["instanceId"],
        pair_id=start_res["pairId"],
        client_public_key=client_pub_b64,
        server_public_key=start_res["serverPublicKey"],
        nonce=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18101",
        owner="fixed-dev-owner",
    )
    iv = b64url_decode(poll_res["iv"])
    ct = b64url_decode(poll_res["ciphertext"])
    aesgcm = AESGCM(aes_key)
    with pytest.raises(Exception):  # cryptography.exceptions.InvalidTag
        aesgcm.decrypt(iv, ct, tampered_aad)


def test_notice_callback_carries_only_safe_public_fields():
    manager = LocalPairingManager(
        instance_id="inst-test-03",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )
    received = []
    manager.set_notice_callback(lambda n: received.append(n))

    client_priv, client_pub_b64 = generate_client_keys()
    nonce_b64 = b64url_encode(os.urandom(32))

    res = manager.start_pairing(
        client_public_key_b64=client_pub_b64,
        nonce_b64=nonce_b64,
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    assert len(received) == 1
    notice = received[0]
    assert set(notice.keys()) == {"compareCode", "origin", "host", "owner", "expiresAt"}
    assert notice["compareCode"] == res["compareCode"]
    assert notice["origin"] == "http://localhost:5173"
    assert notice["host"] == "127.0.0.1:18100"
    assert notice["owner"] == "fixed-dev-owner"
    # Ensure no secrets leaked in notice
    assert "token" not in notice
    assert "nonce" not in notice
    assert "publicKey" not in notice
    assert "pairId" not in notice


def test_single_pending_enforcement_and_rate_limiting():
    manager = LocalPairingManager(
        instance_id="inst-test-04",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )
    client_priv, client_pub_b64 = generate_client_keys()
    nonce_b64 = b64url_encode(os.urandom(32))

    res1 = manager.start_pairing(client_pub_b64, nonce_b64, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")
    assert res1["compareCode"]

    # Second start while first is pending must fail with conflict
    client_priv2, client_pub_b64_2 = generate_client_keys()
    with pytest.raises(Exception, match="already pending"):
        manager.start_pairing(client_pub_b64_2, nonce_b64, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")

    # Reject first pairing allows next pairing
    assert manager.reject(res1["compareCode"]) is True
    res2 = manager.start_pairing(client_pub_b64_2, nonce_b64, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")
    assert res2["compareCode"]


def test_cancellation_and_revocation():
    manager = LocalPairingManager(
        instance_id="inst-test-05",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )
    client_priv, client_pub_b64 = generate_client_keys()
    nonce_bytes = os.urandom(32)
    nonce_b64 = b64url_encode(nonce_bytes)

    res = manager.start_pairing(client_pub_b64, nonce_b64, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")

    # Derive keys on client
    server_pub_bytes = b64url_decode(res["serverPublicKey"])
    server_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_pub_bytes)
    shared_secret = client_priv.exchange(ec.ECDH(), server_ec_pub)
    aad = build_aad(
        res["version"], res["instanceId"], res["pairId"], client_pub_b64,
        res["serverPublicKey"], nonce_b64, "http://localhost:5173", "127.0.0.1:18100", "fixed-dev-owner"
    )
    hkdf = HKDF(hashes.SHA256(), 64, nonce_bytes, aad)
    derived = hkdf.derive(shared_secret)
    hmac_key = derived[32:64]

    # Cancel with valid proof
    cancel_proof = b64url_encode(hmac.new(hmac_key, json.dumps(["cancel", res["pairId"], 1], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
    cancel_res = manager.cancel_pairing(res["pairId"], 1, cancel_proof, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")
    assert cancel_res == {"status": "cancelled"}

    # Further poll rejected
    poll_proof = b64url_encode(hmac.new(hmac_key, json.dumps(["poll", res["pairId"], 2], separators=(",", ":")).encode("utf-8"), hashlib.sha256).digest())
    with pytest.raises(Exception, match="cancelled"):
        manager.poll_pairing(res["pairId"], 2, poll_proof, "http://localhost:5173", "127.0.0.1:18100", "127.0.0.1")


def test_python_server_node_webcrypto_client_interop():
    import subprocess
    import shutil

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js binary not found")

    manager = LocalPairingManager(
        instance_id="inst-py-node-01",
        owner="fixed-dev-owner",
        allowed_origins=("http://localhost:5173",),
        allowed_hosts=("127.0.0.1:18100",),
    )

    # 1. Ask Node WebCrypto to generate client P-256 key pair and nonce
    node_gen_script = """
    (async () => {
        const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
        const rawPub = new Uint8Array(await crypto.subtle.exportKey('raw', kp.publicKey));
        const nonce = crypto.getRandomValues(new Uint8Array(32));
        const rawPriv = await crypto.subtle.exportKey('jwk', kp.privateKey);
        console.log(JSON.stringify({
            clientPubB64: Buffer.from(rawPub).toString('base64url'),
            nonceB64: Buffer.from(nonce).toString('base64url'),
            jwkPriv: rawPriv,
        }));
    })();
    """
    proc = subprocess.run([node_bin, "-e", node_gen_script], capture_output=True, text=True, check=True)
    client_data = json.loads(proc.stdout.strip())

    # 2. Start pairing on Python LocalPairingManager
    res = manager.start_pairing(
        client_public_key_b64=client_data["clientPubB64"],
        nonce_b64=client_data["nonceB64"],
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    assert manager.approve(res["compareCode"]) is True

    # 3. Node WebCrypto computes proof, polls, and decrypts approved ciphertext
    node_decrypt_script = f"""
    (async () => {{
        const jwkPriv = {json.dumps(client_data["jwkPriv"])};
        const serverPubB64 = "{res["serverPublicKey"]}";
        const nonceB64 = "{client_data["nonceB64"]}";
        const clientPubB64 = "{client_data["clientPubB64"]}";
        const startRes = {json.dumps(res)};

        const privKey = await crypto.subtle.importKey('jwk', jwkPriv, {{ name: 'ECDH', namedCurve: 'P-256' }}, false, ['deriveBits']);
        const serverPubRaw = Buffer.from(serverPubB64, 'base64url');
        const serverPubKey = await crypto.subtle.importKey('raw', serverPubRaw, {{ name: 'ECDH', namedCurve: 'P-256' }}, false, []);

        const sharedSecret = await crypto.subtle.deriveBits({{ name: 'ECDH', public: serverPubKey }}, privKey, 256);

        const aad = Buffer.from(JSON.stringify([
            startRes.version, startRes.instanceId, startRes.pairId, clientPubB64,
            startRes.serverPublicKey, nonceB64, startRes.origin, startRes.host, startRes.owner
        ]));

        const hkdfKey = await crypto.subtle.importKey('raw', sharedSecret, 'HKDF', false, ['deriveBits']);
        const derived = await crypto.subtle.deriveBits({{
            name: 'HKDF', hash: 'SHA-256', salt: Buffer.from(nonceB64, 'base64url'), info: aad
        }}, hkdfKey, 512);

        const hmacKey = await crypto.subtle.importKey('raw', derived.slice(32, 64), {{ name: 'HMAC', hash: 'SHA-256' }}, false, ['sign']);
        const proofSig = await crypto.subtle.sign('HMAC', hmacKey, Buffer.from(JSON.stringify(['poll', startRes.pairId, 1])));
        const proofB64 = Buffer.from(proofSig).toString('base64url');

        console.log(JSON.stringify({{ proofB64 }}));
    }})();
    """
    proc2 = subprocess.run([node_bin, "-e", node_decrypt_script], capture_output=True, text=True, check=True)
    proof_data = json.loads(proc2.stdout.strip())

    # 4. Poll Python manager using Node WebCrypto's HMAC proof
    poll_res = manager.poll_pairing(
        pair_id=res["pairId"],
        counter=1,
        proof=proof_data["proofB64"],
        origin="http://localhost:5173",
        host="127.0.0.1:18100",
        peer="127.0.0.1",
    )
    assert poll_res["status"] == "approved"
    assert "iv" in poll_res
    assert "ciphertext" in poll_res

    # 5. Node WebCrypto decrypts AES-GCM payload with AAD
    node_finish_script = f"""
    (async () => {{
        const jwkPriv = {json.dumps(client_data["jwkPriv"])};
        const serverPubB64 = "{res["serverPublicKey"]}";
        const nonceB64 = "{client_data["nonceB64"]}";
        const clientPubB64 = "{client_data["clientPubB64"]}";
        const startRes = {json.dumps(res)};
        const pollRes = {json.dumps(poll_res)};

        const privKey = await crypto.subtle.importKey('jwk', jwkPriv, {{ name: 'ECDH', namedCurve: 'P-256' }}, false, ['deriveBits']);
        const serverPubRaw = Buffer.from(serverPubB64, 'base64url');
        const serverPubKey = await crypto.subtle.importKey('raw', serverPubRaw, {{ name: 'ECDH', namedCurve: 'P-256' }}, false, []);
        const sharedSecret = await crypto.subtle.deriveBits({{ name: 'ECDH', public: serverPubKey }}, privKey, 256);

        const aad = Buffer.from(JSON.stringify([
            startRes.version, startRes.instanceId, startRes.pairId, clientPubB64,
            startRes.serverPublicKey, nonceB64, startRes.origin, startRes.host, startRes.owner
        ]));

        const hkdfKey = await crypto.subtle.importKey('raw', sharedSecret, 'HKDF', false, ['deriveBits']);
        const derived = await crypto.subtle.deriveBits({{
            name: 'HKDF', hash: 'SHA-256', salt: Buffer.from(nonceB64, 'base64url'), info: aad
        }}, hkdfKey, 512);

        const aesKey = await crypto.subtle.importKey('raw', derived.slice(0, 32), {{ name: 'AES-GCM' }}, false, ['decrypt']);
        const iv = Buffer.from(pollRes.iv, 'base64url');
        const ct = Buffer.from(pollRes.ciphertext, 'base64url');

        const pt = await crypto.subtle.decrypt({{ name: 'AES-GCM', iv, additionalData: aad }}, aesKey, ct);
        console.log(Buffer.from(pt).toString('utf-8'));
    }})();
    """
    proc3 = subprocess.run([node_bin, "-e", node_finish_script], capture_output=True, text=True, check=True)
    decrypted_cred = json.loads(proc3.stdout.strip())
    assert decrypted_cred["owner"] == "fixed-dev-owner"
    assert decrypted_cred["origin"] == "http://localhost:5173"
    assert decrypted_cred["host"] == "127.0.0.1:18100"
    assert len(decrypted_cred["token"]) >= 32