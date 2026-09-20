"""
intelligence/smart_queue.py

Smart Queue generation layer for the Personal Music Intelligence System (PMIS).

This module takes already-selected recommendations (`Recommendation`) from
`intelligence.recommender` and constructs a playable, ordered, constrained
`SmartQueue`.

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
    smart_queue.py (THIS MODULE -> SmartQueue)
        ↓
    later UI / playback / YouTube export layer

Responsibilities:
    - Queue construction from Recommendation objects
    - Enforce target duration and max track size constraints
    - Defensive deduplication by canonical identity (youtube_video_id)
    - Preserve authoritative recommendation ranking order (when smoothing is disabled)
    - Optional deterministic transition smoothing using existing Track metadata signals
    - Produce immutable SmartQueue result objects with complete metadata
    - Provide a clean, stable public queue generation API

This module performs QUEUE GENERATION only. It does NOT:
    - Compute recommendation relevance or recalculate scores
    - Perform vector search or query SQLite databases
    - Call OpenAI, ChromaDB, or YouTube APIs
    - Export playlists to YouTube or issue raw SQL
    - Implement Streamlit UI or playback controls
    - Implement Music DNA clustering or rediscovery logic
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import config
from database.models import Track
from intelligence.recommender import Recommendation
from logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Module Constants
# ---------------------------------------------------------------------------

DEFAULT_OVERSHOOT_TOLERANCE_SECONDS: Final[int] = 180
"""Default maximum acceptable duration overshoot (3 minutes) to avoid underfilled queues."""

OVERSHOOT_TOLERANCE_RATIO: Final[float] = 0.10
"""Proportion of target duration used to compute dynamic overshoot tolerance."""

# Continuity weights for transition smoothing (must sum to 1.0)
MOOD_CONTINUITY_WEIGHT: Final[float] = 0.40
GENRE_CONTINUITY_WEIGHT: Final[float] = 0.30
LANGUAGE_CONTINUITY_WEIGHT: Final[float] = 0.15
ERA_CONTINUITY_WEIGHT: Final[float] = 0.15

TRANSITION_SCORE_WEIGHT: Final[float] = 0.20
RECOMMENDATION_SCORE_WEIGHT: Final[float] = 0.80


# ---------------------------------------------------------------------------
# Smart Queue Result Data Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SmartQueue:
    """Immutable representation of a generated Smart Queue.

    Attributes:
        tracks: Ordered list of Track objects in playable sequence.
        total_duration_seconds: Cumulative duration in seconds of tracks with known duration.
        target_duration_minutes: Target duration in minutes applied during queue generation.
        requested_max_tracks: Explicit max_tracks cap requested by caller, or None if uncapped.
        transition_smoothing_enabled: Whether transition smoothing was applied to queue ordering.
        source_recommendations: Underlying Recommendation objects for traceability.
        unknown_duration_track_count: Number of tracks in the queue with unknown duration.
    """

    tracks: list[Track]
    total_duration_seconds: int
    target_duration_minutes: int
    requested_max_tracks: int | None
    transition_smoothing_enabled: bool
    source_recommendations: list[Recommendation] = field(default_factory=list)
    unknown_duration_track_count: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.tracks, list):
            raise ValueError(f"'tracks' must be a list, got {type(self.tracks).__name__}")

        for idx, track in enumerate(self.tracks):
            if not isinstance(track, Track):
                raise ValueError(f"Element at index {idx} in tracks is not a Track, got {type(track).__name__}")

        if (
            isinstance(self.total_duration_seconds, bool)
            or not isinstance(self.total_duration_seconds, int)
            or self.total_duration_seconds < 0
        ):
            raise ValueError(
                f"'total_duration_seconds' must be a non-negative integer, got {self.total_duration_seconds!r}"
            )

        if (
            isinstance(self.target_duration_minutes, bool)
            or not isinstance(self.target_duration_minutes, int)
            or self.target_duration_minutes <= 0
        ):
            raise ValueError(
                f"'target_duration_minutes' must be a positive integer, got {self.target_duration_minutes!r}"
            )

        if self.requested_max_tracks is not None:
            if (
                isinstance(self.requested_max_tracks, bool)
                or not isinstance(self.requested_max_tracks, int)
                or self.requested_max_tracks <= 0
            ):
                raise ValueError(
                    f"'requested_max_tracks' must be None or a positive integer, got {self.requested_max_tracks!r}"
                )

        if not isinstance(self.transition_smoothing_enabled, bool):
            raise ValueError(
                f"'transition_smoothing_enabled' must be a bool, got {type(self.transition_smoothing_enabled).__name__}"
            )

        if (
            isinstance(self.unknown_duration_track_count, bool)
            or not isinstance(self.unknown_duration_track_count, int)
            or self.unknown_duration_track_count < 0
        ):
            raise ValueError(
                f"'unknown_duration_track_count' must be a non-negative integer, got {self.unknown_duration_track_count!r}"
            )

    @property
    def requested_size(self) -> int | None:
        """Alias for requested_max_tracks for UI/caller convenience."""
        return self.requested_max_tracks

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-friendly dictionary representation of this SmartQueue."""
        return {
            "tracks": [t.to_dict() if hasattr(t, "to_dict") else str(t) for t in self.tracks],
            "total_duration_seconds": self.total_duration_seconds,
            "target_duration_minutes": self.target_duration_minutes,
            "requested_max_tracks": self.requested_max_tracks,
            "requested_size": self.requested_size,
            "transition_smoothing_enabled": self.transition_smoothing_enabled,
            "source_recommendations": [
                r.to_dict() if hasattr(r, "to_dict") else str(r) for r in self.source_recommendations
            ],
            "unknown_duration_track_count": self.unknown_duration_track_count,
            "queue_size": len(self.tracks),
        }


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------


