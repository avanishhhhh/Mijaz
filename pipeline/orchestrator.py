"""
pipeline/orchestrator.py

Ingestion orchestrator for the Personal Music Intelligence System (PMIS).

This module coordinates the end-to-end playlist ingestion pipeline:
    playlist_reference
            ↓
    pipeline.fetcher.fetch_playlist()
            ↓
    RawPlaylist / RawTrack
            ↓
    pipeline.deduplicator.deduplicate_playlist()
            ↓
    RawPlaylist (deduplicated)
            ↓
    pipeline.enricher.enrich_tracks()
            ↓
    EnrichedTrack
            ↓
    pipeline.indexer.index_playlist()
            ↓
    SQLite (persisted Playlist)

This module owns WORKFLOW COORDINATION ONLY. It does NOT own:
    - YouTube API integration
    - OpenAI API / LLM enrichment
    - Database I/O, SQL, or repository operations
    - Vector embeddings or ChromaDB
    - Search, recommendation, or analytics logic
    - Streamlit or UI rendering logic
"""

from __future__ import annotations

from typing import Callable

from database.models import Playlist, Track
from logger import get_logger
from pipeline.deduplicator import deduplicate_playlist
from pipeline.enricher import EnrichedTrack, enrich_tracks
from pipeline.fetcher import RawPlaylist, RawTrack, fetch_playlist
from pipeline.indexer import index_playlist
from pipeline.models import IngestionProgress

logger = get_logger(__name__)


import sys
from typing import Any

def _safe_print(text: str, *args: Any, **kwargs: Any) -> None:
    """Safely print text to sys.stdout on Windows without charmap encoding errors."""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        print(text, *args, **kwargs)
    except (UnicodeEncodeError, OSError):
        try:
            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            safe_text = str(text).encode(encoding, errors="replace").decode(encoding, errors="replace")
            print(safe_text, *args, **kwargs)
        except Exception:
            pass


def _publish_progress(
    progress: IngestionProgress,
    callback: Callable[[IngestionProgress], None] | None,
    activity_event: str | None = None,
) -> None:
    """Safely append an activity event and publish updated progress to callback."""
    if activity_event:
        progress.recent_activity.append(activity_event)
        if len(progress.recent_activity) > 5:
            progress.recent_activity = progress.recent_activity[-5:]
    if callback:
        try:
            callback(progress)
        except Exception as cb_err:
            logger.warning("Ingestion progress callback error: %s", cb_err)


