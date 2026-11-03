"""Session runtime configuration models for M1 offline and official API modes."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import os
from urllib.parse import urlsplit
from typing import Literal

from .errors import RuntimeErrorBase

RuntimeMode = Literal["offline-mock", "deepseek-official"]

OFFICIAL_PROVIDER = "deepseek-official"
OFFICIAL_MODEL = "deepseek-flash"
OFFICIAL_BASE_URL = "https://api.deepseek.com"
OFFICIAL_PROTOCOL = "chat-completions"
OFFICIAL_MAX_TOKENS = 2048


class ConfigError(RuntimeErrorBase):
    code = "INVALID_REQUEST"


def is_loopback_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True, repr=False)
class OfficialTrialAccess:
    """Explicit local development authorization, unrelated to the provider API key.

    Env bootstrap: STUDYPILOT_OFFICIAL_TRIAL_ENABLED=1 plus OWNER,
    ACCESS_TOKEN, ALLOWED_ORIGINS and ALLOWED_HOSTS with the same prefix.
    Origins/hosts are comma separated exact values. No secret file is read.
    """

    enabled: bool = False
    owner: str = ""
    access_token: str = ""
    allowed_origins: tuple[str, ...] = ()
    allowed_hosts: tuple[str, ...] = ()
    pairing_enabled: bool = False
    # 'legacy-token' 需原有静态控制 token；'local-direct' 为本机开发直连，无需手动配对/比较码
    access_mode: str = "legacy-token"

    @classmethod
    def load(
        cls,
        supplied: dict | None,
        test_client_hosts: tuple[str, ...] = (),
        pairing_enabled: bool = False,
        local_direct_enabled: bool = False,
    ) -> OfficialTrialAccess:
        if supplied is None:
            prefix = "STUDYPILOT_OFFICIAL_TRIAL_"
            supplied = {"enabled": os.environ.get(prefix + "ENABLED") == "1"}
            if supplied["enabled"]:
                supplied.update(
                    owner=os.environ.get(prefix + "OWNER", ""),
                    access_token=os.environ.get(prefix + "ACCESS_TOKEN", ""),
                    allowed_origins=os.environ.get(prefix + "ALLOWED_ORIGINS", "").split(","),
                    allowed_hosts=os.environ.get(prefix + "ALLOWED_HOSTS", "").split(","),
                )
        if supplied.get("enabled") is not True:
            return cls()
        is_paired = pairing_enabled or bool(supplied.get("pairing_enabled"))
        is_direct = local_direct_enabled or bool(supplied.get("local_direct_enabled"))
        # 直连模式覆盖配对要求：不再需要比较码/手动批准，但仍严格校验本机来源
        if is_direct:
            is_paired = False
        access_mode = "local-direct" if is_direct else "legacy-token"
        owner = supplied.get("owner", "")
        token = supplied.get("access_token", "")
        origins = tuple(supplied.get("allowed_origins", ()))
        hosts = tuple(supplied.get("allowed_hosts", ()))
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("official trial requires a fixed owner")
        if is_direct:
            # 直连模式不签发/要求静态控制 token；仍拒绝任何外部非本机来源（见访问断言）
            if token and (not isinstance(token, str) or not token.isascii()):
                raise ValueError("invalid control token format")
            token = ""
        elif not is_paired:
            if not isinstance(token, str) or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
                raise ValueError("official trial requires a fixed owner and a separate control token of at least 32 ASCII characters")
        else:
            if token and (not isinstance(token, str) or not token.isascii()):
                raise ValueError("invalid control token format")
            token = token or ""
        if not origins or not hosts:
            raise ValueError("official trial requires exact allowed origins and hosts")
        for value, origin in [(v, True) for v in origins] + [(v, False) for v in hosts]:
            try:
                parsed = urlsplit(value if origin else "//" + value)
                port = parsed.port
                valid = (parsed.scheme in ("http", "https") if origin else not parsed.scheme)
                valid = valid and not parsed.username and not parsed.password and not parsed.path and not parsed.query and not parsed.fragment
                valid = valid and (is_loopback_host(parsed.hostname or "") or (not origin and parsed.hostname == "testserver" and bool(test_client_hosts)))
                if not valid or (origin and port is None):
                    raise ValueError()
            except (ValueError, TypeError):
                raise ValueError("official trial origins/hosts must be exact loopback authorities with valid ports") from None
        return cls(True, owner, token, origins, hosts, is_paired, access_mode)


@dataclass(frozen=True)
class SessionConfig:
    mode: RuntimeMode
    config_version: str
    provider: str
    model: str
    base_url: str
    protocol: str
    max_tokens: int

    @classmethod
    def create(
        cls,
        mode: str = "offline-mock",
        config_version: str = "cfg-m1-z1-01",
        base_url_override: str | None = None,
    ) -> SessionConfig:
        if mode == "offline-mock":
            return cls(
                mode="offline-mock",
                config_version=config_version,
                provider="mock",
                model="mock-m1",
                base_url="",
                protocol="mock",
                max_tokens=2048,
            )
        elif mode == "deepseek-official":
            return cls(
                mode="deepseek-official",
                config_version=config_version,
                provider=OFFICIAL_PROVIDER,
                model=OFFICIAL_MODEL,
                base_url=base_url_override or OFFICIAL_BASE_URL,
                protocol=OFFICIAL_PROTOCOL,
                max_tokens=OFFICIAL_MAX_TOKENS,
            )
        else:
            raise ConfigError(f"unsupported runtime mode: {mode}")
