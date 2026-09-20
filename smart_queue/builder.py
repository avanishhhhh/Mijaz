"""
smart_queue/builder.py

Smart Queue construction layer of the Personal Music Intelligence System (PMIS).

This module is responsible for constructing a basic playable `Queue` model from
already-selected recommendations (`Recommendation` objects from `intelligence.recommender`).

Architecture Flow:
    User Query (str)
        ↓
    query_parser.py (ParsedQuery)
        ↓
    retrieval.py (RetrievalCandidate[])
        ↓
    ranking.py (RankedCandidate[])
        ↓
    recommender.py (Recommendation[])
        ↓
    smart_queue/builder.py (THIS MODULE -> Queue)
        ↓
    smart_queue/models.py (Queue, QueueItem)
        ↓
    smart_queue/optimizer.py (Queue optimization)
        ↓
    smart_queue/exporter.py (YouTube export)

Responsibilities:
    - Consume pre-selected Recommendation objects from recommender.py
    - Validate input recommendation elements and Track integrity strictly
    - Perform deterministic deduplication by canonical identity (youtube_video_id)
    - Preserve authoritative recommendation order (no re-sorting or score reweighting)
    - Enforce target duration and max_tracks constraints
    - Handle known and unknown track durations safely
    - Construct authoritative Queue and QueueItem models defined in smart_queue/models.py

This module owns QUEUE CONSTRUCTION ONLY. It does NOT:
    - Perform queue optimization or transition smoothing (belongs to smart_queue/optimizer.py)
    - Perform recommendation, ranking, or retrieval logic
    - Access SQLite, ChromaDB, OpenAI, or YouTube Data API
    - Export playlists to YouTube or issue network requests
    - Add UI or Streamlit code
"""

from __future__ import annotations

from typing import Any, Final

import config
from database.models import Track
from intelligence.recommender import Recommendation
from logger import get_logger

from smart_queue.models import Queue, QueueItem

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Module Constants for Overshoot Tolerance
# ---------------------------------------------------------------------------

DEFAULT_OVERSHOOT_TOLERANCE_SECONDS: Final[int] = 180
"""Default maximum acceptable duration overshoot (3 minutes) to avoid underfilled queues."""

OVERSHOOT_TOLERANCE_RATIO: Final[float] = 0.10
"""Proportion of target duration used to compute dynamic overshoot tolerance."""


# ---------------------------------------------------------------------------
# Input Validation Helpers
# ---------------------------------------------------------------------------


def _validate_recommendation_item(rec: Any, index: int) -> None:
    """Defensively validate a Recommendation element and its underlying Track entity."""
    if not isinstance(rec, Recommendation):
        raise ValueError(
            f"Element at index {index} in 'recommendations' is not a Recommendation instance, "
            f"got {type(rec).__name__}"
        )

    if not hasattr(rec, "track") or not isinstance(rec.track, Track):
        raise ValueError(
            f"Recommendation at index {index} is missing a valid Track entity, "
            f"got {type(getattr(rec, 'track', None)).__name__}"
        )

    track = rec.track
    if not track.youtube_video_id or not track.youtube_video_id.strip():
        raise ValueError(
            f"Track in recommendation at index {index} missing valid 'youtube_video_id'."
        )

    if not track.clean_title or not track.clean_title.strip():
        raise ValueError(
            f"Track in recommendation at index {index} missing valid 'clean_title'."
        )

    if not track.youtube_url or not track.youtube_url.strip():
        raise ValueError(
            f"Track in recommendation at index {index} missing valid 'youtube_url'."
        )


def _validate_build_inputs(
    recommendations: Any,
    target_duration_minutes: Any,
    max_tracks: Any,
) -> int:
    """Validate user-supplied arguments to build_queue strictly and return effective target duration."""
    if not isinstance(recommendations, list):
        raise ValueError(
            f"'recommendations' must be a list, got {type(recommendations).__name__}"
        )

    for idx, rec in enumerate(recommendations):
        _validate_recommendation_item(rec, idx)

    if target_duration_minutes is not None:
        if isinstance(target_duration_minutes, bool):
            raise ValueError(
                f"'target_duration_minutes' cannot be a boolean, got {target_duration_minutes!r}"
            )
        if not isinstance(target_duration_minutes, int):
            raise ValueError(
                f"'target_duration_minutes' must be an integer or None, got {type(target_duration_minutes).__name__}"
            )
        if target_duration_minutes <= 0:
            raise ValueError(
                f"'target_duration_minutes' must be a positive integer, got {target_duration_minutes}"
            )
        if (
            target_duration_minutes < config.MIN_QUEUE_DURATION_MINUTES
            or target_duration_minutes > config.MAX_QUEUE_DURATION_MINUTES
        ):
            raise ValueError(
                f"'target_duration_minutes' must be between {config.MIN_QUEUE_DURATION_MINUTES} "
                f"and {config.MAX_QUEUE_DURATION_MINUTES}, got {target_duration_minutes}"
            )
        effective_target_duration = target_duration_minutes
    else:
        effective_target_duration = config.DEFAULT_QUEUE_DURATION_MINUTES

    if max_tracks is not None:
        if isinstance(max_tracks, bool):
            raise ValueError(
                f"'max_tracks' cannot be a boolean, got {max_tracks!r}"
            )
        if not isinstance(max_tracks, int) or max_tracks <= 0:
            raise ValueError(
                f"'max_tracks' must be a positive integer or None, got {max_tracks!r}"
            )

    return effective_target_duration


# ---------------------------------------------------------------------------
# Public Queue Builder API
# ---------------------------------------------------------------------------


