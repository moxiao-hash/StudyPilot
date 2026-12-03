from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.runtime.provider_profiles import ProviderProfileStore
from app.runtime.secret_store import DevEphemeralSecretStore


def _make_store(tmp_path: Path) -> tuple[ProviderProfileStore, DevEphemeralSecretStore]:
    secret_store = DevEphemeralSecretStore()
    return ProviderProfileStore(state_dir=tmp_path, secret_store=secret_store), secret_store


def test_fresh_owner_has_no_default_deepseek_profile(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path)

    listed = store.list_profiles("owner-a")
    assert listed["activeProviderId"] == ""
    assert listed["providers"] == []
    assert store.has_owner_config("owner-a") is False
    assert store.get_active_runtime_config("owner-a") is None


def test_legacy_default_deepseek_is_stripped_while_preserving_custom_provider(tmp_path: Path) -> None:
    profiles_file = tmp_path / "provider_profiles.json"
    profiles_file.write_text(
        json.dumps(
            {
                "owner-a": {
                    "activeProviderId": "provider-custom-1",
                    "profiles": [
                        {
                            "id": "deepseek-default",
                            "name": "DeepSeek 官方",
                            "baseUrl": "https://api.deepseek.com",
                            "activeModel": "deepseek-chat",
                            "models": [
                                {"id": "deepseek-chat", "reasoningEffort": "off", "contextWindow": 65536, "maxTokens": 4096},
                            ],
                        },
                        {
                            "id": "provider-custom-1",
                            "name": "magpie",
                            "baseUrl": "https://provider.example.invalid/v1",
                            "activeModel": "group/mix-plus",
                            "models": [
                                {"id": "group/mix-plus", "reasoningEffort": "low", "contextWindow": 128000, "maxTokens": 4096},
                            ],
                        },
                    ],
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    store, _ = _make_store(tmp_path)
    listed = store.list_profiles("owner-a")
    assert listed["activeProviderId"] == "provider-custom-1"
    assert [p["name"] for p in listed["providers"]] == ["magpie"]
    assert store.has_owner_config("owner-a") is True


def test_legacy_only_default_deepseek_becomes_empty_on_load(tmp_path: Path) -> None:
    profiles_file = tmp_path / "provider_profiles.json"
    profiles_file.write_text(
        json.dumps(
            {
                "owner-a": {
                    "activeProviderId": "deepseek-default",
                    "profiles": [
                        {
                            "id": "deepseek-default",
                            "name": "DeepSeek 官方",
                            "baseUrl": "https://api.deepseek.com",
                            "activeModel": "deepseek-chat",
                            "models": [
                                {"id": "deepseek-chat", "reasoningEffort": "off", "contextWindow": 65536, "maxTokens": 4096},
                            ],
                        }
                    ],
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    store, _ = _make_store(tmp_path)
    listed = store.list_profiles("owner-a")
    assert listed["activeProviderId"] == ""
    assert listed["providers"] == []
    assert store.has_owner_config("owner-a") is False


def test_upsert_and_delete_all_providers(tmp_path: Path) -> None:
    store, secret_store = _make_store(tmp_path)

    first = store.upsert_profile(
        "owner-a",
        name="自建网关A",
        base_url="https://gateway-a.example.com/v1",
        active_model="model-a",
        models=[{"id": "model-a", "reasoningEffort": "low", "contextWindow": 128000, "maxTokens": 4096}],
        api_key="sk-secret-aaa-1234",
        activate=True,
    )
    first_id = first["provider"]["id"]
    assert first["activeProviderId"] == first_id
    assert secret_store.get_key("owner-a") == "sk-secret-aaa-1234"

    second = store.upsert_profile(
        "owner-a",
        name="自建网关B",
        base_url="https://gateway-b.example.com/v1",
        active_model="model-b",
        models=[{"id": "model-b", "reasoningEffort": "high", "contextWindow": 128000, "maxTokens": 4096}],
        api_key="sk-secret-bbb-5678",
        activate=True,
    )
    second_id = second["provider"]["id"]
    assert second["activeProviderId"] == second_id
    assert secret_store.get_key("owner-a") == "sk-secret-bbb-5678"

    # Deleting active provider B falls back to A and syncs A's key
    after_first_delete = store.delete_profile("owner-a", second_id)
    assert after_first_delete["activeProviderId"] == first_id
    assert [p["id"] for p in after_first_delete["providers"]] == [first_id]
    assert secret_store.get_key("owner-a") == "sk-secret-aaa-1234"

    # Deleting the last remaining provider A succeeds and clears secrets
    after_last_delete = store.delete_profile("owner-a", first_id)
    assert after_last_delete["activeProviderId"] == ""
    assert after_last_delete["providers"] == []
    assert store.has_owner_config("owner-a") is False
    assert secret_store.get_key("owner-a") is None

    with pytest.raises(KeyError):
        store.delete_profile("owner-a", "non-existent")


def test_changing_base_url_clears_stored_key_and_blocks_fetch_reuse(tmp_path: Path) -> None:
    store, secret_store = _make_store(tmp_path)

    saved = store.upsert_profile(
        "owner-a",
        name="自建网关",
        base_url="https://legit.example.com/v1",
        active_model="model-1",
        models=[{"id": "model-1", "reasoningEffort": "off", "contextWindow": 128000, "maxTokens": 4096}],
        api_key="sk-legit-key-9999",
        activate=True,
    )
    pid = saved["provider"]["id"]
    assert saved["provider"]["keyConfigured"] is True
    assert secret_store.get_key("owner-a") == "sk-legit-key-9999"

    # Fetching models with a different base_url must NOT reuse the stored key
    with pytest.raises(ValueError, match="请求链接已变更"):
        store.fetch_remote_models_direct(
            "owner-a",
            base_url="https://attacker.example.com/v1",
            provider_id=pid,
        )

    # Updating baseUrl without supplying a new api_key clears the old stored key
    updated = store.upsert_profile(
        "owner-a",
        profile_id=pid,
        name="自建网关",
        base_url="https://other.example.com/v1",
        active_model="model-1",
        models=[{"id": "model-1", "reasoningEffort": "off", "contextWindow": 128000, "maxTokens": 4096}],
        activate=True,
    )
    assert updated["provider"]["keyConfigured"] is False
    assert secret_store.get_key("owner-a") is None

    # Updating baseUrl WITH a new api_key stores the new key
    updated_with_key = store.upsert_profile(
        "owner-a",
        profile_id=pid,
        name="自建网关",
        base_url="https://other.example.com/v1",
        active_model="model-1",
        models=[{"id": "model-1", "reasoningEffort": "off", "contextWindow": 128000, "maxTokens": 4096}],
        api_key="sk-new-key-1111",
        activate=True,
    )
    assert updated_with_key["provider"]["keyConfigured"] is True
    assert secret_store.get_key("owner-a") == "sk-new-key-1111"