def ingest_playlist(
    playlist_reference: str,
    progress_callback: Callable[[IngestionProgress], None] | None = None,
) -> Playlist:
    """Execute the end-to-end playlist ingestion pipeline with progress tracking."""
    if not isinstance(playlist_reference, str) or not playlist_reference.strip():
        raise ValueError("playlist_reference must be a non-empty string.")

    cleaned_reference = playlist_reference.strip()

    logger.info("Starting playlist ingestion for reference: %r", cleaned_reference)
    _safe_print(f"\n[PMIS INGESTION] 📥 Fetching playlist from YouTube: {cleaned_reference}...")

    progress = IngestionProgress(
        status="running",
        stage="fetching",
        progress=0.05,
    )
    _publish_progress(progress, progress_callback, "⟳ Fetching tracks from YouTube")

    def _fetch_progress_bridge(event_type: str, completed: int, total: int | None = None) -> None:
        progress.status = "running"
        progress.stage = "fetching"

        if event_type == "FETCHING_PLAYLIST":
            progress.progress = 0.05
            msg = "⟳ Fetching playlist metadata..."
        elif event_type == "FETCHING_PLAYLIST_ITEMS":
            progress.tracks_found = completed
            if total and total > 0:
                fraction = min(1.0, completed / total)
                progress.progress = 0.05 + 0.05 * fraction
                msg = f"⟳ Fetching playlist items: {completed}/{total}"
            else:
                progress.progress = min(0.10, 0.05 + 0.001 * completed)
                msg = f"⟳ Fetching playlist items: {completed}"
        elif event_type == "FETCHING_VIDEO_DETAILS":
            progress.tracks_found = max(progress.tracks_found, completed)
            if total and total > 0:
                fraction = min(1.0, completed / total)
                progress.progress = 0.10 + 0.08 * fraction
                msg = f"⟳ Fetching video metadata: {completed}/{total}"
            else:
                progress.progress = min(0.18, 0.10 + 0.001 * completed)
                msg = f"⟳ Fetching video metadata: {completed}"
        else:
            msg = f"⟳ {event_type}"

        _publish_progress(progress, progress_callback, msg)

    # Stage 1: Raw YouTube Fetching
    try:
        raw_playlist = fetch_playlist(cleaned_reference, progress_callback=_fetch_progress_bridge)
    except Exception as error:
        logger.exception(
            "Fetching stage failed for playlist reference %r: %s",
            cleaned_reference,
            error,
        )
        user_err = f"Unable to fetch YouTube playlist metadata ({error}). Check YouTube authorization/network connection."
        _safe_print(f"[PMIS INGESTION] ⚠️ Fetching failed: {error}", flush=True)
        progress.status = "error"
        progress.stage = "error"
        progress.error_message = user_err
        _publish_progress(progress, progress_callback, f"⚠️ {user_err}")
        raise

    progress.playlist_name = raw_playlist.playlist_name
    progress.tracks_found = len(raw_playlist.tracks)
    progress.total_tracks = len(raw_playlist.tracks)
    progress.progress = 0.15

    logger.info(
        "Fetched raw playlist %s (%r) with %d raw track(s).",
        raw_playlist.youtube_playlist_id,
        raw_playlist.playlist_name,
        progress.tracks_found,
    )
    _safe_print(f"[PMIS INGESTION] ✓ Fetched {progress.tracks_found} tracks from YouTube ('{raw_playlist.playlist_name}').", flush=True)
    _publish_progress(
        progress,
        progress_callback,
        f"✓ Fetched {progress.tracks_found} tracks from YouTube",
    )

    # Stage 1b: Playlist Track Deduplication
    progress.stage = "deduplication"
    progress.progress = 0.18
    _publish_progress(progress, progress_callback, "⟳ Checking for duplicate tracks")

    try:
        deduped_playlist = deduplicate_playlist(raw_playlist)
    except Exception as error:
        logger.exception(
            "Deduplication stage failed for playlist %s (%r): %s",
            raw_playlist.youtube_playlist_id,
            raw_playlist.playlist_name,
            error,
        )
        _safe_print(f"[PMIS INGESTION] ⚠️ Deduplication failed: {error}", flush=True)
        progress.status = "error"
        progress.stage = "error"
        progress.error_message = f"Deduplication failed: {error}"
        _publish_progress(progress, progress_callback, f"⚠️ Deduplication failed: {error}")
        raise

    unique_count = len(deduped_playlist.tracks)
    duplicates_count = progress.tracks_found - unique_count
    progress.duplicates_removed = max(0, duplicates_count)
    progress.unique_tracks = unique_count
    progress.progress = 0.20

    logger.info(
        "Deduplicated raw playlist %s (%r): %d track(s) remaining (%d duplicate(s) removed).",
        raw_playlist.youtube_playlist_id,
        raw_playlist.playlist_name,
        unique_count,
        duplicates_count,
    )

    if duplicates_count > 0:
        dedup_msg = f"✓ Removed {duplicates_count} duplicate track(s)"
    else:
        dedup_msg = "✓ No duplicates found"
    _safe_print(f"[PMIS INGESTION] {dedup_msg} ({unique_count} unique tracks to process).", flush=True)
    _publish_progress(progress, progress_callback, dedup_msg)

    # Stage 2: Metadata Enrichment
    progress.stage = "enrichment"
    progress.progress = 0.20
    _safe_print(f"[PMIS INGESTION] ✨ Starting AI Metadata Enrichment for {unique_count} tracks...", flush=True)
    _publish_progress(progress, progress_callback, "✨ Starting AI music metadata enrichment")

    def _on_track_start(curr_idx: int, total: int, raw_track: RawTrack) -> None:
        progress.current_track = raw_track.raw_title
        progress.current_artist = raw_track.raw_channel or ""
        fraction = (curr_idx - 1) / total if total > 0 else 0.0
        progress.progress = 0.20 + 0.60 * fraction
        _publish_progress(progress, progress_callback)

    def _on_track_enriched(curr_idx: int, total: int, raw_track: RawTrack, enriched_track: EnrichedTrack) -> None:
        progress.enriched_tracks = curr_idx
        progress.last_enriched_track = enriched_track.clean_title
        progress.last_enriched_artist = enriched_track.primary_artist or ""
        progress.last_enriched_metadata = enriched_track.to_dict()
        fraction = curr_idx / total if total > 0 else 1.0
        progress.progress = 0.20 + 0.60 * fraction
        artist_str = enriched_track.primary_artist or "Unknown Artist"
        genre_str = enriched_track.genre or "Music"
        _safe_print(f"[PMIS INGESTION] [{curr_idx}/{total}] ✨ Enriched: '{enriched_track.clean_title}' by {artist_str} ({genre_str})", flush=True)
        _publish_progress(progress, progress_callback, f"✓ Enriched \"{enriched_track.clean_title}\"")

    try:
        logger.info(
            "Starting metadata enrichment for playlist %s (%d track(s)).",
            raw_playlist.youtube_playlist_id,
            unique_count,
        )
        enriched_tracks = enrich_tracks(
            deduped_playlist.tracks,
            on_track_start=_on_track_start,
            on_track_enriched=_on_track_enriched,
        )
    except Exception as error:
        logger.exception(
            "Enrichment stage failed for playlist %s (%r): %s",
            raw_playlist.youtube_playlist_id,
            raw_playlist.playlist_name,
            error,
        )
        _safe_print(f"[PMIS INGESTION] ⚠️ AI enrichment failed: {error}", flush=True)
        progress.status = "error"
        progress.stage = "error"
        progress.error_message = f"Enrichment failed: {error}"
        _publish_progress(progress, progress_callback, f"⚠️ AI enrichment failed: {error}")
        raise

    logger.info(
        "Completed metadata enrichment for playlist %s (%d enriched track(s)).",
        raw_playlist.youtube_playlist_id,
        len(enriched_tracks),
    )

    # Stage 3: Indexing and Database Persistence
    progress.stage = "indexing"
    progress.current_track = ""
    progress.current_artist = ""
    progress.progress = 0.80
    _safe_print(f"[PMIS INGESTION] 💾 Indexing & persisting {len(enriched_tracks)} tracks into SQLite & ChromaDB...", flush=True)
    _publish_progress(progress, progress_callback, "💾 Indexing & saving tracks to music library")

    def _on_track_indexed(curr_idx: int, total: int, persisted_track: Track) -> None:
        progress.saved_tracks = curr_idx
        progress.current_track = persisted_track.clean_title
        progress.current_artist = persisted_track.primary_artist or ""
        fraction = curr_idx / total if total > 0 else 1.0
        progress.progress = 0.80 + 0.20 * fraction
        _publish_progress(progress, progress_callback)

    try:
        logger.info(
            "Starting indexing/persistence for playlist %s.",
            raw_playlist.youtube_playlist_id,
        )
        persisted_playlist = index_playlist(
            deduped_playlist,
            enriched_tracks,
            on_track_indexed=_on_track_indexed,
        )
    except Exception as error:
        logger.exception(
            "Indexing stage failed for playlist %s (%r): %s",
            raw_playlist.youtube_playlist_id,
            raw_playlist.playlist_name,
            error,
        )
        _safe_print(f"[PMIS INGESTION] ⚠️ Indexing failed: {error}", flush=True)
        progress.status = "error"
        progress.stage = "error"
        progress.error_message = f"Indexing failed: {error}"
        _publish_progress(progress, progress_callback, f"⚠️ Database indexing failed: {error}")
        raise

    progress.status = "complete"
    progress.stage = "complete"
    progress.progress = 1.0
    progress.saved_tracks = len(enriched_tracks)
    progress.current_track = ""
    progress.current_artist = ""
    _publish_progress(progress, progress_callback, "🎉 Playlist import complete!")

    logger.info(
        "Successfully completed playlist ingestion for %s (%r): internal playlist_id=%d.",
        persisted_playlist.youtube_playlist_id,
        persisted_playlist.playlist_name,
        persisted_playlist.playlist_id,
    )
    # Automatically run Audio Signal Analysis (BPM, Camelot Key, Loudness) for all imported tracks
    try:
        import database.repositories as repositories
        analyzed_count = repositories.auto_analyze_pending_audio_signals()
        if analyzed_count > 0:
            _safe_print(f"[PMIS INGESTION] ⚡ Automatically extracted audio signal features for {analyzed_count} tracks.", flush=True)
    except Exception as audio_err:
        logger.warning("Auto audio signal analysis error post-ingestion: %s", audio_err)

    return persisted_playlist
