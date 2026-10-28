"""Session runtime configuration models for M1 offline and official API modes."""
from __future__ import annotations

from dataclasses import dataclass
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
