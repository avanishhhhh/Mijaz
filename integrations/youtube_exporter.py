"""
integrations/youtube_exporter.py

Application-level YouTube playlist export service for the Personal Music
Intelligence System (PMIS).

This module takes an authoritative PMIS Queue (built and optimized upstream)
and synchronizes its items into a YouTube playlist using the existing
`integrations.youtube_client` boundary.

Architecture Flow:
    queue/builder.py
          ↓
    queue/optimizer.py
          ↓
       Queue
          ↓
    integrations/youtube_exporter.py       ← THIS MODULE
          ↓
    integrations/youtube_client.py
          ↓
       YouTube Data API

Responsibilities:
    - Validate queue objects and playlist parameters
    - Obtain lazily-initialized YouTube resource client from youtube_client
    - Create new YouTube playlists or reuse existing ones
    - Export queue items to YouTube in exact queue sequence
    - Deduplicate video IDs within a single export operation
    - Distinguish per-video failures from systemic API/auth failures
    - Return immutable YouTubeExportResult dataclass instances with to_dict() support

This module MUST NOT own:
    - OAuth implementation or token lifecycle management
    - Google API client discovery/build calls
    - Queue construction or queue optimization logic
    - Database I/O (SQLite, ChromaDB) or OpenAI interaction
    - UI or Streamlit components
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from google.auth.exceptions import GoogleAuthError, RefreshError
from googleapiclient.errors import HttpError

import config
from integrations.youtube_client import get_playlist, get_youtube_client
from logger import get_logger
from smart_queue.models import Queue, QueueItem

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Result Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class YouTubeExportResult:
    """Immutable representation of a YouTube playlist export operation result.

    Attributes:
        playlist_id: Canonical YouTube playlist ID.
        playlist_url: Full YouTube playlist URL.
        playlist_title: Title of the exported playlist.
        requested_count: Total number of queue items requested for export.
        exported_count: Total number of items successfully exported to YouTube.
        skipped_count: Total number of items skipped during export.
        skipped_video_ids: List of video IDs for tracks that were skipped.
        created_playlist: True if a new playlist was created, False if an existing playlist was reused.
    """

    playlist_id: str
    playlist_url: str
    playlist_title: str
    requested_count: int
    exported_count: int
    skipped_count: int
    skipped_video_ids: list[str]
    created_playlist: bool

    def __post_init__(self) -> None:
        # Validate playlist_id
        if not isinstance(self.playlist_id, str) or not self.playlist_id.strip():
            raise ValueError("'playlist_id' must be a non-empty string.")

        # Validate playlist_url
        if not isinstance(self.playlist_url, str) or not self.playlist_url.strip():
            raise ValueError("'playlist_url' must be a non-empty string.")

        # Validate playlist_title
        if not isinstance(self.playlist_title, str) or not self.playlist_title.strip():
            raise ValueError("'playlist_title' must be a non-empty string.")

        # Validate requested_count
        if isinstance(self.requested_count, bool) or not isinstance(
            self.requested_count, int
        ):
            raise ValueError(
                f"'requested_count' must be an integer, got {type(self.requested_count).__name__}"
            )
        if self.requested_count < 0:
            raise ValueError(
                f"'requested_count' cannot be negative, got {self.requested_count}"
            )

        # Validate exported_count
        if isinstance(self.exported_count, bool) or not isinstance(
            self.exported_count, int
        ):
            raise ValueError(
                f"'exported_count' must be an integer, got {type(self.exported_count).__name__}"
            )
        if self.exported_count < 0:
            raise ValueError(
                f"'exported_count' cannot be negative, got {self.exported_count}"
            )

        # Validate skipped_count
        if isinstance(self.skipped_count, bool) or not isinstance(
            self.skipped_count, int
        ):
            raise ValueError(
                f"'skipped_count' must be an integer, got {type(self.skipped_count).__name__}"
            )
        if self.skipped_count < 0:
            raise ValueError(
                f"'skipped_count' cannot be negative, got {self.skipped_count}"
            )

        # Validate skipped_video_ids
        if not isinstance(self.skipped_video_ids, list):
            raise ValueError(
                f"'skipped_video_ids' must be a list, got {type(self.skipped_video_ids).__name__}"
            )
        for idx, vid in enumerate(self.skipped_video_ids):
            if not isinstance(vid, str):
                raise ValueError(
                    f"Element at index {idx} in 'skipped_video_ids' must be a string, got {type(vid).__name__}"
                )

        # Validate created_playlist
        if not isinstance(self.created_playlist, bool):
            raise ValueError(
                f"'created_playlist' must be a bool, got {type(self.created_playlist).__name__}"
            )

        # Invariant: skipped_count == len(skipped_video_ids)
        if self.skipped_count != len(self.skipped_video_ids):
            raise ValueError(
                f"'skipped_count' ({self.skipped_count}) must equal "
                f"len(skipped_video_ids) ({len(self.skipped_video_ids)})."
            )

        # Invariant: exported_count + skipped_count == requested_count
        if self.exported_count + self.skipped_count != self.requested_count:
            raise ValueError(
                f"exported_count ({self.exported_count}) + "
                f"skipped_count ({self.skipped_count}) "
                f"must equal requested_count ({self.requested_count})."
            )

        # Defensive copy of list for immutability
        object.__setattr__(self, "skipped_video_ids", list(self.skipped_video_ids))

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-compatible dictionary representation of YouTubeExportResult."""
        return {
            "playlist_id": self.playlist_id,
            "playlist_url": self.playlist_url,
            "playlist_title": self.playlist_title,
            "requested_count": self.requested_count,
            "exported_count": self.exported_count,
            "skipped_count": self.skipped_count,
            "skipped_video_ids": list(self.skipped_video_ids),
            "created_playlist": self.created_playlist,
        }


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------


