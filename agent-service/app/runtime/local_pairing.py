"""Local pairing manager: WebCrypto P-256 ECDH, HKDF-SHA256, AES-256-GCM, HMAC-SHA256.

Bound to exact instance, owner, origin, host, and loopback peer.
Single pending confirmation at a time, bounded memory, strictly increasing counters.
No secret material logged, persisted, or returned in URLs/errors.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import secrets
import string
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .config import is_loopback_host
from .errors import RuntimeErrorBase

PROTOCOL_VERSION = "studypilot-local-pairing-v1"
PENDING_TTL_SECONDS = 120
BEARER_TTL_SECONDS = 1800
MAX_CREDENTIALS = 4
STARTS_PER_MINUTE = 5
POLLS_PER_MINUTE = 60

COMPARE_CODE_CHARS = string.ascii_uppercase + string.digits


class PairingError(RuntimeErrorBase):
    code = "INVALID_PAIRING"


class PairingConflict(PairingError):
    code = "CONFLICT"


class PairingExpired(PairingError):
    code = "EXPIRED"


class PairingRejected(PairingError):
    code = "FORBIDDEN"


class PairingForbidden(PairingError):
    code = "FORBIDDEN"


class PairingNotFound(PairingError):
    code = "NOT_FOUND"


class PairingRateLimited(PairingError):
    code = "RATE_LIMITED"


class PairingInvalidRequest(PairingError):
    code = "INVALID_REQUEST"


def b64url_encode(data: bytes) -> str:
    """Base64url encode without padding."""
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(data: str) -> bytes:
    """Base64url decode with automatic padding recovery."""
    if not isinstance(data, str) or not data.strip():
        raise PairingInvalidRequest("invalid base64url string")
    clean = data.strip()
    rem = len(clean) % 4
    if rem:
        clean += "=" * (4 - rem)
    try:
        return base64.urlsafe_b64decode(clean.encode("ascii"))
    except Exception as exc:
        raise PairingInvalidRequest(f"invalid base64url data: {exc}") from exc


def build_aad(
    version: str,
    instance_id: str,
    pair_id: str,
    client_public_key: str,
    server_public_key: str,
    nonce: str,
    origin: str,
    host: str,
    owner: str,
) -> bytes:
    """Construct exact compact JSON array binding AAD."""
    arr = [
        version,
        instance_id,
        pair_id,
        client_public_key,
        server_public_key,
        nonce,
        origin,
        host,
        owner,
    ]
    return json.dumps(arr, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def derive_keys(shared_secret: bytes, salt: bytes, info: bytes) -> tuple[bytes, bytes]:
    """HKDF-SHA256 expand to 64 bytes: first 32 AES256GCM key, next 32 HMACSHA256 key."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=64,
        salt=salt,
        info=info,
    )
    derived = hkdf.derive(shared_secret)
    return derived[:32], derived[32:64]


def _now_iso_after(seconds: int) -> str:
    dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class LocalPairingConfig:
    version: str = PROTOCOL_VERSION
    pending_ttl_seconds: int = PENDING_TTL_SECONDS
    bearer_ttl_seconds: int = BEARER_TTL_SECONDS
    max_credentials: int = MAX_CREDENTIALS
    starts_per_minute: int = STARTS_PER_MINUTE


@dataclass
class PairingSession:
    pair_id: str
    version: str
    instance_id: str
    client_public_key: str
    server_public_key: str
    nonce: str
    decoded_nonce: bytes
    origin: str
    host: str
    owner: str
    peer: str
    compare_code: str
    created_at: float
    expires_at: float
    expires_at_iso: str
    status: str
    aes_key: bytes
    hmac_key: bytes
    binding_aad: bytes
    last_counter: int = 0
    issued_token: str | None = None
    token_expires_at: str | None = None
    poll_timestamps: list[float] = field(default_factory=list)


@dataclass
class IssuedBearerCredential:
    token: str
    owner: str
    origin: str
    host: str
    peer: str
    instance_id: str
    created_at: float
    expires_at: float
    expires_at_iso: str
    pair_id: str


