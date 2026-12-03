"""按用户解析 AI 服务凭据与当前激活的模型配置。"""

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import logging
from typing import Any

import httpx
from pydantic import SecretStr

from app.clients.java_backend import JavaBackendClient, JavaBackendError
from app.core.settings import Settings

logger = logging.getLogger(__name__)


class CredentialProvider(StrEnum):
    DEEPSEEK = "deepseek"
    TAVILY = "tavily"


class CredentialServiceUnavailableError(RuntimeError):
    """Java 凭据服务不可用，此时禁止静默换用服务器身份。"""


@dataclass(frozen=True)
class ResolvedModelConfig:
    api_key: SecretStr
    base_url: str
    model_name: str
    provider: str = "deepseek"
    max_tokens: int | None = None


def normalize_model_base_url(raw: str) -> str:
    clean = (raw or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        clean = clean[: -len("/chat/completions")].rstrip("/")
    return clean


class CredentialResolver:
    def __init__(
        self,
        java: JavaBackendClient,
        settings: Settings,
        *,
        agent_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._java = java
        self._settings = settings
        self._agent_transport = agent_transport

    async def resolve(
        self,
        owner_id: str,
        provider: CredentialProvider,
    ) -> SecretStr:
        try:
            return await self._java.get_ai_credential(owner_id, provider.value)
        except JavaBackendError as exc:
            if exc.status_code != 404:
                raise CredentialServiceUnavailableError(
                    "用户 AI 凭据服务暂时不可用"
                ) from exc
        # 只有明确的 404（用户未配置）才允许回退到开发环境默认值。
        if provider is CredentialProvider.DEEPSEEK:
            return self._settings.deepseek_api_key
        return self._settings.tavily_api_key

    async def resolve_model_config(self, owner_id: str) -> ResolvedModelConfig:
        try:
            config = _parse_model_config(await self._java.resolve_ai_model_config(owner_id))
            if config is not None:
                return config
        except (JavaBackendError, ValueError) as exc:
            logger.warning("java.model_config.unavailable type=%s", type(exc).__name__)

        agent_url = self._settings.agent_service_base_url.strip()
        internal_token = self._settings.internal_service_token.get_secret_value()
        if agent_url and internal_token:
            url = f"{agent_url.rstrip('/')}/internal/runtime/active-model-config"
            try:
                async with httpx.AsyncClient(
                    timeout=5.0,
                    trust_env=False,
                    transport=self._agent_transport,
                ) as client:
                    response = await client.get(
                        url,
                        params={"ownerId": owner_id},
                        headers={"X-Internal-Service-Token": internal_token},
                    )
                if response.status_code == 200:
                    payload = response.json()
                    config = _parse_model_config(payload)
                    if config is not None:
                        return config
                else:
                    logger.warning(
                        "agent.model_config.unavailable status=%s",
                        response.status_code,
                    )
            except (httpx.RequestError, ValueError) as exc:
                logger.warning(
                    "agent.model_config.error type=%s",
                    type(exc).__name__,
                )

        key = await self.resolve(owner_id, CredentialProvider.DEEPSEEK)
        return ResolvedModelConfig(
            api_key=key,
            base_url=normalize_model_base_url(self._settings.model_base_url),
            model_name=self._settings.model_name[:100],
            provider=self._settings.model_provider[:40],
        )


def _parse_model_config(payload: object) -> ResolvedModelConfig | None:
    if not isinstance(payload, dict) or payload.get("configured") is not True:
        return None
    key, base_url, model = (payload.get(field) for field in ("apiKey", "baseUrl", "model"))
    if not all(isinstance(value, str) and value.strip() for value in (key, base_url, model)):
        return None
    provider = str(payload.get("provider") or payload.get("providerId") or "custom").strip()
    raw_max = payload.get("maxTokens")
    return ResolvedModelConfig(
        api_key=SecretStr(key.strip()),
        base_url=normalize_model_base_url(base_url),
        model_name=model.strip()[:100],
        provider=provider[:40] or "custom",
        max_tokens=raw_max if type(raw_max) is int and raw_max > 0 else None,
    )


async def resolve_owner_model_config(
    resolver: Any,
    owner_id: str,
    settings: Settings,
) -> ResolvedModelConfig:
    resolve_cfg = getattr(resolver, "resolve_model_config", None)
    if callable(resolve_cfg):
        return await resolve_cfg(owner_id)
    key = await resolver.resolve(owner_id, CredentialProvider.DEEPSEEK)
    return ResolvedModelConfig(
        api_key=key,
        base_url=normalize_model_base_url(settings.model_base_url),
        model_name=settings.model_name[:100],
        provider=settings.model_provider[:40],
    )


def credential_fingerprint(*values: SecretStr) -> str:
    """生成不可逆的内存比较值，用于检测 Key 轮换，不保留明文副本。"""

    digest = sha256()
    for value in values:
        digest.update(value.get_secret_value().encode())
        digest.update(b"\0")
    return digest.hexdigest()


def model_config_fingerprint(config: ResolvedModelConfig, *extra: SecretStr) -> str:
    """生成模型配置指纹，涵盖 API Key、Base URL、模型名、提供商与输出上限。"""

    return credential_fingerprint(
        config.api_key,
        SecretStr(config.base_url),
        SecretStr(config.model_name),
        SecretStr(config.provider),
        SecretStr(str(config.max_tokens or "")),
        *extra,
    )