def _validate_recommendation(rec: Any, index: int) -> None:
    """Defensively validate a Recommendation element."""
    if not isinstance(rec, Recommendation):
        raise ValueError(
            f"Element at index {index} in recommendations is not a Recommendation instance, "
            f"got {type(rec).__name__}"
        )

    if not hasattr(rec, "track") or not isinstance(rec.track, Track):
        raise ValueError(f"Recommendation at index {index} is missing valid Track entity.")

    track = rec.track
    if not track.youtube_video_id or not track.youtube_video_id.strip():
        raise ValueError(f"Track in recommendation at index {index} missing 'youtube_video_id'.")


def _validate_inputs(
    recommendations: Any,
    target_duration_minutes: Any,
    max_tracks: Any,
    smooth_transitions: Any,
) -> None:
    """Validate all user-supplied inputs to build_queue strictly."""
    if not isinstance(recommendations, list):
        raise ValueError(f"recommendations must be a list, got {type(recommendations).__name__}")

    for idx, rec in enumerate(recommendations):
        _validate_recommendation(rec, idx)

    if target_duration_minutes is not None:
        if isinstance(target_duration_minutes, bool):
            raise ValueError(f"target_duration_minutes cannot be a boolean, got {target_duration_minutes!r}")

        if not isinstance(target_duration_minutes, int):
            raise ValueError(
                f"target_duration_minutes must be an integer or None, got {type(target_duration_minutes).__name__}"
            )

        if (
            target_duration_minutes < config.MIN_QUEUE_DURATION_MINUTES
            or target_duration_minutes > config.MAX_QUEUE_DURATION_MINUTES
        ):
            raise ValueError(
                f"target_duration_minutes must be between {config.MIN_QUEUE_DURATION_MINUTES} "
                f"and {config.MAX_QUEUE_DURATION_MINUTES}, got {target_duration_minutes}"
            )

    if max_tracks is not None:
        if isinstance(max_tracks, bool):
            raise ValueError(f"max_tracks cannot be a boolean, got {max_tracks!r}")

        if not isinstance(max_tracks, int) or max_tracks <= 0:
            raise ValueError(f"max_tracks must be a positive integer or None, got {max_tracks!r}")

    if smooth_transitions is not None:
        if not isinstance(smooth_transitions, bool):
            raise ValueError(f"smooth_transitions must be a bool or None, got {type(smooth_transitions).__name__}")


# ---------------------------------------------------------------------------
# Transition Continuity Optimization
# ---------------------------------------------------------------------------


