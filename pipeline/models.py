"""
pipeline/models.py

Data models for the PMIS ingestion pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class IngestionProgress:
    """Canonical real-time progress model for PMIS playlist ingestion.

    Maintains accurate pipeline metrics and stage indicators populated
    strictly by actual backend events during fetching, deduplication,
    AI metadata enrichment, and database indexing.
    """

    status: str = "idle"  # "idle" | "running" | "complete" | "error"
    stage: str = "pending"  # "pending" | "fetching" | "deduplication" | "enrichment" | "indexing" | "complete" | "error"
    playlist_name: str = ""

    total_tracks: int = 0
    tracks_found: int = 0

    duplicates_removed: int = 0
    unique_tracks: int = 0

    enriched_tracks: int = 0
    saved_tracks: int = 0
    skipped_tracks: int = 0

    # Currently processing track
    current_track: str = ""
    current_artist: str = ""

    # Last successfully enriched track metadata
    last_enriched_track: str = ""
    last_enriched_artist: str = ""
    last_enriched_metadata: dict[str, Any] = field(default_factory=dict)

    # Monotonic truthful progress value in range [0.0, 1.0]
    progress: float = 0.0

    # Recent activity event log (capped at 5 entries)
    recent_activity: list[str] = field(default_factory=list)

    error_message: str | None = None