def _is_per_video_error(err: Exception) -> bool:
    """Determine whether an exception represents an expected per-video failure.

    Returns True for per-video errors (video unavailable, deleted, private,
    or API validation issues on a specific track) that should result in skipping
    the track.

    Returns False for systemic API failures (authentication errors, rate limit / quota
    exhaustion, server errors 5xx) which must propagate.
    """
    if isinstance(err, (GoogleAuthError, RefreshError)):
        return False

    if not isinstance(err, HttpError):
        return False

    status = getattr(getattr(err, "resp", None), "status", None)
    if status is None:
        return False

    # 401 Unauthorized is a systemic authentication failure
    if status == 401:
        return False

    # 5xx HTTP status codes are systemic server errors
    if status >= 500:
        return False

    # 403 Forbidden may be per-video (restricted/private) or systemic (quota exceeded)
    if status == 403:
        error_content = str(getattr(err, "content", "") or "").lower()
        if any(
            quota_kw in error_content
            for quota_kw in ["quotaexceeded", "dailylimitexceeded", "userratelimitexceeded"]
        ):
            return False

    # 400 Bad Request, 404 Not Found, 403 (non-quota), and other 4xx are per-video errors
    if 400 <= status < 500:
        return True

    return False


# ---------------------------------------------------------------------------
# Export Service API
# ---------------------------------------------------------------------------