def _compute_transition_continuity(track_a: Track, track_b: Track) -> float:
    """Compute deterministic metadata transition continuity score in [0.0, 1.0] between two tracks.

    Utilizes ONLY actual existing metadata fields on Track:
        - moods (Jaccard similarity)
        - genre (exact match)
        - language (exact match)
        - era_decade (exact match)
    """
    # 1. Mood overlap (Jaccard similarity)
    mood_score = 0.0
    if track_a.moods and track_b.moods:
        set_a = {m.strip().lower() for m in track_a.moods if m and m.strip()}
        set_b = {m.strip().lower() for m in track_b.moods if m and m.strip()}
        if set_a and set_b:
            intersection = len(set_a & set_b)
            union = len(set_a | set_b)
            mood_score = intersection / union if union > 0 else 0.0

    # 2. Genre continuity
    genre_score = 0.0
    if track_a.genre and track_b.genre:
        if track_a.genre.strip().lower() == track_b.genre.strip().lower():
            genre_score = 1.0

    # 3. Language continuity
    language_score = 0.0
    if track_a.language and track_b.language:
        if track_a.language.strip().lower() == track_b.language.strip().lower():
            language_score = 1.0

    # 4. Era continuity
    era_score = 0.0
    if track_a.era_decade and track_b.era_decade:
        if track_a.era_decade.strip().lower() == track_b.era_decade.strip().lower():
            era_score = 1.0

    continuity = (
        (MOOD_CONTINUITY_WEIGHT * mood_score)
        + (GENRE_CONTINUITY_WEIGHT * genre_score)
        + (LANGUAGE_CONTINUITY_WEIGHT * language_score)
        + (ERA_CONTINUITY_WEIGHT * era_score)
    )

    return min(max(continuity, 0.0), 1.0)


def _apply_transition_smoothing(selected_recs: list[Recommendation]) -> list[Recommendation]:
    """Apply greedy deterministic transition smoothing to selected recommendations.

    Rules:
        1. Keep the highest-ranked track (index 0) as the anchor / first track.
        2. Sequentially select the remaining candidate with the highest composite score:
               composite = (0.80 * recommendation_score) + (0.20 * continuity_score)
        3. Break ties deterministically using recommendation rank ascending and youtube_video_id ascending.
    """
    if len(selected_recs) <= 1:
        return list(selected_recs)

    smoothed_recs: list[Recommendation] = [selected_recs[0]]
    remaining_pool: list[Recommendation] = list(selected_recs[1:])

    while remaining_pool:
        current_track = smoothed_recs[-1].track

        # Pre-sort remaining candidates deterministically by rank ascending, then video_id ascending
        remaining_pool.sort(key=lambda r: (r.rank, r.track.youtube_video_id))

        best_rec = max(
            remaining_pool,
            key=lambda r: (
                round(
                    RECOMMENDATION_SCORE_WEIGHT * r.score
                    + TRANSITION_SCORE_WEIGHT * _compute_transition_continuity(current_track, r.track),
                    6,
                ),
                round(r.score, 6),
            ),
        )

        smoothed_recs.append(best_rec)
        remaining_pool.remove(best_rec)

    return smoothed_recs


# ---------------------------------------------------------------------------
# Core Smart Queue Generation
# ---------------------------------------------------------------------------


