"""
smart_queue/optimizer.py

Queue optimization layer of the Personal Music Intelligence System (PMIS).

This module is responsible for improving the ORDER of an already constructed Queue
(produced by smart_queue/builder.py) by optimizing transition flow between tracks.

Architecture Flow:
    Recommendations (recommender.py)
          ↓
    smart_queue/builder.py
          ↓
       Queue (smart_queue/models.py)
          ↓
    smart_queue/optimizer.py          ← THIS MODULE
          ↓
    optimized Queue
          ↓
    smart_queue/exporter.py

Responsibilities:
    - Consume pre-constructed Queue objects from smart_queue/builder.py
    - Preserve existing track membership, track count, duration, and recommendation scores
    - Preserve the original first queue item fixed at position 1
    - Calculate lightweight deterministic transition scores using actual Track metadata
      (mood overlap, genre continuity, language continuity, era continuity, artist bonus)
    - Balance recommendation score relevance (80%) with transition compatibility (20%)
    - Apply greedy O(n²) deterministic reordering with strict tie-breaking
    - Rebuild QueueItems with updated 1-indexed sequential positions
    - Preserve all queue-level metadata (total_duration_seconds, target_duration_minutes, etc.)

This module owns QUEUE ORDERING OPTIMIZATION ONLY. It does NOT:
    - Build queues or decide which tracks enter the queue
    - Perform recommendation, ranking, or retrieval logic
    - Access SQLite, ChromaDB, OpenAI, or YouTube Data API
    - Call external APIs or invent non-existent audio features
    - Add UI or Streamlit code
"""

from __future__ import annotations

from typing import Any, Final

import config
from database.models import Track
from logger import get_logger

from smart_queue.models import Queue, QueueItem

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Named Constants for Scoring Weights
# ---------------------------------------------------------------------------

# Transition continuity signal weights (must sum to 1.0)
MOOD_CONTINUITY_WEIGHT: Final[float] = 0.40
GENRE_CONTINUITY_WEIGHT: Final[float] = 0.30
LANGUAGE_CONTINUITY_WEIGHT: Final[float] = 0.15
ERA_CONTINUITY_WEIGHT: Final[float] = 0.10
ARTIST_CONTINUITY_WEIGHT: Final[float] = 0.05

# Composite score weights balancing recommendation relevance and transition flow (must sum to 1.0)
RECOMMENDATION_SCORE_WEIGHT: Final[float] = 0.80
TRANSITION_SCORE_WEIGHT: Final[float] = 0.20


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------


def _validate_optimize_queue_inputs(queue: Any, enabled: Any) -> bool:
    """Validate public inputs to optimize_queue strictly.

    Args:
        queue: Input object expected to be a valid Queue model.
        enabled: Optimization toggle (bool or None).

    Returns:
        Effective enabled boolean value.

    Raises:
        ValueError: If input parameters or queue elements fail validation contracts.
    """
    if queue is None:
        raise ValueError("'queue' must not be None.")

    if not isinstance(queue, Queue):
        raise ValueError(
            f"'queue' must be an authoritative Queue instance, got {type(queue).__name__}"
        )

    if enabled is not None:
        if isinstance(enabled, bool) is False:
            raise ValueError(
                f"'enabled' must be None or a boolean, got {type(enabled).__name__} ({enabled!r})"
            )

    if not isinstance(queue.items, list):
        raise ValueError(
            f"Queue 'items' must be a list, got {type(queue.items).__name__}"
        )

    for idx, item in enumerate(queue.items):
        if not isinstance(item, QueueItem):
            raise ValueError(
                f"Element at index {idx} in queue.items is not a QueueItem instance, "
                f"got {type(item).__name__}"
            )
        if not isinstance(item.track, Track):
            raise ValueError(
                f"QueueItem at index {idx} contains invalid Track entity, "
                f"got {type(item.track).__name__}"
            )
        if not item.track.youtube_video_id or not item.track.youtube_video_id.strip():
            raise ValueError(
                f"QueueItem at index {idx} Track is missing valid 'youtube_video_id'."
            )
        expected_position = idx + 1
        if item.position != expected_position:
            raise ValueError(
                f"QueueItem at index {idx} has position {item.position}; "
                f"expected strictly sequential 1-indexed position {expected_position}."
            )

    effective_enabled = (
        enabled
        if enabled is not None
        else getattr(config, "QUEUE_TRANSITION_SMOOTHING_ENABLED", True)
    )

    return effective_enabled