def export_queue(
    queue: Queue,
    playlist_title: str,
    playlist_description: str | None = None,
    existing_playlist_id: str | None = None,
) -> YouTubeExportResult:
    """Synchronize an authoritative PMIS queue into a YouTube playlist.

    Args:
        queue: The authoritative PMIS Queue object containing ordered QueueItems.
        playlist_title: Target YouTube playlist title (must be a non-empty string).
        playlist_description: Optional playlist description text.
        existing_playlist_id: Optional YouTube playlist ID to add tracks to instead of creating a new one.

    Returns:
        YouTubeExportResult containing export status, URLs, counts, and skipped video IDs.

    Raises:
        ValueError: If input parameters or queue validation fails.
        LookupError: If existing_playlist_id is supplied but not found on YouTube.
        googleapiclient.errors.HttpError: If playlist creation or systemic API requests fail.
    """
    # 1. Validate queue input
    if queue is None:
        raise ValueError("'queue' must not be None.")
    if not isinstance(queue, Queue):
        raise ValueError(
            f"'queue' must be an instance of smart_queue.models.Queue, got {type(queue).__name__}"
        )

    # 2. Validate playlist title
    if isinstance(playlist_title, bool) or not isinstance(playlist_title, str):
        raise ValueError("'playlist_title' must be a string.")
    clean_playlist_title = playlist_title.strip()
    if not clean_playlist_title:
        raise ValueError("'playlist_title' must be a non-empty string.")

    # 3. Validate playlist description
    clean_playlist_description: str | None = None
    if playlist_description is not None:
        if isinstance(playlist_description, bool) or not isinstance(
            playlist_description, str
        ):
            raise ValueError("'playlist_description' must be a string or None.")
        stripped_desc = playlist_description.strip()
        if stripped_desc:
            clean_playlist_description = stripped_desc

    # 4. Validate existing playlist ID
    clean_existing_playlist_id: str | None = None
    if existing_playlist_id is not None:
        if isinstance(existing_playlist_id, bool) or not isinstance(
            existing_playlist_id, str
        ):
            raise ValueError(
                "'existing_playlist_id' must be a non-empty string if provided."
            )
        clean_existing_id = existing_playlist_id.strip()
        if not clean_existing_id:
            raise ValueError(
                "'existing_playlist_id' must be a non-empty string if provided."
            )
        clean_existing_playlist_id = clean_existing_id

    logger.info(
        "Starting YouTube export: title='%s', existing_id=%s, queue_size=%d",
        clean_playlist_title,
        clean_existing_playlist_id,
        queue.size,
    )

    # 5. Create or reuse YouTube playlist
    playlist_id: str = ""
    created_playlist: bool = False

    if clean_existing_playlist_id is not None:
        # Verify existing playlist - allow LookupError or HttpError to propagate directly
        try:
            get_playlist(clean_existing_playlist_id)
        except Exception as err:
            logger.error(
                "Failed to access existing YouTube playlist_id='%s': %s",
                clean_existing_playlist_id,
                err,
            )
            raise
        playlist_id = clean_existing_playlist_id
        created_playlist = False
        logger.info("Reusing existing YouTube playlist_id='%s'", playlist_id)
    else:
        # Create a new playlist using youtube_client singleton (Export requires OAuth 2.0 user credentials)
        youtube = get_youtube_client(require_oauth=True)
        snippet: dict[str, Any] = {"title": clean_playlist_title}
        if clean_playlist_description:
            snippet["description"] = clean_playlist_description

        body = {"snippet": snippet}
        try:
            response = youtube.playlists().insert(part="snippet", body=body).execute()
            playlist_id = response["id"]
            created_playlist = True
            logger.info(
                "Created new YouTube playlist_id='%s' with title='%s'",
                playlist_id,
                clean_playlist_title,
            )
        except Exception as err:
            logger.error(
                "Failed to create YouTube playlist with title='%s': %s",
                clean_playlist_title,
                err,
            )
            raise

    # 6. Add queue items in exact queue order
    youtube = get_youtube_client(require_oauth=True)
    requested_count = len(queue.items)
    exported_count = 0
    skipped_count = 0
    skipped_video_ids: list[str] = []
    seen_video_ids: set[str] = set()

    for item in queue.items:
        track = item.track
        raw_vid = getattr(track, "youtube_video_id", None)

        # Require non-empty youtube_video_id string
        if not isinstance(raw_vid, str) or not raw_vid.strip():
            logger.warning(
                "Skipping QueueItem at position %d due to missing or empty youtube_video_id.",
                item.position,
            )
            vid_str = str(raw_vid) if raw_vid is not None else ""
            skipped_video_ids.append(vid_str)
            skipped_count += 1
            continue

        video_id = raw_vid.strip()

        # Deduplicate video IDs within the same export operation
        if video_id in seen_video_ids:
            logger.info(
                "Skipping duplicate video_id '%s' at queue position %d.",
                video_id,
                item.position,
            )
            skipped_video_ids.append(video_id)
            skipped_count += 1
            continue

        seen_video_ids.add(video_id)

        # Insert item into YouTube playlist
        item_body = {
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {
                    "kind": "youtube#video",
                    "videoId": video_id,
                },
            }
        }

        try:
            youtube.playlistItems().insert(part="snippet", body=item_body).execute()
            exported_count += 1
            logger.debug(
                "Exported video_id '%s' (queue position %d) to playlist '%s'.",
                video_id,
                item.position,
                playlist_id,
            )
        except Exception as err:
            if _is_per_video_error(err):
                logger.warning(
                    "Skipping video_id '%s' (queue position %d) due to per-video YouTube error: %s",
                    video_id,
                    item.position,
                    err,
                )
                skipped_video_ids.append(video_id)
                skipped_count += 1
            else:
                logger.error(
                    "Systemic error exporting video_id '%s' (queue position %d) to playlist '%s': %s",
                    video_id,
                    item.position,
                    playlist_id,
                    err,
                )
                raise

    playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"

    result = YouTubeExportResult(
        playlist_id=playlist_id,
        playlist_url=playlist_url,
        playlist_title=clean_playlist_title,
        requested_count=requested_count,
        exported_count=exported_count,
        skipped_count=skipped_count,
        skipped_video_ids=skipped_video_ids,
        created_playlist=created_playlist,
    )

    logger.info(
        "YouTube export completed: playlist_id='%s', requested=%d, exported=%d, skipped=%d, created_new=%s",
        playlist_id,
        requested_count,
        exported_count,
        skipped_count,
        created_playlist,
    )

    return result
