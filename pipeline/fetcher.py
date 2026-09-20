"""
pipeline/fetcher.py

Raw YouTube ingestion pipeline stage for the Personal Music Intelligence
System (PMIS).

This module is responsible for the raw YouTube data ingestion boundary:
    YouTube playlist reference (URL or ID)
            ↓
    integrations.youtube_client
            ↓
    raw playlist + video metadata
            ↓
    clean Python ingestion objects (RawPlaylist, RawTrack)
            ↓
    returned to downstream pipeline stage (e.g. pipeline/enricher.py)

This module performs raw ingestion ONLY. It MUST NOT perform:
    - LLM metadata enrichment (OpenAI calls)
    - Vector embeddings or ChromaDB operations
    - SQLite database writes or repository access
    - Search, recommendations, or analytics
    - Streamlit or UI rendering logic
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import parse_qs, urlparse

import config
import integrations.youtube_client as youtube_client
from logger import get_logger

logger = get_logger(__name__)

# Canonical YouTube watch URL base prefix
_YOUTUBE_WATCH_BASE_URL: Final[str] = "https://www.youtube.com/watch?v="

# ISO-8601 duration regex matching standard YouTube video durations (e.g. PT3M42S, PT1H12M05S, P1D)
_ISO8601_DURATION_REGEX: Final[re.Pattern[str]] = re.compile(
    r"^P"
    r"(?:(?P<days>\d+)D)?"
    r"(?:T"
    r"(?:(?P<hours>\d+)H)?"
    r"(?:(?P<minutes>\d+)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?"
    r")?$"
)


# ---------------------------------------------------------------------------
# Ingestion data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RawTrack:
    """Raw, unenriched track metadata retrieved from YouTube during ingestion.

    Represents a single track ingested from a YouTube playlist prior to any
    LLM metadata enrichment or database persistence.
    """

    youtube_video_id: str
    position: int
    raw_title: str
    source_url: str
    raw_description: str | None = None
    raw_channel: str | None = None
    raw_duration: int | None = None


@dataclass(frozen=True)
class RawPlaylist:
    """Raw playlist metadata and its constituent raw tracks.

    Represents the complete result of the YouTube raw ingestion stage for a
    single playlist.
    """

    youtube_playlist_id: str
    playlist_name: str
    description: str | None = None
    tracks: list[RawTrack] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Private normalization helpers
# ---------------------------------------------------------------------------


def _extract_playlist_id(playlist_reference: str) -> str:
    """Extract and normalize a YouTube playlist ID from a URL or raw ID string.

    Args:
        playlist_reference: A full YouTube playlist URL or a raw playlist ID.

    Returns:
        The extracted YouTube playlist ID string.

    Raises:
        ValueError: If the input reference is empty, malformed, or does not
            contain a valid YouTube playlist ID.
    """
    if not playlist_reference or not isinstance(playlist_reference, str) or not playlist_reference.strip():
        raise ValueError("Playlist reference must not be empty.")

    ref = playlist_reference.strip()

    # 1. Direct match if "list=" parameter is anywhere in the input string
    if "list=" in ref:
        after_list = ref.split("list=")[1]
        raw_id = after_list.split("&")[0].split("?")[0].split("#")[0].strip()
        if raw_id:
            return raw_id

    # 2. URL parsing if reference has URL components
    is_url_like = (
        "://" in ref
        or ref.startswith(
            (
                "www.",
                "youtube.com",
                "m.youtube.com",
                "music.youtube.com",
                "youtu.be",
                "http.",
                "https.",
            )
        )
        or "/" in ref
    )

    if is_url_like:
        url_str = ref if ref.startswith(("http://", "https://")) else "https://" + ref
        try:
            parsed = urlparse(url_str)
            query_params = parse_qs(parsed.query)
            list_params = query_params.get("list")
            if list_params and list_params[0].strip():
                return list_params[0].strip()
        except Exception:
            pass

    # 3. Raw playlist ID string (strip any attached query parameters like "&si=..." or "?si=...")
    clean_id = ref.split("&")[0].split("?")[0].split("#")[0].strip()
    clean_id = clean_id.strip("'\" \t\n")

    if clean_id and not any(char in clean_id for char in (" ", "\t", "\n", "/", "?", "=", "#")):
        return clean_id

    raise ValueError(f"Invalid YouTube playlist reference: {playlist_reference!r}")


def _build_source_url(youtube_video_id: str) -> str:
    """Construct the canonical YouTube watch URL for a given video ID."""
    return f"{_YOUTUBE_WATCH_BASE_URL}{youtube_video_id}"


def _parse_iso8601_duration(duration_str: str | None) -> int | None:
    """Parse an ISO-8601 duration string into total duration in seconds.

    Handles hours, minutes, seconds, missing durations, and malformed
    duration formats gracefully.

    Examples:
        "PT3M42S"    -> 222
        "PT1H12M05S" -> 4325
        "PT45S"      -> 45
        "P1D"        -> 86400

    Args:
        duration_str: ISO-8601 duration string reported by YouTube API, or None.

    Returns:
        Total duration in integer seconds, or None if missing or unparseable.
    """
    if not duration_str or not isinstance(duration_str, str):
        return None

    cleaned = duration_str.strip()
    if not cleaned:
        return None

    match = _ISO8601_DURATION_REGEX.match(cleaned)
    if not match:
        logger.warning("Could not parse ISO-8601 duration string: %r", duration_str)
        return None

    groups = match.groupdict()
    days = int(groups["days"]) if groups["days"] else 0
    hours = int(groups["hours"]) if groups["hours"] else 0
    minutes = int(groups["minutes"]) if groups["minutes"] else 0
    seconds = float(groups["seconds"]) if groups["seconds"] else 0.0

    total_seconds = days * 86400 + hours * 3600 + minutes * 60 + int(round(seconds))
    return total_seconds


# ---------------------------------------------------------------------------
# Public Ingestion API
# ---------------------------------------------------------------------------


def fetch_playlist(
    playlist_reference: str,
    max_tracks: int | None = None,
    progress_callback: Callable[[str, int, int | None], None] | None = None,
) -> RawPlaylist:
    """Fetch raw playlist and track metadata for a YouTube playlist reference."""
    logger.info("Starting YouTube playlist fetch for reference: %r", playlist_reference)

    playlist_id = _extract_playlist_id(playlist_reference)

    if progress_callback:
        try:
            progress_callback("FETCHING_PLAYLIST", 0, 1)
        except Exception as cb_err:
            logger.warning("Progress callback error during FETCHING_PLAYLIST: %s", cb_err)

    try:
        playlist_meta = youtube_client.get_playlist(playlist_id)
    except (LookupError, Exception) as error:
        logger.error(
            "Failed to fetch metadata for playlist ID %s: %s",
            playlist_id,
            error,
        )
        raise

    logger.info(
        "Identified playlist ID: %s (name=%r, channel=%r, itemCount=%s)",
        playlist_id,
        playlist_meta.title,
        playlist_meta.channel_title,
        playlist_meta.item_count,
    )

    effective_max_tracks = (
        max_tracks if max_tracks is not None else getattr(config, "MAX_PLAYLIST_IMPORT_TRACKS", 5000)
    )

    try:
        playlist_items = youtube_client.get_playlist_items(
            playlist_id,
            max_unique_items=effective_max_tracks,
            progress_callback=progress_callback,
            total_items=playlist_meta.item_count,
        )
    except Exception as error:
        logger.error(
            "Failed to fetch playlist items for playlist ID %s: %s",
            playlist_id,
            error,
        )
        raise

    logger.info(
        "Retrieved %d playlist item(s) from YouTube API for playlist ID %s",
        len(playlist_items),
        playlist_id,
    )

    # Filter out items missing video IDs and collect up to effective_max_tracks unique candidates
    candidate_items: list[youtube_client.PlaylistItem] = []
    seen_video_ids: set[str] = set()

    for item in playlist_items:
        video_id = item.youtube_video_id.strip() if item.youtube_video_id else ""
        if not video_id:
            logger.warning(
                "Skipping playlist item at position %d in playlist %s: missing video ID.",
                item.position,
                playlist_id,
            )
            continue

        candidate_items.append(item)
        seen_video_ids.add(video_id)
        if len(seen_video_ids) >= effective_max_tracks:
            break

    if not candidate_items:
        logger.info(
            "Playlist ID %s contains zero usable tracks. Returning empty RawPlaylist.",
            playlist_id,
        )
        return RawPlaylist(
            youtube_playlist_id=playlist_id,
            playlist_name=playlist_meta.title,
            description=playlist_meta.description,
            tracks=[],
        )

    video_ids = list(dict.fromkeys(item.youtube_video_id for item in candidate_items))

    try:
        video_details_map = youtube_client.get_video_details(
            video_ids,
            progress_callback=progress_callback,
        )
    except Exception as error:
        logger.error(
            "Failed to fetch video details for playlist ID %s: %s",
            playlist_id,
            error,
        )
        raise

    raw_tracks: list[RawTrack] = []
    skipped_count = 0

    for item in candidate_items:
        if len(raw_tracks) >= effective_max_tracks:
            break

        video_id = item.youtube_video_id
        details = video_details_map.get(video_id)

        if details is None:
            logger.warning(
                "Skipping video at position %d (video_id=%s): missing video details from YouTube API (may be deleted or private).",
                item.position,
                video_id,
            )
            skipped_count += 1
            continue

        normalized_detail_title = details.title.strip() if details.title else ""
        normalized_item_title = item.title.strip() if item.title else ""

        if normalized_detail_title in ("Private video", "Deleted video") or normalized_item_title in ("Private video", "Deleted video"):
            logger.warning(
                "Skipping video at position %d (video_id=%s): video is marked as private or deleted (%r).",
                item.position,
                video_id,
                normalized_detail_title or normalized_item_title,
            )
            skipped_count += 1
            continue

        raw_title = details.title if details.title else item.title
        raw_description = details.description if details.description is not None else item.description
        raw_channel = details.channel_title if details.channel_title is not None else item.channel_title
        raw_duration = _parse_iso8601_duration(details.duration)
        source_url = _build_source_url(video_id)

        raw_tracks.append(
            RawTrack(
                youtube_video_id=video_id,
                position=item.position,
                raw_title=raw_title,
                source_url=source_url,
                raw_description=raw_description,
                raw_channel=raw_channel,
                raw_duration=raw_duration,
            )
        )

    logger.info(
        "Playlist fetch completed for playlist ID %s (%r): %d track(s) collected, %d skipped.",
        playlist_id,
        playlist_meta.title,
        len(raw_tracks),
        skipped_count,
    )

    return RawPlaylist(
        youtube_playlist_id=playlist_id,
        playlist_name=playlist_meta.title,
        description=playlist_meta.description,
        tracks=raw_tracks,
    )
