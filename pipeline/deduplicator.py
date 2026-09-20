"""pipeline/deduplicator.py

Deterministic deduplication stage for the Personal Music Intelligence System (PMIS).

This module implements the deterministic deduplication stage between raw YouTube fetching
and metadata enrichment:

    YouTube playlist
          ↓
    fetcher.py
          ↓
    deduplicator.py  ← THIS MODULE
          ↓
    enricher.py
          ↓
    indexer.py
          ↓
    SQLite

Architectural Boundaries & Properties:
    - Pure, deterministic Python logic.
    - Completely side-effect free (no database, network, API, or filesystem access).
    - Preserves track insertion ordering and original YouTube playlist positions.
    - Identity is strictly defined by `youtube_video_id`.
    - Returns new instances without mutating input data structures.
"""

from __future__ import annotations

from logger import get_logger
from pipeline.fetcher import RawPlaylist, RawTrack

logger = get_logger(__name__)


def deduplicate_tracks(raw_tracks: list[RawTrack]) -> list[RawTrack]:
    """Deduplicate a list of RawTrack objects based on YouTube video ID.

    Filters out duplicate tracks while keeping the first occurrence of each track
    and preserving original list ordering and original track position values.

    Args:
        raw_tracks: A list of RawTrack objects to deduplicate.

    Returns:
        A new list of RawTrack objects containing only unique YouTube video IDs.

    Raises:
        ValueError: If raw_tracks is not a list, contains non-RawTrack elements,
            or contains a RawTrack with an empty/whitespace-only video ID.
    """
    if not isinstance(raw_tracks, list):
        raise ValueError(
            f"Expected raw_tracks to be a list, but received {type(raw_tracks).__name__}"
        )

    seen_ids: set[str] = set()
    unique_tracks: list[RawTrack] = []
    duplicates_count: int = 0

    for index, track in enumerate(raw_tracks):
        if not isinstance(track, RawTrack):
            raise ValueError(
                f"Element at index {index} in raw_tracks is not a RawTrack instance: "
                f"received {type(track).__name__}"
            )

        if not isinstance(track.youtube_video_id, str) or not track.youtube_video_id.strip():
            raise ValueError(
                f"RawTrack at index {index} has an invalid or empty youtube_video_id: "
                f"{track.youtube_video_id!r}"
            )

        canonical_id = track.youtube_video_id.strip()

        if canonical_id in seen_ids:
            duplicates_count += 1
            logger.debug(
                "Skipping duplicate track at position %s (video_id=%r, title=%r)",
                track.position,
                canonical_id,
                track.raw_title,
            )
            continue

        seen_ids.add(canonical_id)
        unique_tracks.append(track)

    logger.info(
        "Deduplication completed: %d input track(s), %d unique track(s), %d duplicate(s) removed.",
        len(raw_tracks),
        len(unique_tracks),
        duplicates_count,
    )

    return unique_tracks


def deduplicate_playlist(raw_playlist: RawPlaylist) -> RawPlaylist:
    """Deduplicate tracks within a RawPlaylist.

    Passes the playlist's track list through `deduplicate_tracks()` and constructs
    a new RawPlaylist instance with the deduplicated tracks, preserving all playlist
    metadata and original track position numbers.

    Args:
        raw_playlist: The RawPlaylist instance to deduplicate.

    Returns:
        A new RawPlaylist instance containing deduplicated tracks.

    Raises:
        ValueError: If raw_playlist is not a RawPlaylist instance or if any track
            validation fails.
    """
    if not isinstance(raw_playlist, RawPlaylist):
        raise ValueError(
            f"Expected raw_playlist to be a RawPlaylist, but received {type(raw_playlist).__name__}"
        )

    deduplicated_tracks = deduplicate_tracks(raw_playlist.tracks)

    return RawPlaylist(
        youtube_playlist_id=raw_playlist.youtube_playlist_id,
        playlist_name=raw_playlist.playlist_name,
        description=raw_playlist.description,
        tracks=deduplicated_tracks,
    )
