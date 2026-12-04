import asyncio
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.api.quiz_generation import OwnerScopedQuizServices
from app.clients.java_backend import JavaBackendClient
from app.core.settings import Settings
from app.providers.credentials import CredentialResolver, ResolvedModelConfig
from app.providers.model_factory import create_chat_model


def test_resolve_model_config_prefers_agent_service_active_provider() -> None:
    def agent_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/runtime/active-model-config"
        assert request.url.params["ownerId"] == "owner-1"
        assert request.headers["X-Internal-Service-Token"] == "internal-test"
        return httpx.Response(
            200,
            json={
                "configured": True,
                "providerId": "provider-1",
                "provider": "x" * 60,
                "baseUrl": "https://provider.example.invalid/v1/chat/completions/",
                "model": "m" * 120,
                "apiKey": "sk-custom-agent-key",
                "maxTokens": 8192,
            },
        )

    settings = Settings(
        _env_file=None,
        internal_service_token=SecretStr("internal-test"),
        agent_service_base_url="http://127.0.0.1:18100",
        deepseek_api_key=SecretStr("fallback-key"),
    )
    java = JavaBackendClient(
        settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(404)),
    )
    resolver = CredentialResolver(
        java,
        settings,
        agent_transport=httpx.MockTransport(agent_handler),
    )

    cfg = asyncio.run(resolver.resolve_model_config("owner-1"))
    assert cfg.api_key.get_secret_value() == "sk-custom-agent-key"
    assert cfg.base_url == "https://provider.example.invalid/v1"
    assert cfg.provider == "x" * 40
    assert cfg.model_name == "m" * 100
    assert cfg.max_tokens == 8192


def test_resolve_model_config_falls_back_to_java_when_agent_unconfigured_or_down() -> None:
    def java_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["ownerId"] == "owner-1"
        if request.url.path == "/internal/ai-models/resolve":
            return httpx.Response(404)
        assert request.url.path == "/internal/ai-credentials/deepseek"
        return httpx.Response(200, json={"apiKey": "java-user-key"})

    settings = Settings(
        _env_file=None,
        internal_service_token=SecretStr("internal-test"),
        agent_service_base_url="http://127.0.0.1:18100",
        model_base_url="https://api.deepseek.com",
        model_name="deepseek-v4-flash",
    )
    java = JavaBackendClient(settings, transport=httpx.MockTransport(java_handler))

    unconfigured = CredentialResolver(
        java,
        settings,
        agent_transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"configured": False, "apiKey": None})
        ),
    )
    cfg1 = asyncio.run(unconfigured.resolve_model_config("owner-1"))
    assert cfg1.api_key.get_secret_value() == "java-user-key"
    assert cfg1.base_url == "https://api.deepseek.com"
    assert cfg1.model_name == "deepseek-v4-flash"
    assert cfg1.provider == "deepseek"

    def raise_connect(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    unreachable = CredentialResolver(
        java,
        settings,
        agent_transport=httpx.MockTransport(raise_connect),
    )
    cfg2 = asyncio.run(unreachable.resolve_model_config("owner-1"))
    assert cfg2.api_key.get_secret_value() == "java-user-key"
    assert cfg2.base_url == "https://api.deepseek.com"


def test_create_chat_model_applies_custom_provider_config() -> None:
    settings = Settings(
        _env_file=None,
        model_provider="deepseek",
        model_base_url="https://api.deepseek.com",
        model_name="deepseek-v4-flash",
    )
    cfg = ResolvedModelConfig(
        api_key=SecretStr("sk-magpie-key"),
        base_url="https://provider.example.invalid/v1",
        model_name="group/mix-plus",
        provider="magpie",
        max_tokens=4096,
    )

    model = create_chat_model(settings, cfg.api_key, model_config=cfg, owner_id="owner-1")
    assert model.openai_api_key.get_secret_value() == "sk-magpie-key"
    assert str(model.openai_api_base).rstrip("/") == "https://provider.example.invalid/v1"
    assert model.model_name == "group/mix-plus"
    assert model.max_tokens == 4096


@pytest.mark.anyio
async def test_owner_scoped_quiz_services_uses_resolved_model_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple[str, str, str, str, int | None]] = []

    class FakeResolver:
        def __init__(self, _java, _settings) -> None:
            pass

        async def resolve_model_config(self, _owner_id: str) -> ResolvedModelConfig:
            return ResolvedModelConfig(
                api_key=SecretStr("sk-bridge-key"),
                base_url="https://provider.example.invalid/v1",
                model_name="group/mix-plus",
                provider="magpie",
                max_tokens=4096,
            )

        async def resolve(self, _owner_id: str, _provider) -> SecretStr:
            return SecretStr("")

    class FakeChat:
        def __init__(self, model_name: str) -> None:
            self.model_name = model_name

        def with_structured_output(self, *_args, **_kwargs):
            return SimpleNamespace()

    def fake_create_chat_model(settings, key, *, model_config=None, **_kwargs):
        assert model_config is not None
        captured.append(
            (
                key.get_secret_value(),
                model_config.base_url,
                model_config.model_name,
                model_config.provider,
                model_config.max_tokens,
            )
        )
        return FakeChat(model_config.model_name)

    monkeypatch.setattr("app.api.quiz_generation.CredentialResolver", FakeResolver)
    monkeypatch.setattr("app.api.quiz_generation.create_chat_model", fake_create_chat_model)
    monkeypatch.setattr("app.api.quiz_generation.get_hybrid_index", lambda *_a, **_kw: object())
    monkeypatch.setattr("app.api.quiz_generation.AsyncHybridRetriever", lambda _i: object())
    monkeypatch.setattr("app.api.quiz_generation.TavilySearchClient", lambda *_a, **_k: object())
    monkeypatch.setattr("app.api.quiz_generation.WebSearchService", lambda *_a: object())

    services = OwnerScopedQuizServices(Settings(_env_file=None))
    quiz_service = await services.for_owner("owner-1")
    assert quiz_service._model_name == "group/mix-plus"
    assert captured == [
        ("sk-bridge-key", "https://provider.example.invalid/v1", "group/mix-plus", "magpie", 4096)
    ]


@pytest.mark.parametrize(('owner', 'source'), [('alice', 'USER'), ('bob', 'GLOBAL_DEFAULT')])
def test_resolve_model_config_prefers_java_per_owner(owner, source):
    def java_handler(request):
        assert request.url.path == '/internal/ai-models/resolve'
        assert request.url.params['ownerId'] == owner
        assert request.headers['X-Internal-Service-Token'] == 'internal-test'
        return httpx.Response(200, json={
            'configured': True, 'source': source, 'provider': 'Example',
            'baseUrl': 'https://models.example/v1', 'model': f'{source}-model',
            'apiKey': 'synthetic-key', 'maxTokens': 2048,
        })

    settings = Settings(_env_file=None, internal_service_token=SecretStr('internal-test'))
    java = JavaBackendClient(settings, transport=httpx.MockTransport(java_handler))
    config = asyncio.run(CredentialResolver(java, settings).resolve_model_config(owner))
    assert config.model_name == f'{source}-model'
    assert config.api_key.get_secret_value() == 'synthetic-key'
    assert config.max_tokens == 2048
