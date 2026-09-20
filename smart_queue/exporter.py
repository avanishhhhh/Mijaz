"""
smart_queue/exporter.py

YouTube playlist export layer for the Personal Music Intelligence System (PMIS).

This module provides the queue-level export interface, delegating export execution
to `integrations.youtube_exporter.export_queue` while supporting `smart_queue.models.Queue`,
`intelligence.smart_queue.SmartQueue`, or explicit `list[Track]` inputs.

Architecture Flow:
    Queue / SmartQueue / list[Track]
          ↓
    smart_queue/exporter.py       ← THIS MODULE (Queue-Layer Adapter)
          ↓
    integrations/youtube_exporter.py
          ↓
    integrations/youtube_client.py
          ↓
       YouTube API
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from database.models import Track
from integrations.youtube_exporter import export_queue
from logger import get_logger
from smart_queue.models import Queue, QueueItem

logger = get_logger(__name__)


@dataclass(frozen=True)
class PlaylistExportResult:
    """Immutable representation of a YouTube playlist export operation outcome.

    Attributes:
        youtube_playlist_id: Canonical YouTube playlist ID string.
        youtube_playlist_url: Canonical YouTube playlist URL string.
        playlist_title: Title of the exported playlist.
        requested_track_count: Total number of tracks requested for export.
        exported_track_count: Total number of tracks successfully exported.
        skipped_track_count: Total number of tracks skipped during export.
        skipped_video_ids: List of video IDs for tracks that were skipped.
        created_new_playlist: True if a new playlist was created, False if an existing playlist was reused.
    """

    youtube_playlist_id: str
    youtube_playlist_url: str
    playlist_title: str
    requested_track_count: int
    exported_track_count: int
    skipped_track_count: int
    skipped_video_ids: list[str]
    created_new_playlist: bool

    def __post_init__(self) -> None:
        if not isinstance(self.youtube_playlist_id, str) or not self.youtube_playlist_id.strip():
            raise ValueError("'youtube_playlist_id' must be a non-empty string.")

        if not isinstance(self.youtube_playlist_url, str) or not self.youtube_playlist_url.strip():
            raise ValueError("'youtube_playlist_url' must be a non-empty string.")

        if not isinstance(self.playlist_title, str) or not self.playlist_title.strip():
            raise ValueError("'playlist_title' must be a non-empty string.")

        if isinstance(self.requested_track_count, bool) or not isinstance(
            self.requested_track_count, int
        ):
            raise ValueError(
                f"'requested_track_count' must be an integer, got {type(self.requested_track_count).__name__}"
            )
        if self.requested_track_count < 0:
            raise ValueError(
                f"'requested_track_count' cannot be negative, got {self.requested_track_count}"
            )

        if isinstance(self.exported_track_count, bool) or not isinstance(
            self.exported_track_count, int
        ):
            raise ValueError(
                f"'exported_track_count' must be an integer, got {type(self.exported_track_count).__name__}"
            )
        if self.exported_track_count < 0:
            raise ValueError(
                f"'exported_track_count' cannot be negative, got {self.exported_track_count}"
            )

        if isinstance(self.skipped_track_count, bool) or not isinstance(
            self.skipped_track_count, int
        ):
            raise ValueError(
                f"'skipped_track_count' must be an integer, got {type(self.skipped_track_count).__name__}"
            )
        if self.skipped_track_count < 0:
            raise ValueError(
                f"'skipped_track_count' cannot be negative, got {self.skipped_track_count}"
            )

        if not isinstance(self.skipped_video_ids, list):
            raise ValueError(
                f"'skipped_video_ids' must be a list, got {type(self.skipped_video_ids).__name__}"
            )
        for idx, vid in enumerate(self.skipped_video_ids):
            if not isinstance(vid, str):
                raise ValueError(
                    f"Element at index {idx} in 'skipped_video_ids' must be a string."
                )

        if not isinstance(self.created_new_playlist, bool):
            raise ValueError(
                f"'created_new_playlist' must be a bool, got {type(self.created_new_playlist).__name__}"
            )

        if self.skipped_track_count != len(self.skipped_video_ids):
            raise ValueError(
                f"'skipped_track_count' ({self.skipped_track_count}) must equal "
                f"len(skipped_video_ids) ({len(self.skipped_video_ids)})."
            )

        if self.exported_track_count + self.skipped_track_count != self.requested_track_count:
            raise ValueError(
                f"exported_track_count ({self.exported_track_count}) + "
                f"skipped_track_count ({self.skipped_track_count}) "
                f"must equal requested_track_count ({self.requested_track_count})."
            )

        object.__setattr__(self, "skipped_video_ids", list(self.skipped_video_ids))

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation of this PlaylistExportResult."""
        return {
            "youtube_playlist_id": self.youtube_playlist_id,
            "youtube_playlist_url": self.youtube_playlist_url,
            "playlist_title": self.playlist_title,
            "requested_track_count": self.requested_track_count,
            "exported_track_count": self.exported_track_count,
            "skipped_track_count": self.skipped_track_count,
            "skipped_video_ids": list(self.skipped_video_ids),
            "created_new_playlist": self.created_new_playlist,
        }


def _coerce_to_queue(queue: Any) -> Queue:
    """Coerce input queue object (Queue, SmartQueue, or list[Track]) to a smart_queue.models.Queue instance."""
    if isinstance(queue, Queue):
        return queue

    tracks: list[Track] = []
    if isinstance(queue, list):
        tracks = list(queue)
    elif hasattr(queue, "tracks") and isinstance(getattr(queue, "tracks"), list):
        tracks = list(getattr(queue, "tracks"))
    elif hasattr(queue, "items") and isinstance(getattr(queue, "items"), list):
        tracks = [
            item.track for item in getattr(queue, "items") if hasattr(item, "track")
        ]
    else:
        raise ValueError(
            f"Unsupported queue type: {type(queue).__name__}. Expected Queue, SmartQueue, or list[Track]."
        )

    items = [
        QueueItem(position=idx + 1, track=t, recommendation_score=None)
        for idx, t in enumerate(tracks)
    ]
    return Queue(items=items)


def export_queue_to_youtube(
    queue: Any,
    playlist_title: str,
    playlist_description: str | None = None,
    existing_playlist_id: str | None = None,
) -> PlaylistExportResult:
    """Export a PMIS queue to a YouTube playlist in exact queue order.

    Delegates export execution to canonical `integrations.youtube_exporter.export_queue`.

    Args:
        queue: PMIS queue instance (`Queue`, `SmartQueue`, or list of `Track`s).
        playlist_title: Title for the exported playlist. Must be non-empty string.
        playlist_description: Optional description string for the playlist.
        existing_playlist_id: Optional existing YouTube playlist ID to export into.

    Returns:
        PlaylistExportResult containing status, counts, and skipped video details.
    """
    target_queue = _coerce_to_queue(queue)
    yt_result = export_queue(
        queue=target_queue,
        playlist_title=playlist_title,
        playlist_description=playlist_description,
        existing_playlist_id=existing_playlist_id,
    )

    return PlaylistExportResult(
        youtube_playlist_id=yt_result.playlist_id,
        youtube_playlist_url=yt_result.playlist_url,
        playlist_title=yt_result.playlist_title,
        requested_track_count=yt_result.requested_count,
        exported_track_count=yt_result.exported_count,
        skipped_track_count=yt_result.skipped_count,
        skipped_video_ids=yt_result.skipped_video_ids,
        created_new_playlist=yt_result.created_playlist,
    )
