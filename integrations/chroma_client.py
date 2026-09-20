"""
integrations/chroma_client.py

Centralized, thread-safe ChromaDB client factory for PMIS.
Provides singleton caching and robust error recovery across Uvicorn / FastAPI worker threads.
"""

from __future__ import annotations

import threading
from typing import Any
from pathlib import Path

import config
from logger import get_logger

logger = get_logger(__name__)

_client_lock = threading.Lock()
_cached_clients: dict[str, Any] = {}


def get_chroma_client(path: str | Path | None = None) -> Any:
    """Retrieve or create a cached, thread-safe chromadb PersistentClient."""
    target_path = str(path or config.CHROMA_DB_DIR)

    with _client_lock:
        if target_path in _cached_clients:
            return _cached_clients[target_path]

        import chromadb
        from chromadb.config import Settings

        try:
            settings = Settings(
                anonymized_telemetry=False,
                is_persistent=True,
                allow_reset=True,
            )
            client = chromadb.PersistentClient(path=target_path, settings=settings)
            _cached_clients[target_path] = client
            return client
        except Exception as exc:
            logger.warning(
                "Failed to initialize chromadb PersistentClient with Settings at %s: %s; retrying standard PersistentClient.",
                target_path,
                exc,
            )
            try:
                client = chromadb.PersistentClient(path=target_path)
                _cached_clients[target_path] = client
                return client
            except Exception as final_exc:
                logger.error("Failed to connect to ChromaDB at %s: %s", target_path, final_exc)
                raise


def get_or_create_collection(
    collection_name: str | None = None,
    path: str | Path | None = None,
    metadata: dict[str, Any] | None = None,
) -> Any:
    """Safely get or create a collection from the centralized ChromaDB client."""
    name = collection_name or config.CHROMA_COLLECTION_NAME
    client = get_chroma_client(path=path)
    col_metadata = metadata or {"hnsw:space": config.RETRIEVAL_SIMILARITY_METRIC}
    return client.get_or_create_collection(name=name, metadata=col_metadata)