def build_queue(
    recommendations: list[Recommendation],
    target_duration_minutes: int | None = None,
    max_tracks: int | None = None,
    smooth_transitions: bool | None = None,
) -> SmartQueue:
    """Build a playable, constrained Smart Queue from pre-selected recommendations.

    Primary public API for the Smart Queue layer.

    Args:
        recommendations: Pre-selected Recommendation objects from recommender.py.
        target_duration_minutes: Target queue duration in minutes. Defaults to config.DEFAULT_QUEUE_DURATION_MINUTES.
        max_tracks: Optional explicit track count cap. Respects both duration and size if specified.
        smooth_transitions: Whether to optimize transition flow. Defaults to config.QUEUE_TRANSITION_SMOOTHING_ENABLED.

    Returns:
        Immutable SmartQueue containing ordered tracks and queue execution metadata.

    Raises:
        ValueError: If any input fails validation contracts.
    """
    _validate_inputs(recommendations, target_duration_minutes, max_tracks, smooth_transitions)

    effective_target_duration = (
        target_duration_minutes
        if target_duration_minutes is not None
        else config.DEFAULT_QUEUE_DURATION_MINUTES
    )
    effective_max_tracks = max_tracks
    effective_smooth = (
        smooth_transitions
        if smooth_transitions is not None
        else config.QUEUE_TRANSITION_SMOOTHING_ENABLED
    )

    logger.info(
        "Smart Queue generation started: candidates=%d, target_duration=%dm, max_tracks=%s, smooth_transitions=%s",
        len(recommendations),
        effective_target_duration,
        str(effective_max_tracks),
        effective_smooth,
    )

    if not recommendations:
        logger.info("Smart Queue requested with 0 recommendations. Returning empty SmartQueue.")
        return SmartQueue(
            tracks=[],
            total_duration_seconds=0,
            target_duration_minutes=effective_target_duration,
            requested_max_tracks=effective_max_tracks,
            transition_smoothing_enabled=effective_smooth,
            source_recommendations=[],
            unknown_duration_track_count=0,
        )

    # 1. Deduplicate by canonical identity (youtube_video_id), preserving first occurrence
    deduped_recs: list[Recommendation] = []
    seen_video_ids: set[str] = set()

    for rec in recommendations:
        video_id = rec.track.youtube_video_id.strip()
        if video_id not in seen_video_ids:
            seen_video_ids.add(video_id)
            deduped_recs.append(rec)
        else:
            logger.debug("Smart Queue skipping duplicate track video_id=%s", video_id)

    # 2. Track duration and size constraint processing
    target_seconds = effective_target_duration * 60
    overshoot_tolerance = max(
        DEFAULT_OVERSHOOT_TOLERANCE_SECONDS,
        int(target_seconds * OVERSHOOT_TOLERANCE_RATIO),
    )

    all_unknown = all(rec.track.duration_seconds is None for rec in deduped_recs)

    selected_recs: list[Recommendation] = []
    current_duration_seconds = 0

    if all_unknown:
        fallback_cap = (
            effective_max_tracks
            if effective_max_tracks is not None
            else config.DEFAULT_QUEUE_SIZE
        )
        selected_recs = list(deduped_recs[:fallback_cap])
        logger.info(
            "All candidate tracks have unknown duration. Applied fallback queue size cap=%d.",
            fallback_cap,
        )
    else:
        for idx, rec in enumerate(deduped_recs):
            if effective_max_tracks is not None and len(selected_recs) >= effective_max_tracks:
                logger.debug("Smart Queue reached max_tracks limit of %d.", effective_max_tracks)
                break

            dur = rec.track.duration_seconds

            if dur is None:
                selected_recs.append(rec)
            else:
                new_duration = current_duration_seconds + dur
                if new_duration <= target_seconds:
                    selected_recs.append(rec)
                    current_duration_seconds = new_duration
                    if current_duration_seconds == target_seconds:
                        logger.debug("Smart Queue reached target duration exactly.")
                        break
                else:
                    overshoot = new_duration - target_seconds
                    if current_duration_seconds == 0:
                        # Single track exceeds target duration
                        shorter_exists = any(
                            r.track.duration_seconds is not None
                            and r.track.duration_seconds <= target_seconds
                            for r in deduped_recs[idx + 1 :]
                        )
                        if not shorter_exists:
                            selected_recs.append(rec)
                            current_duration_seconds = new_duration
                            break
                        else:
                            continue
                    else:
                        if overshoot <= overshoot_tolerance:
                            selected_recs.append(rec)
                            current_duration_seconds = new_duration
                            logger.debug(
                                "Smart Queue accepted small duration overshoot (+%ds).",
                                overshoot,
                            )
                            break
                        else:
                            # Overshoot too large; try looking at subsequent shorter tracks
                            continue

    # 3. Apply optional transition smoothing
    if effective_smooth and len(selected_recs) > 1:
        final_recs = _apply_transition_smoothing(selected_recs)
    else:
        final_recs = list(selected_recs)

    final_tracks = [rec.track for rec in final_recs]
    total_known_duration = sum(
        t.duration_seconds for t in final_tracks if t.duration_seconds is not None
    )
    unknown_count = sum(1 for t in final_tracks if t.duration_seconds is None)

    logger.info(
        "Smart Queue generation completed: candidates=%d, selected=%d, known_duration=%ds, unknown_count=%d, smooth=%s",
        len(recommendations),
        len(final_tracks),
        total_known_duration,
        unknown_count,
        effective_smooth,
    )

    return SmartQueue(
        tracks=final_tracks,
        total_duration_seconds=total_known_duration,
        target_duration_minutes=effective_target_duration,
        requested_max_tracks=effective_max_tracks,
        transition_smoothing_enabled=effective_smooth,
        source_recommendations=final_recs,
        unknown_duration_track_count=unknown_count,
    )
