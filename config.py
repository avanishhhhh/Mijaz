"""
config.py

Centralized configuration for the Personal Music Intelligence System (PMIS).

This module is the single source of truth for:
    * Environment-variable loading and credential validation
    * OpenAI model configuration
    * Filesystem paths (SQLite database, ChromaDB persistence directory)
    * Retrieval / hybrid-search tuning constants
    * Ingestion and enrichment batch/retry settings
    * Smart queue generation defaults
    * Music DNA analytics/clustering defaults
    * YouTube Data API configuration
    * Logging configuration

This module does NOT instantiate any clients, database connections, or
loggers. It only exposes configuration values and constants for other
modules to consume.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Environment loading
# ---------------------------------------------------------------------------

# Load variables from a .env file in the current working directory (if
# present). This is a no-op if no .env file exists, so it is safe to call
# unconditionally at import time.
load_dotenv()


class MissingCredentialError(RuntimeError):
    """Raised when a required credential/environment variable is absent.

    PMIS intentionally fails fast and loudly when required configuration is
    missing, rather than allowing downstream modules to fail later with an
    obscure or misleading error.
    """


def _require_env(var_name: str) -> str:
    """Return the value of a required environment variable.

    Args:
        var_name: Name of the environment variable to read.

    Returns:
        The environment variable's value.

    Raises:
        MissingCredentialError: If the variable is unset or empty.
    """
    from dotenv import load_dotenv
    load_dotenv(override=True)
    value = os.environ.get(var_name)
    if not value:
        raise MissingCredentialError(
            f"Required environment variable '{var_name}' is not set. "
            f"Add it to your .env file or export it in your shell before "
            f"running PMIS."
        )
    return value


def _optional_env(var_name: str, default: str | None = None) -> str | None:
    """Return the value of an optional environment variable, or a default."""
    return os.environ.get(var_name, default)


# ---------------------------------------------------------------------------
# API credentials
# ---------------------------------------------------------------------------
# Credentials are read lazily via functions rather than at import time so
# that importing config.py (e.g. for constants, in tests, or in tooling)
# never fails just because a credential happens to be unset. Modules that
# actually need a credential should call the corresponding function, which
# will raise MissingCredentialError if it is absent.


def get_openai_api_key() -> str:
    """Return the OpenAI API key, raising if it is not configured."""
    return _require_env("OPENAI_API_KEY")


def get_youtube_client_id() -> str:
    """Return the YouTube OAuth client ID, raising if it is not configured."""
    return _require_env("YOUTUBE_CLIENT_ID")


def get_youtube_client_secret() -> str:
    """Return the YouTube OAuth client secret, raising if it is not configured."""
    return _require_env("YOUTUBE_CLIENT_SECRET")


def get_groq_api_key() -> str | None:
    """Return the Groq API key if configured."""
    return _optional_env("GROQ_API_KEY")


YOUTUBE_API_KEY: str | None = _optional_env("YOUTUBE_API_KEY")
OPENAI_API_KEY: str | None = _optional_env("OPENAI_API_KEY")
GROQ_API_KEY: str | None = get_groq_api_key()


# ---------------------------------------------------------------------------
# LLM Provider & Model configuration (Primary: Groq Llama 3, Secondary: OpenAI)
# ---------------------------------------------------------------------------
PRIMARY_LLM_PROVIDER: Final[str] = _optional_env("PRIMARY_LLM_PROVIDER", "groq").lower()
"""Primary LLM provider ('groq' or 'openai'). Defaults to 'groq'."""

GROQ_BASE_URL: Final[str] = _optional_env("GROQ_BASE_URL", "https://api.groq.com/openai/v1") or "https://api.groq.com/openai/v1"
"""Base URL for Groq OpenAI-compatible API."""

GROQ_MODEL: Final[str] = _optional_env("GROQ_MODEL", "llama-3.3-70b-versatile") or "llama-3.3-70b-versatile"
"""Primary Groq model (e.g. 'llama-3.3-70b-versatile' or 'llama-3.1-8b-instant')."""

OPENAI_METADATA_ENRICHMENT_MODEL: Final[str] = "gpt-4o-mini"
"""Model used for LLM-based track metadata enrichment."""

OPENAI_QUERY_PARSING_MODEL: Final[str] = "gpt-4o-mini"
"""Model used for natural-language search/query parsing (ultra low-cost gpt-4o-mini)."""

OPENAI_EMBEDDING_MODEL: Final[str] = "text-embedding-3-small"
"""Model used to generate vector embeddings for semantic search."""

MINIMAL_API_COST_MODE: Final[bool] = _optional_env("PMIS_MINIMAL_COST_MODE", "true").lower() == "true"
"""Flag to enforce minimal API token spending via local caching & rule parsing."""


# ---------------------------------------------------------------------------
# Filesystem paths
# ---------------------------------------------------------------------------
# All paths are resolved relative to this file's location, so PMIS behaves
# consistently regardless of the working directory it is launched from.

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent
"""Root directory of the PMIS project (directory containing this file)."""

DATA_DIR: Final[Path] = PROJECT_ROOT / "data"
"""Directory containing all persisted application data."""

SQLITE_DB_PATH: Final[Path] = DATA_DIR / "metadata.db"
"""Path to the authoritative SQLite metadata database."""

CHROMA_DB_DIR: Final[Path] = DATA_DIR / "chroma_db"
"""Directory used for ChromaDB's persisted vector index (derived data)."""

CHROMA_COLLECTION_NAME: Final[str] = "pmis_tracks"
"""Name of the ChromaDB collection used for track text vector embeddings."""

