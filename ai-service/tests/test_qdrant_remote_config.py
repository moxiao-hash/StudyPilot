from unittest.mock import patch

from app.core.settings import Settings
from app.retrieval.factory import get_hybrid_index
from app.retrieval.hybrid_index import QdrantHybridIndex


def test_remote_settings_flow_to_qdrant_client(monkeypatch) -> None:
    monkeypatch.setenv("QDRANT_URL", "http://qdrant:6333")
    monkeypatch.setenv("QDRANT_API_KEY", "test-key")
    monkeypatch.setenv("QDRANT_TIMEOUT_SECONDS", "2.5")
    settings = Settings(_env_file=None)
    with (
        patch("app.retrieval.hybrid_index.QdrantClient") as client,
        patch("app.retrieval.hybrid_index.FastEmbedProvider"),
    ):
        assert isinstance(get_hybrid_index(
            "unused", qdrant_url=settings.qdrant_url,
            api_key=settings.qdrant_api_key, timeout=settings.qdrant_timeout_seconds,
        ), QdrantHybridIndex)
        client.assert_called_once_with(url="http://qdrant:6333", api_key="test-key", timeout=2.5)
    get_hybrid_index.cache_clear()


def test_empty_url_uses_local_path(tmp_path) -> None:
    path = str(tmp_path / "qdrant")
    with (
        patch("app.retrieval.hybrid_index.QdrantClient") as client,
        patch("app.retrieval.hybrid_index.FastEmbedProvider"),
    ):
        assert isinstance(get_hybrid_index(path), QdrantHybridIndex)
        client.assert_called_once_with(path=path, force_disable_check_same_thread=True)
    get_hybrid_index.cache_clear()