def _extract_normalized_string_set(items: list[str] | None) -> set[str]:
    """Extract a set of lowercased, stripped non-empty strings from a list."""
    if not items or not isinstance(items, list):
        return set()
    result: set[str] = set()
    for item in items:
        if isinstance(item, str):
            cleaned = item.strip().lower()
            if cleaned:
                result.add(cleaned)
    return result


def _compute_transition_compatibility(track_a: Track, track_b: Track) -> float:
    """Compute lightweight deterministic transition compatibility score in [0.0, 1.0] between two tracks.

    Utilizes only existing Track metadata signals:
        - mood overlap (Jaccard similarity)
        - genre continuity (exact match)
        - language continuity (exact match)
        - era_decade continuity (exact match)
        - primary_artist continuity (exact match small bonus)
    """
    # 1. Mood overlap (Jaccard similarity)
    mood_score = 0.0
    set_a = _extract_normalized_string_set(track_a.moods)
    set_b = _extract_normalized_string_set(track_b.moods)
    if set_a and set_b:
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        mood_score = intersection / union if union > 0 else 0.0

    # 2. Genre continuity
    genre_score = 0.0
    if (
        track_a.genre
        and track_b.genre
        and isinstance(track_a.genre, str)
        and isinstance(track_b.genre, str)
    ):
        if track_a.genre.strip().lower() == track_b.genre.strip().lower():
            genre_score = 1.0

    # 3. Language continuity
    language_score = 0.0
    if (
        track_a.language
        and track_b.language
        and isinstance(track_a.language, str)
        and isinstance(track_b.language, str)
    ):
        if track_a.language.strip().lower() == track_b.language.strip().lower():
            language_score = 1.0

    # 4. Era continuity
    era_score = 0.0
    if (
        track_a.era_decade
        and track_b.era_decade
        and isinstance(track_a.era_decade, str)
        and isinstance(track_b.era_decade, str)
    ):
        if track_a.era_decade.strip().lower() == track_b.era_decade.strip().lower():
            era_score = 1.0

    # 5. Primary artist continuity (using normalized artist set overlap)
    artist_score = 0.0
    from pipeline.enricher import split_artists
    artists_a = set(split_artists(track_a.primary_artist)) if track_a.primary_artist else set()
    artists_b = set(split_artists(track_b.primary_artist)) if track_b.primary_artist else set()
    if artists_a and artists_b:
        artists_a_lower = {a.lower() for a in artists_a}
        artists_b_lower = {b.lower() for b in artists_b}
        if artists_a_lower & artists_b_lower:
            artist_score = 1.0


    compatibility = (
        (MOOD_CONTINUITY_WEIGHT * mood_score)
        + (GENRE_CONTINUITY_WEIGHT * genre_score)
        + (LANGUAGE_CONTINUITY_WEIGHT * language_score)
        + (ERA_CONTINUITY_WEIGHT * era_score)
        + (ARTIST_CONTINUITY_WEIGHT * artist_score)
    )

    return min(max(compatibility, 0.0), 1.0)


def _calculate_candidate_combined_score(
    current_track: Track,
    candidate_item: QueueItem,
) -> float:
    """Calculate composite score balancing recommendation score and transition compatibility."""
    rec_score = (
        float(candidate_item.recommendation_score)
        if candidate_item.recommendation_score is not None
        else 0.0
    )
    rec_score = min(max(rec_score, 0.0), 1.0)

    trans_score = _compute_transition_compatibility(current_track, candidate_item.track)

    combined = (
        (RECOMMENDATION_SCORE_WEIGHT * rec_score)
        + (TRANSITION_SCORE_WEIGHT * trans_score)
    )
    return min(max(combined, 0.0), 1.0)