CHROMA_AUDIO_COLLECTION_NAME: Final[str] = "pmis_audio_texture_vectors"
"""Name of the ChromaDB collection used for 128-dim audio sound texture vectors."""




# ---------------------------------------------------------------------------
# Application constants
# ---------------------------------------------------------------------------

APP_NAME: Final[str] = "Mizaaj — Personal Music Intelligence"
APP_SHORT_NAME: Final[str] = "Mizaaj"


# ---------------------------------------------------------------------------
# Retrieval / hybrid search configuration
# ---------------------------------------------------------------------------

RETRIEVAL_SQL_CANDIDATE_LIMIT: Final[int] = 200
"""Maximum number of candidate tracks pulled from SQLite metadata filtering."""

RETRIEVAL_VECTOR_CANDIDATE_LIMIT: Final[int] = 200
"""Maximum number of candidate tracks pulled from ChromaDB vector search."""

RETRIEVAL_FINAL_RESULT_LIMIT: Final[int] = 20
"""Number of results returned to the caller after hybrid ranking/merging."""

DEFAULT_SEARCH_RESULT_LIMIT: Final[int] = 20
"""Default number of results shown for a user-facing search, absent an
explicit request for a different limit."""

RETRIEVAL_SIMILARITY_METRIC: Final[str] = "cosine"
"""Similarity metric used for vector-search ranking."""


# ---------------------------------------------------------------------------
# Ingestion / enrichment configuration
# ---------------------------------------------------------------------------

METADATA_ENRICHMENT_BATCH_SIZE: Final[int] = 20
"""Maximum number of tracks enriched via LLM calls in a single batch."""

EMBEDDING_BATCH_SIZE: Final[int] = 100
"""Maximum number of texts embedded in a single OpenAI embeddings call."""

INGESTION_RETRY_COUNT: Final[int] = 1
"""Number of retry attempts for a failed ingestion/enrichment/embedding call."""

INGESTION_REQUEST_TIMEOUT_SECONDS: Final[int] = 5
"""Timeout, in seconds, applied to individual external API requests during
ingestion (yt-dlp extraction, OpenAI calls, YouTube API calls)."""

MAX_PLAYLIST_IMPORT_TRACKS: Final[int] = 5000
"""Upper bound on the number of tracks that may be imported from a single
playlist in one ingestion run."""


# ---------------------------------------------------------------------------
# Smart queue generation configuration
# ---------------------------------------------------------------------------

DEFAULT_QUEUE_DURATION_MINUTES: Final[int] = 60
"""Default target duration, in minutes, for a generated smart queue."""

MIN_QUEUE_DURATION_MINUTES: Final[int] = 5
"""Minimum allowed target duration, in minutes, for a smart queue."""

MAX_QUEUE_DURATION_MINUTES: Final[int] = 480
"""Maximum allowed target duration, in minutes, for a smart queue."""

DEFAULT_QUEUE_SIZE: Final[int] = 25
"""Default number of tracks in a generated smart queue, used when duration-
based sizing is not applicable."""

QUEUE_TRANSITION_SMOOTHING_ENABLED: Final[bool] = True
"""Whether queue optimization should smooth transitions between tracks
(e.g. by tempo/energy) when ordering the final queue."""


# ---------------------------------------------------------------------------
# Analytics / Music DNA clustering configuration
# ---------------------------------------------------------------------------

MIN_TRACKS_FOR_CLUSTERING: Final[int] = 30
"""Minimum number of tracks required in the library before Music DNA
clustering is attempted."""

MIN_CLUSTERS: Final[int] = 2
"""Minimum number of clusters that may be requested/computed."""

MAX_CLUSTERS: Final[int] = 15
"""Maximum number of clusters that may be requested/computed."""

DEFAULT_CLUSTER_COUNT: Final[int] = 5
"""Default cluster count used when the caller does not specify one. This is
a default only; callers may request any value between MIN_CLUSTERS and
MAX_CLUSTERS."""

CLUSTERING_RANDOM_SEED: Final[int] = 42
"""Random seed used for clustering algorithms to ensure reproducible
Music DNA results across runs."""


# ---------------------------------------------------------------------------
# YouTube configuration
# ---------------------------------------------------------------------------

YOUTUBE_API_SERVICE_NAME: Final[str] = "youtube"
"""Service name used when building the YouTube Data API client."""

YOUTUBE_API_VERSION: Final[str] = "v3"
"""YouTube Data API version used by PMIS."""

YOUTUBE_OAUTH_SCOPES: Final[list[str]] = [
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
]
"""OAuth scopes requested when authorizing YouTube Data API access."""

YOUTUBE_TOKEN_STORAGE_PATH: Final[Path] = DATA_DIR / "youtube_token.json"
"""Path where the YouTube OAuth token is persisted after authorization."""

YOUTUBE_API_REQUEST_TIMEOUT_SECONDS: Final[int] = 30
"""Timeout, in seconds, applied to individual YouTube Data API requests."""

YOUTUBE_API_MAX_RESULTS_PER_PAGE: Final[int] = 50
"""Maximum number of items requested per page in paginated YouTube Data API
calls (playlist items, etc.)."""


# ---------------------------------------------------------------------------
# Logging configuration
# ---------------------------------------------------------------------------
# These values are consumed by a separate logger.py, which is responsible
# for actually configuring Python's logging module.

LOG_LEVEL: Final[str] = _optional_env("PMIS_LOG_LEVEL", "INFO") or "INFO"
"""Application-wide log level, overridable via the PMIS_LOG_LEVEL
environment variable."""

LOG_FORMAT: Final[str] = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
"""Standard log message format used across PMIS."""

LOG_DIR: Final[Path] = PROJECT_ROOT / "logs"
"""Directory where log files are written, if file logging is enabled."""
