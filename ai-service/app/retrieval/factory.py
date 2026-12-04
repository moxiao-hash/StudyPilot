"""Share the Qdrant client between material processing and retrieval."""

from functools import lru_cache

from pydantic import SecretStr

from app.retrieval.hybrid_index import QdrantHybridIndex


@lru_cache
def get_hybrid_index(
    path: str,
    cache_dir: str | None = None,
    *,
    qdrant_url: str = "",
    api_key: SecretStr = SecretStr(""),
    timeout: float = 10.0,
) -> QdrantHybridIndex:
    if qdrant_url:
        return QdrantHybridIndex.remote(qdrant_url, api_key.get_secret_value() or None, cache_dir, timeout)
    return QdrantHybridIndex.persistent(path, cache_dir)
