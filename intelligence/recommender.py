"""
intelligence/recommender.py

Recommendation-decision layer for the Personal Music Intelligence System (PMIS).

This module consumes ranked candidates (`RankedCandidate`) from `intelligence.ranking`,
applies recommendation-level eligibility rules and defensive deduplication, and
produces clean, typed `Recommendation` objects for downstream queue/UI layers.

Flow:
    User Query (str)
        ↓
    query_parser.py (ParsedQuery)
        ↓
    retrieval.py (RetrievalCandidate[])
        ↓
    ranking.py (RankedCandidate[])
        ↓
    recommender.py (THIS MODULE -> Recommendation[])
        ↓
    later queue / UI layer

Responsibilities:
    - Consume ranked candidates from ranking.py
    - Validate candidate integrity defensively
    - Deduplicate candidate tracks by canonical identity (youtube_video_id)
    - Apply recommendation eligibility filtering (minimum score threshold)
    - Preserve ranking order established by ranking.py
    - Assign 1-indexed recommendation rank numbers
    - Produce immutable Recommendation objects with score and explanation tags
    - Provide a clean, stable public recommendation API

This module performs RECOMMENDATION DECISIONS only. It does NOT:
    - Recompute semantic similarity or recalculate relevance scores
    - Perform vector search or query SQLite databases
    - Call OpenAI, ChromaDB, or YouTube APIs
    - Implement smart queue generation or playlist sequencing
    - Perform diversity optimization or track spacing
    - Implement personalization, listening history, or popularity weighting
    - Modify existing data structures or reorder candidates
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import config
from database.models import Track
from intelligence.query_parser import ParsedQuery
from intelligence.ranking import RankedCandidate
from logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Module Constants
# ---------------------------------------------------------------------------

DEFAULT_MIN_RECOMMENDATION_SCORE: Final[float] = 0.0
"""Conservative minimum score threshold for candidate recommendation eligibility."""


# ---------------------------------------------------------------------------
# Recommendation Data Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Recommendation:
    """Immutable representation of a final track recommendation.

    Attributes:
        track: Canonical Track entity.
        score: Authoritative recommendation relevance score [0.0, 1.0] from ranking.py.
        rank: 1-indexed recommendation position (1 = top recommendation).
        reasons: Machine-readable explanation tags describing recommendation factors.
        ranked_candidate: Underlying RankedCandidate instance for full traceability.
    """

    track: Track
    score: float
    rank: int
    reasons: list[str] = field(default_factory=list)
    ranked_candidate: RankedCandidate | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.track, Track):
            raise ValueError(f"'track' must be a Track instance, got {type(self.track).__name__}")

        if isinstance(self.score, bool) or not isinstance(self.score, (int, float)):
            raise ValueError(f"'score' must be a float, got {type(self.score).__name__}")

        if self.score < 0.0 or self.score > 1.0:
            raise ValueError(f"'score' must be between 0.0 and 1.0, got {self.score}")

        if isinstance(self.rank, bool) or not isinstance(self.rank, int) or self.rank < 1:
            raise ValueError(f"'rank' must be a positive 1-indexed integer, got {self.rank!r}")

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-friendly dictionary representation of this recommendation."""
        return {
            "track": self.track.to_dict() if hasattr(self.track, "to_dict") else str(self.track),
            "score": self.score,
            "rank": self.rank,
            "reasons": list(self.reasons),
            "ranked_candidate": self.ranked_candidate.to_dict()
            if self.ranked_candidate and hasattr(self.ranked_candidate, "to_dict")
            else None,
        }


# ---------------------------------------------------------------------------
# Input & Track Validation Helpers
# ---------------------------------------------------------------------------


def _validate_track(track: Any) -> None:
    """Defensively validate that a Track instance contains required non-empty attributes."""
    if not isinstance(track, Track):
        raise ValueError(f"Expected Track instance, got {type(track).__name__}")

    if not track.youtube_video_id or not track.youtube_video_id.strip():
        raise ValueError("Track missing valid 'youtube_video_id'.")

    if not track.clean_title or not track.clean_title.strip():
        raise ValueError("Track missing valid 'clean_title'.")

    if not track.youtube_url or not track.youtube_url.strip():
        raise ValueError("Track missing valid 'youtube_url'.")


def _validate_ranked_candidate(candidate: Any, index: int) -> None:
    """Defensively validate a RankedCandidate element."""
    if not isinstance(candidate, RankedCandidate):
        raise ValueError(
            f"Element at index {index} in ranked_candidates is not a RankedCandidate, "
            f"got {type(candidate).__name__}"
        )

    if not hasattr(candidate, "candidate") or candidate.candidate is None:
        raise ValueError(f"RankedCandidate at index {index} is missing internal 'candidate' field.")

    _validate_track(candidate.candidate.track)


# ---------------------------------------------------------------------------
# MMR (Maximal Marginal Relevance) Diversity Engine
# ---------------------------------------------------------------------------


def _calculate_pairwise_track_similarity(cand_a: RankedCandidate, cand_b: RankedCandidate) -> float:
    """Calculate similarity score [0.0, 1.0] between two ranked candidates."""
    t_a = cand_a.candidate.track
    t_b = cand_b.candidate.track
    sim = 0.0

    # 1. Primary Artist Overlap (weight 0.50)
    a1 = (t_a.primary_artist or "").lower().strip()
    a2 = (t_b.primary_artist or "").lower().strip()
    if a1 and a2 and (a1 in a2 or a2 in a1):
        sim += 0.50

    # 2. Primary Genre Overlap (weight 0.30)
    g1 = (t_a.genre or "").lower().strip()
    g2 = (t_b.genre or "").lower().strip()
    if g1 and g2 and g1 == g2:
        sim += 0.30

    # 3. Tempo / BPM Proximity (weight 0.20)
    if t_a.bpm and t_b.bpm and abs(t_a.bpm - t_b.bpm) < 12.0:
        sim += 0.20

    return min(1.0, sim)