def build_queue(
    recommendations: list[Recommendation],
    target_duration_minutes: int | None = None,
    max_tracks: int | None = None,
) -> Queue:
    """Construct a basic playable Queue from pre-selected recommendations.

    Consumes ranked recommendation objects, applies deterministic deduplication,
    enforces duration and max_tracks constraints while preserving recommendation order,
    and returns an authoritative Queue model instance defined by smart_queue/models.py.

    Args:
        recommendations: Pre-selected Recommendation objects from recommender.py.
        target_duration_minutes: Target queue duration in minutes. Defaults to config.DEFAULT_QUEUE_DURATION_MINUTES.
        max_tracks: Optional explicit maximum track count cap.

    Returns:
        Authoritative Queue model containing ordered QueueItem instances and metadata.

    Raises:
        ValueError: If input recommendations, target_duration_minutes, or max_tracks fail validation.
    """
    effective_target_duration = _validate_build_inputs(
        recommendations=recommendations,
        target_duration_minutes=target_duration_minutes,
        max_tracks=max_tracks,
    )

    logger.info(
        "Queue construction started: input_recommendations=%d, target_duration_minutes=%d, max_tracks=%s",
        len(recommendations),
        effective_target_duration,
        str(max_tracks),
    )

    # Return valid empty queue if recommendations list is empty
    if not recommendations:
        logger.info("Empty recommendations provided. Returning valid empty Queue model.")
        return Queue(
            items=[],
            total_duration_seconds=0,
            target_duration_minutes=effective_target_duration,
            requested_max_tracks=max_tracks,
            duration_target_met=False,
        )

    # 1. Deterministic deduplication by youtube_video_id preserving first occurrence
    deduped_recommendations: list[Recommendation] = []
    seen_video_ids: set[str] = set()
    duplicate_count = 0

    for rec in recommendations:
        vid = rec.track.youtube_video_id.strip()
        if vid not in seen_video_ids:
            seen_video_ids.add(vid)
            deduped_recommendations.append(rec)
        else:
            duplicate_count += 1
            logger.debug("Skipping duplicate track youtube_video_id=%s", vid)

    # 2. Track duration and size constraint processing
    target_seconds = effective_target_duration * 60
    overshoot_tolerance = max(
        DEFAULT_OVERSHOOT_TOLERANCE_SECONDS,
        int(target_seconds * OVERSHOOT_TOLERANCE_RATIO),
    )

    all_unknown = all(rec.track.duration_seconds is None for rec in deduped_recommendations)

    selected_recommendations: list[Recommendation] = []
    current_duration_seconds = 0

    if all_unknown:
        fallback_cap = (
            max_tracks
            if max_tracks is not None
            else config.DEFAULT_QUEUE_SIZE
        )
        selected_recommendations = list(deduped_recommendations[:fallback_cap])
        logger.info(
            "All candidate tracks have unknown duration. Applied fallback queue size cap=%d.",
            fallback_cap,
        )
    else:
        for idx, rec in enumerate(deduped_recommendations):
            if max_tracks is not None and len(selected_recommendations) >= max_tracks:
                logger.debug("Reached max_tracks limit of %d.", max_tracks)
                break

            dur = rec.track.duration_seconds

            if dur is None:
                selected_recommendations.append(rec)
            else:
                new_duration = current_duration_seconds + dur
                if new_duration <= target_seconds:
                    selected_recommendations.append(rec)
                    current_duration_seconds = new_duration
                    if current_duration_seconds == target_seconds:
                        logger.debug("Reached target duration exactly.")
                        break
                else:
                    overshoot = new_duration - target_seconds
                    if current_duration_seconds == 0:
                        # Single track exceeds target duration
                        shorter_exists = any(
                            r.track.duration_seconds is not None
                            and r.track.duration_seconds <= target_seconds
                            for r in deduped_recommendations[idx + 1 :]
                        )
                        if not shorter_exists:
                            selected_recommendations.append(rec)
                            current_duration_seconds = new_duration
                            break
                        else:
                            continue
                    else:
                        if overshoot <= overshoot_tolerance:
                            selected_recommendations.append(rec)
                            current_duration_seconds = new_duration
                            logger.debug(
                                "Accepted small duration overshoot (+%ds).",
                                overshoot,
                            )
                            break
                        else:
                            # Overshoot too large; try looking at subsequent shorter tracks
                            continue

    # 3. Construct QueueItem instances maintaining 1-indexed sequence
    queue_items: list[QueueItem] = []
    for idx, rec in enumerate(selected_recommendations):
        item = QueueItem(
            track=rec.track,
            position=idx + 1,
            recommendation_score=rec.score,
            duration_seconds=rec.track.duration_seconds,
        )
        queue_items.append(item)

    total_duration = sum(
        item.duration_seconds
        for item in queue_items
        if item.duration_seconds is not None
    )
    unknown_duration_count = sum(
        1 for item in queue_items if item.duration_seconds is None
    )

    # Determine if duration target was met
    duration_target_met = (
        total_duration >= target_seconds
        or (
            total_duration > 0
            and (target_seconds - total_duration) <= overshoot_tolerance
            and len(deduped_recommendations) > 0
        )
    )

    # 4. Defensive post-construction validation
    assert len(queue_items) == len(selected_recommendations)
    if max_tracks is not None:
        assert len(queue_items) <= max_tracks
    assert total_duration == current_duration_seconds

    logger.info(
        "Queue construction completed: selected_tracks=%d, duplicate_tracks_skipped=%d, "
        "total_duration_seconds=%d, unknown_duration_count=%d, target_met=%s",
        len(queue_items),
        duplicate_count,
        total_duration,
        unknown_duration_count,
        duration_target_met,
    )

    return Queue(
        items=queue_items,
        total_duration_seconds=total_duration,
        target_duration_minutes=effective_target_duration,
        requested_max_tracks=max_tracks,
        duration_target_met=duration_target_met,
    )
