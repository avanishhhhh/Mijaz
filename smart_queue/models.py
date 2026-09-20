"""
smart_queue/models.py

Data models for the Personal Music Intelligence System (PMIS) smart queue layer.

This module defines typed, immutable, JSON-serializable data structures for
representing queue items and ordered queues. It defines DATA CONTRACTS ONLY and
contains no business logic, queue building algorithms, optimization routines, or
database I/O.

Core models:
    QueueItem - Immutable representation of a track selected for a queue.
    Queue     - Immutable representation of the final ordered queue.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from database.models import Track
from logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class QueueItem:
    """Immutable representation of a track selected for a queue.

    Attributes:
        track: Authoritative Track entity.
        position: 1-indexed position in the queue sequence.
        recommendation_score: Optional recommendation relevance score [0.0, 1.0].
        duration_seconds: Optional duration in seconds (None for unknown duration).
    """

    track: Track
    position: int
    recommendation_score: float | None = None
    duration_seconds: int | None = None

    def __post_init__(self) -> None:
        # Validate track instance and integrity
        if not isinstance(self.track, Track):
            raise ValueError(
                f"'track' must be a valid Track instance, got {type(self.track).__name__}"
            )
        if not self.track.youtube_video_id or not self.track.youtube_video_id.strip():
            raise ValueError("Track missing valid 'youtube_video_id'.")
        if not self.track.clean_title or not self.track.clean_title.strip():
            raise ValueError("Track missing valid 'clean_title'.")
        if not self.track.youtube_url or not self.track.youtube_url.strip():
            raise ValueError("Track missing valid 'youtube_url'.")

        # Validate position (must be positive integer, not boolean)
        if isinstance(self.position, bool) or not isinstance(self.position, int):
            raise ValueError(
                f"'position' must be an integer, got {type(self.position).__name__}"
            )
        if self.position < 1:
            raise ValueError(
                f"'position' must be a positive 1-indexed integer, got {self.position}"
            )

        # Validate recommendation_score (None or numeric in [0.0, 1.0], not boolean)
        if self.recommendation_score is not None:
            if isinstance(self.recommendation_score, bool) or not isinstance(
                self.recommendation_score, (int, float)
            ):
                raise ValueError(
                    f"'recommendation_score' must be None or numeric, got {type(self.recommendation_score).__name__}"
                )
            score_float = float(self.recommendation_score)
            if score_float < 0.0 or score_float > 1.0:
                raise ValueError(
                    f"'recommendation_score' must be within [0.0, 1.0], got {self.recommendation_score}"
                )

        # Handle and validate duration_seconds
        # If duration_seconds is not explicitly passed, inherit track duration if present
        if self.duration_seconds is None and self.track.duration_seconds is not None:
            object.__setattr__(self, "duration_seconds", self.track.duration_seconds)

        if self.duration_seconds is not None:
            if isinstance(self.duration_seconds, bool) or not isinstance(
                self.duration_seconds, int
            ):
                raise ValueError(
                    f"'duration_seconds' must be None or an integer, got {type(self.duration_seconds).__name__}"
                )
            if self.duration_seconds < 0:
                raise ValueError(
                    f"'duration_seconds' cannot be negative, got {self.duration_seconds}"
                )

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-friendly dictionary representation of this queue item."""
        return {
            "track": self.track.to_dict() if hasattr(self.track, "to_dict") else str(self.track),
            "position": self.position,
            "recommendation_score": self.recommendation_score,
            "duration_seconds": self.duration_seconds,
        }


@dataclass(frozen=True)
class Queue:
    """Immutable representation of a final ordered queue.

    Attributes:
        items: Defensive copy of ordered QueueItem objects.
        total_duration_seconds: Cumulative duration in seconds of tracks with known duration.
        target_duration_minutes: Optional target duration in minutes.
        requested_max_tracks: Optional maximum track cap requested by caller.
        duration_target_met: Boolean indicator if duration target was satisfied.
    """

    items: list[QueueItem]
    total_duration_seconds: int
    target_duration_minutes: int | None = None
    requested_max_tracks: int | None = None
    duration_target_met: bool = False

    def __post_init__(self) -> None:
        # Validate items collection
        if not isinstance(self.items, list):
            raise ValueError(
                f"'items' must be a list, got {type(self.items).__name__}"
            )

        # Validate items elements and strict 1-indexed sequential positions
        for idx, item in enumerate(self.items):
            if not isinstance(item, QueueItem):
                raise ValueError(
                    f"Element at index {idx} in 'items' is not a QueueItem instance, got {type(item).__name__}"
                )
            expected_position = idx + 1
            if item.position != expected_position:
                raise ValueError(
                    f"QueueItem at index {idx} has position {item.position}; "
                    f"expected strictly sequential 1-indexed position {expected_position}."
                )

        # Validate total_duration_seconds
        if isinstance(self.total_duration_seconds, bool) or not isinstance(
            self.total_duration_seconds, int
        ):
            raise ValueError(
                f"'total_duration_seconds' must be an integer, got {type(self.total_duration_seconds).__name__}"
            )
        if self.total_duration_seconds < 0:
            raise ValueError(
                f"'total_duration_seconds' cannot be negative, got {self.total_duration_seconds}"
            )

        expected_total_duration = sum(
            item.duration_seconds
            for item in self.items
            if item.duration_seconds is not None
        )
        if self.total_duration_seconds != expected_total_duration:
            raise ValueError(
                f"'total_duration_seconds' ({self.total_duration_seconds}) does not match "
                f"the sum of known item durations ({expected_total_duration})."
            )

        # Validate target_duration_minutes
        if self.target_duration_minutes is not None:
            if isinstance(self.target_duration_minutes, bool) or not isinstance(
                self.target_duration_minutes, int
            ):
                raise ValueError(
                    f"'target_duration_minutes' must be None or a positive integer, got {type(self.target_duration_minutes).__name__}"
                )
            if self.target_duration_minutes <= 0:
                raise ValueError(
                    f"'target_duration_minutes' must be a positive integer, got {self.target_duration_minutes}"
                )

        # Validate requested_max_tracks
        if self.requested_max_tracks is not None:
            if isinstance(self.requested_max_tracks, bool) or not isinstance(
                self.requested_max_tracks, int
            ):
                raise ValueError(
                    f"'requested_max_tracks' must be None or a positive integer, got {type(self.requested_max_tracks).__name__}"
                )
            if self.requested_max_tracks <= 0:
                raise ValueError(
                    f"'requested_max_tracks' must be a positive integer, got {self.requested_max_tracks}"
                )

        # Validate duration_target_met
        if not isinstance(self.duration_target_met, bool):
            raise ValueError(
                f"'duration_target_met' must be a bool, got {type(self.duration_target_met).__name__}"
            )

        # Defensive shallow copy of items list to ensure internal immutability
        object.__setattr__(self, "items", list(self.items))

    @property
    def size(self) -> int:
        """Return the number of items in the queue."""
        return len(self.items)

    @property
    def tracks(self) -> list[Track]:
        """Return the Track objects represented by the queue items."""
        return [item.track for item in self.items]

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-friendly dictionary representation of this Queue."""
        return {
            "items": [item.to_dict() for item in self.items],
            "total_duration_seconds": self.total_duration_seconds,
            "target_duration_minutes": self.target_duration_minutes,
            "requested_max_tracks": self.requested_max_tracks,
            "duration_target_met": self.duration_target_met,
            "size": self.size,
        }
