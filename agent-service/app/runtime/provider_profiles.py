"""CC Switch-style custom LLM provider & per-model parameter configuration.

Each provider profile holds:
- id, name, baseUrl (must start with https://)
- activeModelId
- models: list of per-model objects, each with its OWN:
  - id (model identifier)
  - reasoningEffort ('off' | 'low' | 'high' | 'max')
  - contextWindow (int)
  - maxTokens (int)

API keys are held strictly in process memory (never written to provider_profiles.json
or returned to the browser).
"""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from app.runtime.secret_store import DevEphemeralSecretStore

VALID_REASONING_EFFORTS = ("off", "low", "high", "max")
MIN_CONTEXT_WINDOW = 4096
MAX_CONTEXT_WINDOW = 2_000_000
MIN_MAX_TOKENS = 256
MAX_MAX_TOKENS = 65536


def normalize_https_base_url(raw: str) -> str:
    text = (raw or "").strip().rstrip("/")
    parsed = urlsplit(text)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("请求链接必须以 https:// 开头，且为合法域名地址")
    if parsed.query or parsed.fragment:
        raise ValueError("请求链接不能包含查询参数或锚点")
    return text


def mask_api_key(key: str | None) -> str | None:
    if not key:
        return None
    trimmed = key.strip()
    if len(trimmed) <= 8:
        return "••••"
    return f"{trimmed[:3]}••••{trimmed[-4:]}"


def _normalize_effort(value: str | None) -> str:
    effort = str(value or "off").strip().lower()
    if effort == "medium":
        effort = "high"
    if effort not in VALID_REASONING_EFFORTS:
        raise ValueError(f"思考强度仅支持：{', '.join(VALID_REASONING_EFFORTS)}")
    return effort


def normalize_model_entry(item: dict | str, *, fallback_effort: str = "off", fallback_ctx: int = 128000, fallback_max: int = 4096) -> dict:
    if isinstance(item, str):
        mid = item.strip()
        if not mid or len(mid) > 160:
            raise ValueError("模型 ID 不能为空且不超过 160 字")
        return {
            "id": mid,
            "reasoningEffort": _normalize_effort(fallback_effort),
            "contextWindow": int(fallback_ctx),
            "maxTokens": int(fallback_max),
        }
    if not isinstance(item, dict):
        raise ValueError("模型配置项格式无效")
    mid = str(item.get("id", "")).strip()
    if not mid or len(mid) > 160:
        raise ValueError("模型 ID 不能为空且不超过 160 字")
    effort = _normalize_effort(item.get("reasoningEffort", fallback_effort))
    ctx = int(item.get("contextWindow", fallback_ctx))
    max_tok = int(item.get("maxTokens", fallback_max))
    if not (MIN_CONTEXT_WINDOW <= ctx <= MAX_CONTEXT_WINDOW):
        raise ValueError(f"模型 {mid} 的上下文窗口需在 {MIN_CONTEXT_WINDOW}～{MAX_CONTEXT_WINDOW} 之间")
    if not (MIN_MAX_TOKENS <= max_tok <= MAX_MAX_TOKENS):
        raise ValueError(f"模型 {mid} 的最大输出 Token 需在 {MIN_MAX_TOKENS}～{MAX_MAX_TOKENS} 之间")
    return {
        "id": mid,
        "reasoningEffort": effort,
        "contextWindow": ctx,
        "maxTokens": max_tok,
    }