def apply_mmr_diversity_selection(
    ranked_candidates: list[RankedCandidate],
    limit: int,
    lambda_param: float = 0.70,
) -> list[RankedCandidate]:
    """Select candidates using Maximal Marginal Relevance (MMR) for optimal relevance & artist diversity.

    Formula:
        MMR(c) = λ * relevance_score(c) - (1 - λ) * max_{s in S} similarity(c, s)
    """
    if not ranked_candidates:
        return []

    unselected = list(ranked_candidates)
    selected: list[RankedCandidate] = []

    # Always select highest relevance candidate first
    selected.append(unselected.pop(0))

    while unselected and len(selected) < limit:
        best_cand = None
        best_mmr_score = -999.0

        for cand in unselected:
            relevance = cand.final_score
            max_sim = max(_calculate_pairwise_track_similarity(cand, s) for s in selected) if selected else 0.0

            mmr_score = (lambda_param * relevance) - ((1.0 - lambda_param) * max_sim)
            if mmr_score > best_mmr_score:
                best_mmr_score = mmr_score
                best_cand = cand

        if best_cand:
            selected.append(best_cand)
            unselected.remove(best_cand)
        else:
            break

    return selected


# ---------------------------------------------------------------------------
# Core Recommendation Processing
# ---------------------------------------------------------------------------


def build_recommendations(
    ranked_candidates: list[RankedCandidate],
    parsed_query: ParsedQuery | None = None,
    limit: int | None = None,
    min_score: float = DEFAULT_MIN_RECOMMENDATION_SCORE,
    use_mmr_diversity: bool = True,
) -> list[Recommendation]:
    """Build filtered, deduplicated, and ranked Recommendation objects from ranked candidates."""
    if not isinstance(ranked_candidates, list):
        raise ValueError(f"ranked_candidates must be a list, got {type(ranked_candidates).__name__}")

    if parsed_query is not None and not isinstance(parsed_query, ParsedQuery):
        raise ValueError(f"parsed_query must be None or a ParsedQuery instance, got {type(parsed_query).__name__}")

    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError(f"limit must be None or a positive integer, got {limit!r}")

    if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
        raise ValueError(f"min_score must be a float, got {min_score!r}")

    for idx, candidate in enumerate(ranked_candidates):
        _validate_ranked_candidate(candidate, idx)

    if not ranked_candidates:
        logger.info("Recommendation requested for 0 ranked candidates. Returning empty list.")
        return []

    effective_limit = limit

    # Filter by score threshold & deduplicate by video ID first
    seen_video_ids: set[str] = set()
    eligible_candidates: list[RankedCandidate] = []

    for c in ranked_candidates:
        vid = c.candidate.track.youtube_video_id.strip()
        if vid not in seen_video_ids and c.final_score >= min_score:
            seen_video_ids.add(vid)
            eligible_candidates.append(c)

    # Apply MMR diversity selection if enabled
    if use_mmr_diversity and len(eligible_candidates) > 1 and effective_limit is not None:
        processed_candidates = apply_mmr_diversity_selection(eligible_candidates, limit=effective_limit)
    elif effective_limit is not None and effective_limit > 0:
        processed_candidates = eligible_candidates[:effective_limit]
    else:
        processed_candidates = eligible_candidates

    accepted_recommendations: list[Recommendation] = []
    for rank_idx, candidate in enumerate(processed_candidates, start=1):
        track = candidate.candidate.track
        reasons = list(candidate.ranking_reasons)
        if not reasons:
            if candidate.semantic_score > 0.0:
                reasons.append("semantic_match")
            if candidate.metadata_score > 0.0:
                reasons.append("metadata_match")

        recommendation = Recommendation(
            track=track,
            score=candidate.final_score,
            rank=rank_idx,
            reasons=reasons,
            ranked_candidate=candidate,
        )
        accepted_recommendations.append(recommendation)

    logger.info(
        "Recommendation stage completed: received=%d, eligible_above_threshold=%d, returned=%d (min_score=%.2f).",
        len(ranked_candidates),
        len(eligible_candidates),
        len(accepted_recommendations),
        min_score,
    )

    return accepted_recommendations


# ---------------------------------------------------------------------------
# Public Recommendation API
# ---------------------------------------------------------------------------


def recommend(
    ranked_candidates: list[RankedCandidate],
    parsed_query: ParsedQuery | None = None,
    limit: int | None = None,
    min_score: float = DEFAULT_MIN_RECOMMENDATION_SCORE,
    use_mmr_diversity: bool = False,
) -> list[Recommendation]:
    """Produce clean, typed recommendations from ranked candidates.

    Primary public API for the recommendation decision layer. Consumes ranked
    candidates from `intelligence.ranking`, applies eligibility filtering and
    defensive deduplication, and returns immutable `Recommendation` objects.

    Args:
        ranked_candidates: Scored candidates from ranking.py.
        parsed_query: Optional ParsedQuery instance containing original search context.
        limit: Optional maximum recommendation count. If None, returns all eligible candidates.
        min_score: Optional minimum score threshold for recommendations.
        use_mmr_diversity: Whether to apply MMR diversity re-ranking.

    Returns:
        List of Recommendation objects in authoritative ranked order.

    Raises:
        ValueError: If input candidates, parsed_query, or limit are invalid.
    """
    return build_recommendations(
        ranked_candidates=ranked_candidates,
        parsed_query=parsed_query,
        limit=limit,
        min_score=min_score,
        use_mmr_diversity=use_mmr_diversity,
    )