def _is_better_candidate(
    cand_a: QueueItem,
    comb_score_a: float,
    cand_b: QueueItem,
    comb_score_b: float,
) -> bool:
    """Determine if candidate A is strictly preferred over candidate B.

    Tie-breaking hierarchy (Section 18):
    1. Higher combined score
    2. Higher recommendation score
    3. Original queue position (lower 1-indexed position is preferred)
    4. Lexicographically smaller youtube_video_id
    """
    # 1. Higher combined score (rounded to 6 decimal places to prevent float precision artifacts)
    val_a = round(comb_score_a, 6)
    val_b = round(comb_score_b, 6)
    if val_a != val_b:
        return val_a > val_b

    # 2. Higher recommendation score (treating None as 0.0)
    rec_a = (
        round(float(cand_a.recommendation_score), 6)
        if cand_a.recommendation_score is not None
        else 0.0
    )
    rec_b = (
        round(float(cand_b.recommendation_score), 6)
        if cand_b.recommendation_score is not None
        else 0.0
    )
    if rec_a != rec_b:
        return rec_a > rec_b

    # 3. Original queue position (earlier position number is preferred)
    if cand_a.position != cand_b.position:
        return cand_a.position < cand_b.position

    # 4. Canonical youtube_video_id lexicographical comparison
    vid_a = cand_a.track.youtube_video_id.strip()
    vid_b = cand_b.track.youtube_video_id.strip()
    return vid_a < vid_b


# ---------------------------------------------------------------------------
# Public Queue Optimizer API
# ---------------------------------------------------------------------------


def optimize_queue(
    queue: Queue,
    enabled: bool | None = None,
) -> Queue:
    """Optimize the ordering of an already constructed PMIS Queue.

    Improves track order transition flow without changing recommendation quality,
    track membership, track count, durations, or total queue constraints.

    Args:
        queue: Authoritative Queue instance from smart_queue/builder.py.
        enabled: Optional flag to turn optimization on (True) or off (False).
                 Defaults to config.QUEUE_TRANSITION_SMOOTHING_ENABLED if None.

    Returns:
        A new Queue instance with deterministically optimized item positions,
        or the original queue if disabled or size <= 1.

    Raises:
        ValueError: If input parameters or queue structure fail validation.
    """
    effective_enabled = _validate_optimize_queue_inputs(queue, enabled)

    logger.info(
        "Queue optimization requested: size=%d, enabled_arg=%s, effective_enabled=%s",
        len(queue.items),
        str(enabled),
        effective_enabled,
    )

    if not effective_enabled:
        logger.info(
            "Queue optimization is disabled. Returning original queue unchanged (size=%d).",
            len(queue.items),
        )
        return queue

    if len(queue.items) <= 1:
        logger.info(
            "Queue size is %d (<= 1). No ordering optimization required.",
            len(queue.items),
        )
        return queue

    # Greedy optimization algorithm
    # 1. Keep original first item fixed at position 1
    optimized_items: list[QueueItem] = [queue.items[0]]
    remaining_candidates: list[QueueItem] = list(queue.items[1:])

    while remaining_candidates:
        current_track = optimized_items[-1].track

        best_candidate = remaining_candidates[0]
        best_comb_score = _calculate_candidate_combined_score(
            current_track, best_candidate
        )

        for cand in remaining_candidates[1:]:
            cand_comb_score = _calculate_candidate_combined_score(
                current_track, cand
            )
            if _is_better_candidate(
                cand, cand_comb_score, best_candidate, best_comb_score
            ):
                best_candidate = cand
                best_comb_score = cand_comb_score

        optimized_items.append(best_candidate)
        remaining_candidates.remove(best_candidate)

    # Rebuild QueueItems with updated 1-indexed sequential positions
    rebuilt_items: list[QueueItem] = []
    for idx, item in enumerate(optimized_items):
        rebuilt_item = QueueItem(
            track=item.track,
            position=idx + 1,
            recommendation_score=item.recommendation_score,
            duration_seconds=item.duration_seconds,
        )
        rebuilt_items.append(rebuilt_item)

    # Check whether ordering changed
    orig_vids = [item.track.youtube_video_id for item in queue.items]
    opt_vids = [item.track.youtube_video_id for item in rebuilt_items]
    ordering_changed = (orig_vids != opt_vids)

    # Verify track identity preservation
    if sorted(orig_vids) != sorted(opt_vids):
        raise RuntimeError("Queue optimization error: track membership changed.")

    logger.info(
        "Queue optimization completed: initial_size=%d, final_size=%d, ordering_changed=%s",
        len(queue.items),
        len(rebuilt_items),
        ordering_changed,
    )

    return Queue(
        items=rebuilt_items,
        total_duration_seconds=queue.total_duration_seconds,
        target_duration_minutes=queue.target_duration_minutes,
        requested_max_tracks=queue.requested_max_tracks,
        duration_target_met=queue.duration_target_met,
    )
