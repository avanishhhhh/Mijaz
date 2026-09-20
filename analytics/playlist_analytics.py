"""
analytics/playlist_analytics.py

Playlist-scoped analytics module for PMIS 2.0 (Phase 3).

This module provides deterministic, read-only analytics over a specific playlist.
It reuses the library analytics architecture (`analytics.library_analytics`)
and repository layer (`database.repositories`) to aggregate playlist metrics
without raw SQL or side-effects.

Architectural boundaries:
    - Reads playlist tracks via `database.repositories.get_playlist_tracks`.
    - Delegates core distribution and metric calculations to `analytics.library_analytics`.
    - Returns typed, immutable dataclasses.
    - Read-only: never mutates tracks, playlists, membership rows, or vector stores.
    - Handles empty playlists, missing metadata, and invalid playlist IDs gracefully.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import database.repositories as repositories
from analytics.library_analytics import LibraryAnalytics, analyze_library
from database.models import Track
from logger import get_logger

logger = get_logger(__name__)


def _format_total_duration(total_seconds: int) -> str:
    """Format total duration in seconds into human-readable summary (e.g., '2h 38m' or '45m')."""
    if total_seconds <= 0:
        return "0m"
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


@dataclass(frozen=True)
class PlaylistAnalyticsResult:
    """Immutable, typed analytics summary for a single playlist.

    Attributes:
        playlist_id: Internal integer ID of the playlist.
        playlist_name: Name of the playlist.
        total_tracks: Total number of tracks in the playlist.
        total_duration_seconds: Sum of track durations in seconds.
        formatted_duration: Human-readable total duration (e.g., "2h 38m").
        unique_artists: Count of unique primary artists.
        unique_genres: Count of unique genres.
        unique_languages: Count of unique languages.
        unique_eras: Count of unique era/decades.
        top_artist: Most frequent artist name, or None if insufficient data.
        top_genre: Most frequent genre, or None if insufficient data.
        top_language: Most frequent language, or None if insufficient data.
        top_mood: Most frequent mood, or None if insufficient data.
        top_era: Most frequent era/decade, or None if insufficient data.
        artist_distribution: Track counts per primary artist.
        genre_distribution: Track counts per genre.
        language_distribution: Track counts per language.
        mood_distribution: Track counts per mood.
        era_distribution: Track counts per era/decade.
        metadata_coverage_ratio: Ratio of populated metadata fields across evaluated fields (0.0 to 1.0).
        library_analytics: Raw underlying LibraryAnalytics object.
    """

    playlist_id: int
    playlist_name: str
    total_tracks: int
    total_duration_seconds: int
    formatted_duration: str
    unique_artists: int
    unique_genres: int
    unique_languages: int
    unique_eras: int
    top_artist: str | None
    top_genre: str | None
    top_language: str | None
    top_mood: str | None
    top_era: str | None
    artist_distribution: dict[str, int]
    genre_distribution: dict[str, int]
    language_distribution: dict[str, int]
    mood_distribution: dict[str, int]
    era_distribution: dict[str, int]
    metadata_coverage_ratio: float
    library_analytics: LibraryAnalytics

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-serializable dictionary representation."""
        return {
            "playlist_id": self.playlist_id,
            "playlist_name": self.playlist_name,
            "total_tracks": self.total_tracks,
            "total_duration_seconds": self.total_duration_seconds,
            "formatted_duration": self.formatted_duration,
            "unique_artists": self.unique_artists,
            "unique_genres": self.unique_genres,
            "unique_languages": self.unique_languages,
            "unique_eras": self.unique_eras,
            "top_artist": self.top_artist,
            "top_genre": self.top_genre,
            "top_language": self.top_language,
            "top_mood": self.top_mood,
            "top_era": self.top_era,
            "artist_distribution": dict(self.artist_distribution),
            "genre_distribution": dict(self.genre_distribution),
            "language_distribution": dict(self.language_distribution),
            "mood_distribution": dict(self.mood_distribution),
            "era_distribution": dict(self.era_distribution),
            "metadata_coverage_ratio": round(self.metadata_coverage_ratio, 4),
        }


def analyze_playlist(
    playlist_id: int,
    tracks: list[Track] | None = None,
    playlist_name: str | None = None,
) -> PlaylistAnalyticsResult:
    """Compute deterministic, playlist-scoped analytics for a given playlist ID.

    Args:
        playlist_id: Positive integer internal playlist ID.
        tracks: Optional pre-fetched list of Track objects. If None, retrieved via repository.
        playlist_name: Optional playlist name override. If None, retrieved via repository.

    Returns:
        PlaylistAnalyticsResult with deterministic facts and distribution metrics.

    Raises:
        ValueError: If playlist_id is invalid.
    """
    if not isinstance(playlist_id, int) or playlist_id <= 0:
        raise ValueError(f"playlist_id must be a positive integer, got: {playlist_id}")

    # Fetch tracks via repository if not provided
    if tracks is None:
        try:
            tracks_to_analyze = repositories.get_playlist_tracks(playlist_id)
        except Exception:
            logger.exception("Failed to retrieve playlist tracks for playlist_id=%d", playlist_id)
            tracks_to_analyze = []
    else:
        tracks_to_analyze = tracks

    # Fetch playlist name if not provided
    if playlist_name is None:
        try:
            playlists = repositories.list_playlists()
            match_pl = next((p for p in playlists if p.playlist_id == playlist_id), None)
            playlist_name = match_pl.playlist_name if match_pl else f"Playlist #{playlist_id}"
        except Exception:
            logger.exception("Failed to look up playlist name for playlist_id=%d", playlist_id)
            playlist_name = f"Playlist #{playlist_id}"

    # Delegate core calculations to deterministic library analytics
    lib_analytics = analyze_library(tracks_to_analyze)

    total_sec = lib_analytics.total_duration_seconds
    dur_str = _format_total_duration(total_sec)

    metadata_coverage = lib_analytics.metadata_completeness.overall_completeness_ratio

    return PlaylistAnalyticsResult(
        playlist_id=playlist_id,
        playlist_name=playlist_name,
        total_tracks=lib_analytics.total_tracks,
        total_duration_seconds=total_sec,
        formatted_duration=dur_str,
        unique_artists=lib_analytics.unique_artists,
        unique_genres=lib_analytics.unique_genres,
        unique_languages=lib_analytics.unique_languages,
        unique_eras=lib_analytics.unique_eras,
        top_artist=lib_analytics.most_common_artist,
        top_genre=lib_analytics.most_common_genre,
        top_language=lib_analytics.most_common_language,
        top_mood=lib_analytics.most_common_mood,
        top_era=lib_analytics.most_common_era,
        artist_distribution=dict(lib_analytics.artist_track_counts),
        genre_distribution=dict(lib_analytics.genre_distribution),
        language_distribution=dict(lib_analytics.language_distribution),
        mood_distribution=dict(lib_analytics.mood_distribution),
        era_distribution=dict(lib_analytics.era_distribution),
        metadata_coverage_ratio=metadata_coverage,
        library_analytics=lib_analytics,
    )