class LocalPairingManager:
    """Thread-safe state manager for ephemeral local pairing."""

    def __init__(
        self,
        instance_id: str,
        owner: str,
        allowed_origins: tuple[str, ...],
        allowed_hosts: tuple[str, ...],
        test_client_hosts: tuple[str, ...] = (),
        config: LocalPairingConfig | None = None,
    ) -> None:
        self.instance_id = instance_id
        self.owner = owner
        self.allowed_origins = allowed_origins
        self.allowed_hosts = allowed_hosts
        self.test_client_hosts = test_client_hosts
        self.config = config or LocalPairingConfig()

        self._lock = threading.Lock()
        self._pairings: dict[str, PairingSession] = {}
        self._credentials: dict[str, IssuedBearerCredential] = {}
        self._start_timestamps: list[float] = []
        self._notice_callback: Callable[[dict[str, Any]], None] | None = None

    def set_notice_callback(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register stdio confirmation notice callback."""
        with self._lock:
            self._notice_callback = callback

    def _sweep_locked(self, now: float) -> None:
        """Sweep expired pairing sessions and credentials."""
        for pid, pair in list(self._pairings.items()):
            if pair.status in ("pending", "approved") and now > pair.expires_at:
                pair.status = "expired"
            # Retain non-pending sessions for a short window to prevent immediate pairId confusion, then drop
            if pair.status in ("claimed", "rejected", "cancelled", "expired") and (now - pair.created_at > 300):
                self._pairings.pop(pid, None)

        for token, cred in list(self._credentials.items()):
            if now > cred.expires_at:
                self._credentials.pop(token, None)

    def _generate_compare_code_locked(self) -> str:
        """Generate human-verifiable 8-character code: XXXX-XXXX."""
        part1 = "".join(secrets.choice(COMPARE_CODE_CHARS) for _ in range(4))
        part2 = "".join(secrets.choice(COMPARE_CODE_CHARS) for _ in range(4))
        return f"{part1}-{part2}"

    def start_pairing(
        self,
        client_public_key_b64: str,
        nonce_b64: str,
        origin: str,
        host: str,
        peer: str,
    ) -> dict[str, Any]:
        """Initiate pairing session: ECDH, HKDF, AAD binding, and pending status."""
        now = time.time()
        with self._lock:
            self._sweep_locked(now)

            # Check loopback peer and exact origin/host
            if not is_loopback_host(peer) and peer not in self.test_client_hosts:
                raise PairingForbidden("loopback client required for local pairing")
            if origin not in self.allowed_origins:
                raise PairingForbidden(f"unapproved origin: {origin}")
            if host not in self.allowed_hosts:
                raise PairingForbidden(f"unapproved host: {host}")

            # Rate limiting on starts
            mono_now = time.monotonic()
            self._start_timestamps = [t for t in self._start_timestamps if mono_now - t < 60.0]
            if len(self._start_timestamps) >= self.config.starts_per_minute:
                raise PairingRateLimited("pairing start rate limit exceeded (maximum 5 starts/minute)")
            self._start_timestamps.append(mono_now)

            # Ensure at most 1 pending pairing
            pending = [p for p in self._pairings.values() if p.status == "pending"]
            if pending:
                raise PairingConflict("a pairing request is already pending confirmation")

            # Validate client public key (must be valid 65-byte uncompressed P-256 EC point)
            raw_client_pub = b64url_decode(client_public_key_b64)
            if len(raw_client_pub) != 65 or raw_client_pub[0] != 0x04:
                raise PairingInvalidRequest("client public key must be 65-byte uncompressed P-256 point")
            try:
                client_ec_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw_client_pub)
            except Exception as exc:
                raise PairingInvalidRequest(f"invalid client EC public key: {exc}") from exc

            # Validate client nonce (must be exactly 32 bytes)
            raw_nonce = b64url_decode(nonce_b64)
            if len(raw_nonce) != 32:
                raise PairingInvalidRequest("pairing nonce must be exactly 32 bytes")

            # Generate server ephemeral P-256 key pair
            server_priv = ec.generate_private_key(ec.SECP256R1())
            server_raw_pub = server_priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
            server_pub_b64 = b64url_encode(server_raw_pub)

            # Perform ECDH shared secret derivation
            shared_secret = server_priv.exchange(ec.ECDH(), client_ec_pub)

            pair_id = f"pair-{secrets.token_hex(16)}"
            compare_code = self._generate_compare_code_locked()
            expires_at = now + self.config.pending_ttl_seconds
            expires_at_iso = _now_iso_after(self.config.pending_ttl_seconds)

            binding_aad = build_aad(
                version=self.config.version,
                instance_id=self.instance_id,
                pair_id=pair_id,
                client_public_key=client_public_key_b64,
                server_public_key=server_pub_b64,
                nonce=nonce_b64,
                origin=origin,
                host=host,
                owner=self.owner,
            )

            aes_key, hmac_key = derive_keys(shared_secret, raw_nonce, binding_aad)

            session = PairingSession(
                pair_id=pair_id,
                version=self.config.version,
                instance_id=self.instance_id,
                client_public_key=client_public_key_b64,
                server_public_key=server_pub_b64,
                nonce=nonce_b64,
                decoded_nonce=raw_nonce,
                origin=origin,
                host=host,
                owner=self.owner,
                peer=peer,
                compare_code=compare_code,
                created_at=now,
                expires_at=expires_at,
                expires_at_iso=expires_at_iso,
                status="pending",
                aes_key=aes_key,
                hmac_key=hmac_key,
                binding_aad=binding_aad,
            )
            self._pairings[pair_id] = session

            notice_cb = self._notice_callback

        # Dispatch notice callback outside lock with ONLY non-secret fields
        if notice_cb is not None:
            sanitized_notice = {
                "compareCode": compare_code,
                "origin": origin,
                "host": host,
                "owner": self.owner,
                "expiresAt": expires_at_iso,
            }
            try:
                notice_cb(sanitized_notice)
            except Exception:
                pass

        return {
            "version": self.config.version,
            "instanceId": self.instance_id,
            "pairId": pair_id,
            "serverPublicKey": server_pub_b64,
            "compareCode": compare_code,
            "expiresAt": expires_at_iso,
            "owner": self.owner,
            "origin": origin,
            "host": host,
        }

    def approve(self, compare_code: str) -> bool:
        """Approve pending pairing by compareCode (thread-safe, case-insensitive)."""
        if not isinstance(compare_code, str):
            return False
        target = compare_code.strip().upper()
        now = time.time()
        with self._lock:
            self._sweep_locked(now)
            for pair in self._pairings.values():
                if pair.status == "pending" and pair.compare_code.upper() == target:
                    if now > pair.expires_at:
                        pair.status = "expired"
                        return False
                    pair.status = "approved"
                    pair.issued_token = f"sp-pair-{secrets.token_hex(24)}"
                    pair.token_expires_at = _now_iso_after(self.config.bearer_ttl_seconds)
                    return True
        return False

    def reject(self, compare_code: str) -> bool:
        """Reject pending pairing by compareCode (thread-safe, case-insensitive)."""
        if not isinstance(compare_code, str):
            return False
        target = compare_code.strip().upper()
        now = time.time()
        with self._lock:
            self._sweep_locked(now)
            for pair in self._pairings.values():
                if pair.status == "pending" and pair.compare_code.upper() == target:
                    pair.status = "rejected"
                    return True
        return False

    def poll_pairing(
        self,
        pair_id: str,
        counter: int,
        proof: str,
        origin: str,
        host: str,
        peer: str,
    ) -> dict[str, Any]:
        """Poll pairing status with strictly increasing counter and HMAC-SHA256 proof.

        Returns {'status': 'pending'} or single-retrieval {'status': 'approved', 'iv': ..., 'ciphertext': ...}.
        """
        now = time.time()
        with self._lock:
            self._sweep_locked(now)
            pair = self._pairings.get(pair_id)
            if pair is None:
                raise PairingNotFound("pairing session not found")

            if pair.origin != origin:
                raise PairingForbidden("origin mismatch")
            if pair.host != host:
                raise PairingForbidden("host mismatch")
            if not is_loopback_host(peer) and peer not in self.test_client_hosts:
                raise PairingForbidden("loopback client required")

            # Check status
            if pair.status == "cancelled":
                raise PairingRejected("pairing session was cancelled")
            if pair.status == "rejected":
                raise PairingRejected("pairing session was rejected")
            if pair.status == "claimed":
                raise PairingNotFound("pairing credentials already claimed")
            if pair.status == "expired" or now > pair.expires_at:
                pair.status = "expired"
                raise PairingExpired("pairing session expired")

            # Validate strictly increasing positive counter
            if not isinstance(counter, int) or counter <= 0:
                raise PairingInvalidRequest("counter must be a positive integer")
            if counter <= pair.last_counter:
                raise PairingInvalidRequest(f"counter must be strictly increasing (got {counter}, last {pair.last_counter})")

            # Rate limiting on polls per session
            mono_now = time.monotonic()
            pair.poll_timestamps = [t for t in pair.poll_timestamps if mono_now - t < 60.0]
            if len(pair.poll_timestamps) >= POLLS_PER_MINUTE:
                raise PairingRateLimited("polling rate limit exceeded for this pairing session")
            pair.poll_timestamps.append(mono_now)

            # Verify HMAC proof of compact JSON: ["poll", pairId, counter]
            proof_msg = json.dumps(["poll", pair_id, counter], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            expected_digest = hmac.new(pair.hmac_key, proof_msg, hashlib.sha256).digest()
            expected_b64 = b64url_encode(expected_digest)
            expected_hex = expected_digest.hex()
            if not (secrets.compare_digest(proof, expected_b64) or secrets.compare_digest(proof, expected_hex)):
                raise PairingForbidden("invalid proof signature")

            pair.last_counter = counter

            if pair.status == "pending":
                return {"status": "pending"}

            if pair.status == "approved":
                # ONE RETRIEVAL: immediately transition to claimed
                pair.status = "claimed"
                token = pair.issued_token
                assert token is not None
                token_expires_at = pair.token_expires_at
                assert token_expires_at is not None

                cred = IssuedBearerCredential(
                    token=token,
                    owner=self.owner,
                    origin=origin,
                    host=host,
                    peer=peer,
                    instance_id=self.instance_id,
                    created_at=now,
                    expires_at=now + self.config.bearer_ttl_seconds,
                    expires_at_iso=token_expires_at,
                    pair_id=pair_id,
                )
                self._credentials[token] = cred

                # Enforce bounded credentials: max 4 active
                if len(self._credentials) > self.config.max_credentials:
                    # Drop oldest credential
                    oldest_token = min(self._credentials.keys(), key=lambda k: self._credentials[k].created_at)
                    self._credentials.pop(oldest_token, None)

                # Encrypt plaintext payload with AES-256-GCM + binding AAD
                plaintext_dict = {
                    "token": token,
                    "expiresAt": token_expires_at,
                    "owner": self.owner,
                    "instanceId": self.instance_id,
                    "origin": origin,
                    "host": host,
                }
                plaintext = json.dumps(plaintext_dict, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                iv = os.urandom(12)
                aesgcm = AESGCM(pair.aes_key)
                ciphertext = aesgcm.encrypt(iv, plaintext, pair.binding_aad)

                return {
                    "status": "approved",
                    "iv": b64url_encode(iv),
                    "ciphertext": b64url_encode(ciphertext),
                }

            raise PairingInvalidRequest(f"invalid session status: {pair.status}")

    def cancel_pairing(
        self,
        pair_id: str,
        counter: int,
        proof: str,
        origin: str,
        host: str,
        peer: str,
    ) -> dict[str, str]:
        """Cancel an in-flight pairing session with HMAC-SHA256 proof."""
        now = time.time()
        with self._lock:
            self._sweep_locked(now)
            pair = self._pairings.get(pair_id)
            if pair is None:
                raise PairingNotFound("pairing session not found")

            if pair.origin != origin:
                raise PairingForbidden("origin mismatch")
            if pair.host != host:
                raise PairingForbidden("host mismatch")
            if not is_loopback_host(peer) and peer not in self.test_client_hosts:
                raise PairingForbidden("loopback client required")

            if not isinstance(counter, int) or counter <= 0:
                raise PairingInvalidRequest("counter must be a positive integer")
            if counter <= pair.last_counter:
                raise PairingInvalidRequest(f"counter must be strictly increasing (got {counter}, last {pair.last_counter})")

            # Verify HMAC proof of compact JSON: ["cancel", pairId, counter]
            proof_msg = json.dumps(["cancel", pair_id, counter], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            expected_digest = hmac.new(pair.hmac_key, proof_msg, hashlib.sha256).digest()
            expected_b64 = b64url_encode(expected_digest)
            expected_hex = expected_digest.hex()
            if not (secrets.compare_digest(proof, expected_b64) or secrets.compare_digest(proof, expected_hex)):
                raise PairingForbidden("invalid proof signature")

            pair.last_counter = counter
            pair.status = "cancelled"
            return {"status": "cancelled"}

    def validate_bearer(self, token: str, origin: str, host: str, peer: str) -> bool:
        """Validate bearer token against bound owner, origin, host, instance, and peer."""
        if not isinstance(token, str) or not token:
            return False
        now = time.time()
        with self._lock:
            self._sweep_locked(now)
            cred = self._credentials.get(token)
            if cred is None:
                return False
            if now > cred.expires_at:
                self._credentials.pop(token, None)
                return False
            if cred.origin != origin:
                return False
            if cred.host != host:
                return False
            if not is_loopback_host(peer) and peer not in self.test_client_hosts:
                return False
            if cred.instance_id != self.instance_id:
                return False
            if cred.owner != self.owner:
                return False
            return True

    def revoke_all(self) -> None:
        """Revoke all issued bearer credentials and cancel active pending sessions."""
        with self._lock:
            self._credentials.clear()
            for pair in self._pairings.values():
                if pair.status in ("pending", "approved"):
                    pair.status = "cancelled"

    def close(self) -> None:
        """Shutdown pairing manager."""
        self.revoke_all()