class ProviderProfileStore:
    """Thread-safe per-owner provider & per-model profile store."""

    def __init__(self, state_dir: Path, secret_store: DevEphemeralSecretStore) -> None:
        self._path = Path(state_dir) / "provider_profiles.json"
        self._secret_store = secret_store
        self._provider_keys: dict[str, str] = {}
        self._lock = threading.Lock()
        self._owners: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._owners = raw
                self._migrate_all()
        except Exception:
            self._owners = {}

    def _is_legacy_default_deepseek(self, profile: dict) -> bool:
        return (
            profile.get("id") == "deepseek-default"
            and profile.get("name") == "DeepSeek 官方"
            and profile.get("baseUrl") == "https://api.deepseek.com"
        )

    def _migrate_all(self) -> None:
        changed = False
        for bucket in self._owners.values():
            if not isinstance(bucket, dict):
                continue
            raw_profiles = bucket.get("profiles") or []
            kept_profiles = []
            for profile in raw_profiles:
                if not isinstance(profile, dict):
                    changed = True
                    continue
                if self._is_legacy_default_deepseek(profile):
                    changed = True
                    continue
                fb_effort = profile.pop("reasoningEffort", "off")
                fb_ctx = int(profile.pop("contextWindow", 128000))
                fb_max = int(profile.pop("maxTokens", 4096))
                raw_models = profile.get("models") or []
                migrated = []
                seen = set()
                for entry in raw_models:
                    try:
                        norm = normalize_model_entry(entry, fallback_effort=fb_effort, fallback_ctx=fb_ctx, fallback_max=fb_max)
                    except ValueError:
                        continue
                    if norm["id"] not in seen:
                        seen.add(norm["id"])
                        migrated.append(norm)
                if raw_models != migrated:
                    profile["models"] = migrated
                    changed = True
                kept_profiles.append(profile)
            if len(kept_profiles) != len(raw_profiles):
                bucket["profiles"] = kept_profiles
            profile_ids = {p["id"] for p in kept_profiles if isinstance(p, dict) and p.get("id")}
            active_id = bucket.get("activeProviderId") or ""
            if active_id not in profile_ids:
                bucket["activeProviderId"] = kept_profiles[0]["id"] if kept_profiles else ""
                changed = True
        if changed:
            self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._owners, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def _secret_key(self, owner: str, profile_id: str) -> str:
        return f"provider:{owner}:{profile_id}"

    def _set_provider_key(self, owner: str, profile_id: str, key: str) -> None:
        clean = key.strip()
        if len(clean) < 8 or len(clean) > 256 or any(ch.isspace() for ch in clean):
            raise ValueError("API Key 格式无效（长度需 8～256 位且不能包含空白字符）")
        self._provider_keys[self._secret_key(owner, profile_id)] = clean

    def _get_provider_key(self, owner: str, profile_id: str) -> str | None:
        return self._provider_keys.get(self._secret_key(owner, profile_id))

    def _clear_provider_key(self, owner: str, profile_id: str) -> None:
        self._provider_keys.pop(self._secret_key(owner, profile_id), None)

    def _ensure_owner(self, owner: str) -> dict:
        bucket = self._owners.get(owner)
        if not isinstance(bucket, dict):
            bucket = {
                "activeProviderId": "",
                "profiles": [],
            }
            self._owners[owner] = bucket
            self._save()
        else:
            bucket.setdefault("profiles", [])
            bucket.setdefault("activeProviderId", "")
        return bucket

    def _sync_active_owner_secret(self, owner: str, active_id: str) -> None:
        if active_id:
            key = self._get_provider_key(owner, active_id)
            if key:
                with self._secret_store._lock:
                    self._secret_store._keys[owner] = key
                return
        self._secret_store.clear_key(owner)

    def _view(self, owner: str, item: dict) -> dict:
        pid = item["id"]
        key = self._get_provider_key(owner, pid)
        if not key and pid == self._owners.get(owner, {}).get("activeProviderId"):
            key = self._secret_store.get_key(owner)
        models = [normalize_model_entry(m) for m in (item.get("models") or [])]
        active_model = item.get("activeModel") or (models[0]["id"] if models else "")
        return {
            "id": pid,
            "name": item["name"],
            "baseUrl": item["baseUrl"],
            "activeModel": active_model,
            "models": models,
            "keyConfigured": bool(key),
            "keyMask": mask_api_key(key),
        }

    def has_owner_config(self, owner: str) -> bool:
        with self._lock:
            bucket = self._owners.get(owner)
            return bool(isinstance(bucket, dict) and bucket.get("profiles"))

    def list_profiles(self, owner: str) -> dict:
        with self._lock:
            bucket = self._ensure_owner(owner)
            return {
                "activeProviderId": bucket["activeProviderId"],
                "providers": [self._view(owner, item) for item in bucket["profiles"]],
            }

    def get_active_runtime_config(self, owner: str) -> dict | None:
        with self._lock:
            bucket = self._ensure_owner(owner)
            if not bucket["profiles"]:
                return None
            active_id = bucket["activeProviderId"]
            item = next((p for p in bucket["profiles"] if p["id"] == active_id), bucket["profiles"][0])
            models = [normalize_model_entry(m) for m in (item.get("models") or [])]
            active_id_model = item.get("activeModel") or (models[0]["id"] if models else "")
            model_cfg = next((m for m in models if m["id"] == active_id_model), None) or {
                "id": active_id_model,
                "reasoningEffort": "off",
                "contextWindow": 128000,
                "maxTokens": 4096,
            }
            key = self._get_provider_key(owner, item["id"]) or self._secret_store.get_key(owner)
            return {
                "id": item["id"],
                "name": item["name"],
                "baseUrl": item["baseUrl"],
                "model": model_cfg["id"],
                "reasoningEffort": model_cfg["reasoningEffort"],
                "contextWindow": model_cfg["contextWindow"],
                "maxTokens": model_cfg["maxTokens"],
                "apiKey": key,
            }

    def upsert_profile(
        self,
        owner: str,
        *,
        profile_id: str | None = None,
        name: str,
        base_url: str,
        active_model: str,
        models: list | None = None,
        api_key: str | None = None,
        clear_key: bool = False,
        activate: bool = False,
    ) -> dict:
        clean_name = (name or "").strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("提供商名称不能为空且不超过 80 字")
        clean_url = normalize_https_base_url(base_url)

        clean_models: list[dict] = []
        seen: set[str] = set()
        for entry in (models or []):
            norm = normalize_model_entry(entry)
            if norm["id"] not in seen:
                seen.add(norm["id"])
                clean_models.append(norm)

        clean_active = (active_model or "").strip()
        if not clean_active and clean_models:
            clean_active = clean_models[0]["id"]
        if not clean_active or len(clean_active) > 160:
            raise ValueError("请至少添加一个模型并选择当前使用的模型")
        if clean_active not in seen:
            clean_models.insert(0, normalize_model_entry(clean_active))

        with self._lock:
            bucket = self._ensure_owner(owner)
            pid = (profile_id or "").strip() or f"provider-{secrets.token_hex(4)}"
            existing = next((p for p in bucket["profiles"] if p["id"] == pid), None)
            base_url_changed = existing is not None and existing.get("baseUrl") != clean_url
            record = {
                "id": pid,
                "name": clean_name,
                "baseUrl": clean_url,
                "activeModel": clean_active,
                "models": clean_models,
            }
            if existing is not None:
                existing.clear()
                existing.update(record)
            else:
                bucket["profiles"].append(record)

            if clear_key:
                self._clear_provider_key(owner, pid)
            elif api_key is not None and api_key.strip():
                self._set_provider_key(owner, pid, api_key)
            elif base_url_changed:
                self._clear_provider_key(owner, pid)

            if activate or not bucket.get("activeProviderId") or (existing is None and len(bucket["profiles"]) == 1):
                bucket["activeProviderId"] = pid

            if bucket["activeProviderId"] == pid:
                self._sync_active_owner_secret(owner, pid)

            self._save()
            return {
                "activeProviderId": bucket["activeProviderId"],
                "provider": self._view(owner, record),
                "providers": [self._view(owner, item) for item in bucket["profiles"]],
            }

    def activate_profile(self, owner: str, profile_id: str) -> dict:
        with self._lock:
            bucket = self._ensure_owner(owner)
            target = next((p for p in bucket["profiles"] if p["id"] == profile_id), None)
            if target is None:
                raise KeyError("模型提供商不存在")
            bucket["activeProviderId"] = profile_id
            self._sync_active_owner_secret(owner, profile_id)
            self._save()
            return {
                "activeProviderId": bucket["activeProviderId"],
                "providers": [self._view(owner, item) for item in bucket["profiles"]],
            }

    def delete_profile(self, owner: str, profile_id: str) -> dict:
        with self._lock:
            bucket = self._ensure_owner(owner)
            remaining = [p for p in bucket["profiles"] if p["id"] != profile_id]
            if len(remaining) == len(bucket["profiles"]):
                raise KeyError("模型提供商不存在")
            bucket["profiles"] = remaining
            self._clear_provider_key(owner, profile_id)
            if not remaining:
                bucket["activeProviderId"] = ""
                self._secret_store.clear_key(owner)
            elif bucket["activeProviderId"] == profile_id:
                bucket["activeProviderId"] = remaining[0]["id"]
                self._sync_active_owner_secret(owner, bucket["activeProviderId"])
            self._save()
            return {
                "activeProviderId": bucket["activeProviderId"],
                "providers": [self._view(owner, item) for item in bucket["profiles"]],
            }

    def fetch_remote_models_direct(
        self,
        owner: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        provider_id: str | None = None,
    ) -> dict:
        resolved_url = (base_url or "").strip()
        resolved_key = (api_key or "").strip()
        url_matches_saved = True
        with self._lock:
            bucket = self._ensure_owner(owner)
            if provider_id:
                target = next((p for p in bucket["profiles"] if p["id"] == provider_id), None)
                if target is not None:
                    if resolved_url:
                        normalized = normalize_https_base_url(resolved_url)
                        url_matches_saved = (normalized == target["baseUrl"])
                    else:
                        resolved_url = target["baseUrl"]
                        url_matches_saved = True
                    if not resolved_key and url_matches_saved:
                        resolved_key = self._get_provider_key(owner, provider_id) or ""
                        if not resolved_key and bucket["activeProviderId"] == provider_id:
                            resolved_key = self._secret_store.get_key(owner) or ""

        clean_url = normalize_https_base_url(resolved_url)
        if not resolved_key:
            if not url_matches_saved:
                raise ValueError("请求链接已变更，请重新填写 API Key 后再获取模型列表")
            raise ValueError("请先填写或保存 API Key，再自动获取模型列表")

        # Try OpenAI-compatible /v1/models first when base_url doesn't end with /v1, then /models
        candidates: list[str] = []
        if clean_url.endswith("/v1"):
            candidates.append(f"{clean_url}/models")
        else:
            candidates.append(f"{clean_url}/v1/models")
            candidates.append(f"{clean_url}/models")

        fetched: list[str] = []
        resolved_endpoint = candidates[0]
        last_error = "无法获取远端模型列表"
        for url in candidates:
            req = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {resolved_key}",
                    "Accept": "application/json",
                    "User-Agent": "StudyPilot-AgentService/1.0",
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    raw_body = resp.read().decode("utf-8", errors="replace")
                    payload = json.loads(raw_body)
                rows = payload.get("data") if isinstance(payload, dict) else payload
                if isinstance(rows, list):
                    for item in rows:
                        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip():
                            mid = item["id"].strip()
                            if mid not in fetched:
                                fetched.append(mid)
                        elif isinstance(item, str) and item.strip():
                            mid = item.strip()
                            if mid not in fetched:
                                fetched.append(mid)
                if fetched:
                    resolved_endpoint = url
                    break
                last_error = f"{url} 返回了空模型列表"
            except urllib.error.HTTPError as exc:
                last_error = f"请求 {url} 返回 HTTP {exc.code}"
                if exc.code in (401, 403):
                    raise ValueError(f"API Key 鉴权失败（HTTP {exc.code}），请核对 Key 是否正确") from exc
            except Exception as exc:
                last_error = f"请求 {url} 失败：{exc}"

        if not fetched:
            raise ValueError(last_error)

        fetched.sort()
        suggested_base_url = clean_url
        if resolved_endpoint.endswith("/v1/models") and not clean_url.endswith("/v1"):
            suggested_base_url = f"{clean_url}/v1"
        return {
            "fetchedCount": len(fetched),
            "models": fetched,
            "resolvedEndpoint": resolved_endpoint,
            "suggestedBaseUrl": suggested_base_url,
        }
