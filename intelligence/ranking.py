"""
intelligence/ranking.py

Candidate scoring and ranking layer for the Personal Music Intelligence System (PMIS).

This module takes a list of candidate tracks (`RetrievalCandidate`) retrieved by
`intelligence.retrieval` and scores/ranks them against the user's explicit intent
and search parameters (`ParsedQuery`).

Flow:
    User Query (str)
        ↓
    query_parser.py (ParsedQuery)
        ↓
    retrieval.py (RetrievalCandidate[])
        ↓
    ranking.py (THIS MODULE -> RankedCandidate[])
        ↓
    recommender.py

Scoring Model:
    The scoring system is transparent, deterministic, and bounded to [0.0, 1.0].
    Scores are computed from three components:

    1. Semantic Score (`semantic_score`):
       Derived from `RetrievalCandidate.similarity_score` [0.0, 1.0].
       Weighted by `SEMANTIC_WEIGHT` (0.60).

    2. Metadata Score (`metadata_score`):
       Calculated as (matched_explicit_constraints / total_explicit_constraints) [0.0, 1.0]
       for fields present in `ParsedQuery` (artist, composer, language, genre, era,
       year, moods, featured actors).
       Weighted by `METADATA_WEIGHT` (0.35).
       If no explicit metadata filters exist in ParsedQuery, metadata_score is 0.0
       and the semantic weight is dynamically scaled to ensure semantic queries
       are not penalized.

    3. Dual-Source Bonus (`source_bonus`):
       A small bonus (`DUAL_SOURCE_BONUS` = 0.05) awarded when a candidate is retrieved
       by BOTH deterministic metadata filtering AND vector semantic search.

    Final Score Formula:
        final_score = clamp( (semantic_score * weight) + (metadata_score * METADATA_WEIGHT) + source_bonus, 0.0, 1.0 )

Sorting & Tie-Breaking:
    Results are sorted deterministically in descending order of relevance:
        1. final_score descending
        2. semantic_score descending
        3. metadata_score descending
        4. track.track_id ascending

This module performs RANKING ONLY. It does NOT:
    - Perform SQL database or ChromaDB queries
    - Generate vector embeddings or call OpenAI APIs
    - Call YouTube APIs or yt-dlp
    - Perform recommendation, queue generation, or rediscovery logic
    - Enforce diversity or penalize repeat artists
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import config
from intelligence.query_parser import ParsedQuery
from intelligence.retrieval import RetrievalCandidate
from logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Module-Level Ranking Constants & Weights
# ---------------------------------------------------------------------------

SEMANTIC_WEIGHT: Final[float] = 0.60
"""Primary weight applied to semantic vector similarity scores."""

METADATA_WEIGHT: Final[float] = 0.35
"""Secondary weight applied to explicit metadata constraint match scores."""

DUAL_SOURCE_BONUS: Final[float] = 0.05
"""Small evidence bonus awarded to candidates retrieved via both metadata and vector search."""


# ---------------------------------------------------------------------------
# Ranked Candidate Data Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RankedCandidate:
    """Immutable representation of a scored and ranked track candidate.

    Attributes:
        candidate: Authoritative RetrievalCandidate instance.
        final_score: Combined relevance score normalized to [0.0, 1.0].
        semantic_score: Cosine similarity score [0.0, 1.0] from vector retrieval.
        metadata_score: Proportion of explicit query metadata filters matched [0.0, 1.0].
        source_bonus: Small bonus [0.0, 0.05] for dual-source retrieval evidence.
        ranking_reasons: Machine-readable explanation tags describing score factors.
    """

    candidate: RetrievalCandidate
    final_score: float
    semantic_score: float
    metadata_score: float
    source_bonus: float
    ranking_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation of this ranked candidate."""
        return {
            "candidate": self.candidate.to_dict() if hasattr(self.candidate, "to_dict") else str(self.candidate),
            "final_score": self.final_score,
            "semantic_score": self.semantic_score,
            "metadata_score": self.metadata_score,
            "source_bonus": self.source_bonus,
            "ranking_reasons": list(self.ranking_reasons),
        }


# ---------------------------------------------------------------------------
# Private Normalization & Scoring Helpers
# ---------------------------------------------------------------------------


def _normalize_text(text: str | None) -> str:
    """Normalize text by stripping leading/trailing whitespace and lowercasing.

    Handles None safely by returning an empty string.
    """
    if text is None:
        return ""
    return text.strip().lower()


def _has_explicit_metadata_filters(query: ParsedQuery) -> bool:
    """Return True if ParsedQuery contains any explicit deterministic metadata constraints."""
    return any(
        [
            query.artist is not None,
            query.composer is not None,
            query.language is not None,
            query.genre is not None,
            query.era_decade is not None,
            query.release_year is not None,
            bool(query.moods),
            bool(query.actors_featured),
        ]
    )


def _calculate_metadata_score(
    candidate: RetrievalCandidate,
    parsed_query: ParsedQuery,
) -> tuple[float, list[str]]:
    """Calculate the explicit metadata relevance match score for a candidate.

    Returns:
        Tuple of (metadata_score [0.0, 1.0], matched_reason_tags).
    """
    track = candidate.track
    reasons: list[str] = []
    total_constraints = 0
    matched_constraints = 0

    # 1. Primary / Normalized Artist match
    if parsed_query.artist is not None:
        total_constraints += 1
        query_artist = _normalize_text(parsed_query.artist)
        from pipeline.enricher import split_artists
        track_artist_raw = getattr(track, "primary_artist", None) or getattr(track, "artist", None)
        normalized_names = [_normalize_text(a) for a in split_artists(track_artist_raw)] if track_artist_raw else []
        matched = any(query_artist == a or query_artist in a or a in query_artist for a in normalized_names if a)
        if not matched and track_artist_raw:
            raw_norm = _normalize_text(track_artist_raw)
            if query_artist and raw_norm and (query_artist in raw_norm or raw_norm in query_artist):
                matched = True
        if matched:
            matched_constraints += 1
            reasons.append("artist_match")


    # 2. Composer match
    if parsed_query.composer is not None:
        total_constraints += 1
        query_composer = _normalize_text(parsed_query.composer)
        track_composer = _normalize_text(getattr(track, "composer", None))
        if query_composer and track_composer and (
            query_composer == track_composer or query_composer in track_composer
        ):
            matched_constraints += 1
            reasons.append("composer_match")

    # 3. Language match
    if parsed_query.language is not None:
        total_constraints += 1
        query_lang = _normalize_text(parsed_query.language)
        track_lang = _normalize_text(getattr(track, "language", None))
        if query_lang and track_lang and query_lang == track_lang:
            matched_constraints += 1
            reasons.append("language_match")

    # 4. Genre & Weighted Tag Match (tag_weights dict + genre + sub_genres)
    if parsed_query.genre is not None:
        total_constraints += 1
        query_genre = _normalize_text(parsed_query.genre)
        track_genre = _normalize_text(getattr(track, "genre", None))
        track_sub_genres = [_normalize_text(sg) for sg in (getattr(track, "sub_genres", []) or [])]
        tag_weights = getattr(track, "tag_weights", {}) or {}

        # Direct primary genre match
        if query_genre and track_genre and query_genre == track_genre:
            matched_constraints += 1
            reasons.append("genre_match")
        # Sub-genre list match
        elif query_genre and any(query_genre in sg for sg in track_sub_genres):
            matched_constraints += 1
            reasons.append("sub_genre_match")
        # Weighted tag match (e.g. sufi: 1.0, dance: 0.65, soundtrack: 0.15)
        elif query_genre in tag_weights:
            weight = tag_weights[query_genre]
            matched_constraints += weight
            reasons.append(f"weighted_tag_match ({query_genre}: {weight})")


    # 5. Era / Decade match
    if parsed_query.era_decade is not None:
        total_constraints += 1
        query_era = _normalize_text(parsed_query.era_decade)
        track_era = _normalize_text(getattr(track, "era_decade", None))
        if query_era and track_era and query_era == track_era:
            matched_constraints += 1
            reasons.append("era_match")

    # 6. Release Year match (exact integer equality)
    if parsed_query.release_year is not None:
        total_constraints += 1
        track_year = getattr(track, "release_year", None)
        if track_year is not None and track_year == parsed_query.release_year:
            matched_constraints += 1
            reasons.append("release_year_match")

    # 7. Moods match (multi-value list)
    if parsed_query.moods:
        track_moods_norm = [
            _normalize_text(m) for m in (getattr(track, "moods", []) or []) if m
        ]
        mood_matched_any = False
        for req_mood in parsed_query.moods:
            total_constraints += 1
            norm_req = _normalize_text(req_mood)
            if norm_req and any(norm_req in tm for tm in track_moods_norm):
                matched_constraints += 1
                mood_matched_any = True
        if mood_matched_any:
            reasons.append("mood_match")

    # 8. Actors Featured match (multi-value list)
    if parsed_query.actors_featured:
        track_actors_norm = [
            _normalize_text(a) for a in (getattr(track, "actors_featured", []) or []) if a
        ]
        actor_matched_any = False
        for req_actor in parsed_query.actors_featured:
            total_constraints += 1
            norm_req = _normalize_text(req_actor)
            if norm_req and any(norm_req in ta for ta in track_actors_norm):
                matched_constraints += 1
                actor_matched_any = True
        if actor_matched_any:
            reasons.append("actor_match")

    if total_constraints == 0:
        return 0.0, reasons

    score = float(matched_constraints) / float(total_constraints)
    return max(0.0, min(1.0, score)), reasons


def _calculate_lexical_and_vibe_semantic_score(
    track: Track,
    parsed_query: ParsedQuery,
) -> tuple[float, list[str]]:
    """Compute lexical, mood, and acoustic energy semantic alignment score [0.0, 1.0]."""
    reasons: list[str] = []
    query_text = (parsed_query.original_query + " " + parsed_query.semantic_query).lower()

    # Stop words to exclude from keyword extraction
    stop_words = {
        "a", "an", "the", "and", "or", "for", "with", "in", "of", "to", "by", "from",
        "mix", "playlist", "songs", "tracks", "music", "vibe", "flow", "session", "my",
        "collection", "library", "best", "top", "curate", "featuring", "showcase", "give", "me"
    }
    raw_tokens = [w.strip(".,!?;:\"'()[]{}") for w in query_text.split()]
    meaningful_tokens = [w for w in raw_tokens if len(w) > 2 and w not in stop_words]

    # Target track searchable metadata text
    title_norm = _normalize_text(track.clean_title)
    artist_norm = _normalize_text(track.primary_artist)
    composer_norm = _normalize_text(track.composer)
    album_norm = _normalize_text(track.album)
    genre_norm = _normalize_text(track.genre)
    subgenres_norm = " ".join([_normalize_text(sg) for sg in (track.sub_genres or [])])
    moods_norm = " ".join([_normalize_text(m) for m in (track.moods or [])])
    actors_norm = " ".join([_normalize_text(a) for a in (track.actors_featured or [])])
    era_norm = _normalize_text(track.era_decade)

    track_corpus = f"{title_norm} {artist_norm} {composer_norm} {album_norm} {genre_norm} {subgenres_norm} {moods_norm} {actors_norm} {era_norm}"

    # 1. Lexical Token Overlap
    token_matches = 0
    for tok in meaningful_tokens:
        if tok in track_corpus:
            token_matches += 1

    lexical_score = 0.0
    if meaningful_tokens:
        lexical_ratio = min(1.0, token_matches / max(1, len(meaningful_tokens)))
        lexical_score = lexical_ratio * 0.45
        if token_matches > 0:
            reasons.append("lexical_match")

    # 2. Vibe, Mood & Energy Intent Matching
    from intelligence.ai_dj import calculate_track_energy
    energy = calculate_track_energy(track)
    bpm = track.bpm or 0

    vibe_bonus = 0.0

    # High Energy / Workout / Dance / Gym
    if any(k in query_text for k in ["workout", "party", "dance", "fast", "high energy", "energetic", "pumping", "gym", "adrenaline", "upbeat"]):
        if energy >= 70 or bpm >= 115 or any(m in moods_norm for m in ["energetic", "dance", "upbeat", "happy", "party", "motivational"]):
            vibe_bonus += 0.35
            reasons.append("high_energy_vibe_match")
        elif energy >= 55:
            vibe_bonus += 0.15

    # Chill / Acoustic / Soulful / Peaceful / Late Night
    if any(k in query_text for k in ["chill", "acoustic", "relaxing", "calm", "mellow", "peaceful", "unplugged", "late night", "soulful", "soft"]):
        if energy <= 55 or (bpm > 0 and bpm <= 105) or any(m in moods_norm for m in ["soothing", "romantic", "melancholic", "soulful", "acoustic", "chill"]):
            vibe_bonus += 0.35
            reasons.append("chill_acoustic_vibe_match")
        elif energy <= 65:
            vibe_bonus += 0.15

    # Nostalgia / Timeless / Classics / Retro / Eras
    if any(k in query_text for k in ["timeless", "classics", "nostalgic", "nostalgia", "retro", "90s", "80s", "70s", "oldies", "golden", "anthem"]):
        classic_artists = ["kishore", "lata", "rafi", "burman", "mukesh", "asha", "jagjit", "pancham", "anand bakshi"]
        if (track.era_decade and any(e in track.era_decade for e in ["1970", "1980", "1990", "2000"])) or (track.release_year and track.release_year <= 2005) or any(ca in artist_norm or ca in composer_norm for ca in classic_artists):
            vibe_bonus += 0.35
            reasons.append("nostalgia_classic_match")

    # Focus / Deep Work / Concentration
    if any(k in query_text for k in ["focus", "deep work", "concentration", "study", "instrumental"]):
        if 45 <= energy <= 75:
            vibe_bonus += 0.30
            reasons.append("focus_flow_match")

    # Baseline Discovery Floor: guarantees candidate is viable for ranking
    base_floor = 0.40
    combined = base_floor + lexical_score + vibe_bonus
    final_semantic = max(0.0, min(1.0, combined))

    return final_semantic, reasons


# ---------------------------------------------------------------------------
# Public Scoring & Ranking API
# ---------------------------------------------------------------------------


def score_candidate(
    candidate: RetrievalCandidate,
    parsed_query: ParsedQuery,
) -> RankedCandidate:
    """Calculate relevance scores and explanation tags for a single candidate.

    Args:
        candidate: RetrievalCandidate object containing Track and retrieval metadata.
        parsed_query: ParsedQuery object containing structured user intent.

    Returns:
        RankedCandidate object with computed component and final scores.

    Raises:
        ValueError: If candidate or parsed_query is invalid.
    """
    if not isinstance(candidate, RetrievalCandidate):
        raise ValueError(f"candidate must be a RetrievalCandidate instance, got {type(candidate).__name__}")
    if not isinstance(parsed_query, ParsedQuery):
        raise ValueError(f"parsed_query must be a ParsedQuery instance, got {type(parsed_query).__name__}")

    reasons: list[str] = []

    # 1. Semantic score from retrieval signal or robust fallback
    raw_sim = candidate.similarity_score
    lexical_vibe_score, vibe_reasons = _calculate_lexical_and_vibe_semantic_score(candidate.track, parsed_query)
    reasons.extend(vibe_reasons)

    if raw_sim is not None:
        semantic_score = max(float(raw_sim), lexical_vibe_score)
        if semantic_score > 0.0 and "semantic_match" not in reasons:
            reasons.append("semantic_match")
    else:
        semantic_score = lexical_vibe_score

    # 2. Metadata score from explicit query constraints
    metadata_score, metadata_reasons = _calculate_metadata_score(candidate, parsed_query)
    reasons.extend(metadata_reasons)

    # 3. Dual-source retrieval evidence bonus
    source_bonus = 0.0
    if candidate.from_metadata and candidate.from_vector:
        source_bonus = DUAL_SOURCE_BONUS
        reasons.append("matched_metadata_and_semantic")

    # 3b. Audio Signal Feature Alignment (BPM, Spectral Brightness, Camelot Key)
    audio_bonus = 0.0
    track = candidate.track
    if track.bpm is not None and track.bpm > 0:
        query_text = (parsed_query.original_query + " " + parsed_query.semantic_query).lower()
        fast_keywords = ["workout", "party", "dance", "fast", "high energy", "energetic", "pumping", "gym", "upbeat"]
        chill_keywords = ["chill", "lofi", "relaxing", "slow", "sleep", "study", "calm", "acoustic", "soft", "peaceful"]

        if any(k in query_text for k in fast_keywords) and track.bpm >= 115:
            audio_bonus += 0.05
            if "acoustic_high_tempo_match" not in reasons:
                reasons.append("acoustic_high_tempo_match")
        elif any(k in query_text for k in chill_keywords) and track.bpm <= 100:
            audio_bonus += 0.05
            if "acoustic_chill_tempo_match" not in reasons:
                reasons.append("acoustic_chill_tempo_match")

        if track.camelot_key:
            audio_bonus += 0.02
            if "harmonic_camelot_ready" not in reasons:
                reasons.append("harmonic_camelot_ready")

    # 4. Final score calculation
    has_metadata_filters = _has_explicit_metadata_filters(parsed_query)
    if has_metadata_filters:
        raw_final = (semantic_score * SEMANTIC_WEIGHT) + (metadata_score * METADATA_WEIGHT) + source_bonus + audio_bonus
    else:
        # If query has no explicit metadata filters, scale semantic weight so query is not penalized
        effective_semantic_weight = SEMANTIC_WEIGHT + METADATA_WEIGHT
        raw_final = (semantic_score * effective_semantic_weight) + source_bonus + audio_bonus

    final_score = max(0.0, min(1.0, float(raw_final)))

    return RankedCandidate(
        candidate=candidate,
        final_score=final_score,
        semantic_score=semantic_score,
        metadata_score=metadata_score,
        source_bonus=source_bonus,
        ranking_reasons=reasons,
    )


def rank_candidates(
    candidates: list[RetrievalCandidate],
    parsed_query: ParsedQuery,
    limit: int | None = None,
    min_score: float = 0.0,
) -> list[RankedCandidate]:
    """Score, rank, and sort candidate tracks deterministically against user intent.

    Args:
        candidates: List of RetrievalCandidate objects from retrieval.py.
        parsed_query: Validated ParsedQuery instance.
        limit: Optional maximum result count. If None, returns all matching candidates.
        min_score: Optional minimum final_score threshold for candidates.

    Returns:
        List of RankedCandidate objects sorted by final_score descending.

    Raises:
        ValueError: If input candidates, parsed_query, or limit are invalid.
    """
    if not isinstance(candidates, list):
        raise ValueError(f"candidates must be a list, got {type(candidates).__name__}")

    for idx, candidate in enumerate(candidates):
        if not isinstance(candidate, RetrievalCandidate):
            raise ValueError(
                f"Element at index {idx} in candidates is not a RetrievalCandidate, got {type(candidate).__name__}"
            )

    if not isinstance(parsed_query, ParsedQuery):
        raise ValueError(f"parsed_query must be a ParsedQuery instance, got {type(parsed_query).__name__}")

    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError(f"limit must be None or a positive integer, got {limit!r}")

    if not candidates:
        logger.info("Candidate ranking requested for 0 candidates. Returning empty list.")
        return []

    logger.info(
        "Candidate ranking started for %d candidate(s) (query=%r, limit=%s, min_score=%.2f).",
        len(candidates),
        parsed_query.original_query,
        str(limit) if limit is not None else "No Limit",
        min_score,
    )

    # 1. Score each candidate independently
    ranked_candidates: list[RankedCandidate] = [
        score_candidate(candidate, parsed_query) for candidate in candidates
    ]

    # Filter by min_score threshold if specified
    if min_score > 0.0:
        ranked_candidates = [c for c in ranked_candidates if c.final_score >= min_score]

    # 2. Stable, deterministic sort:
    #    1. final_score descending
    #    2. semantic_score descending
    #    3. metadata_score descending
    #    4. track.track_id ascending
    def _ranking_sort_key(rc: RankedCandidate) -> tuple[float, float, float, int]:
        track_id = (
            rc.candidate.track.track_id
            if rc.candidate.track and rc.candidate.track.track_id is not None
            else 0
        )
        return (-rc.final_score, -rc.semantic_score, -rc.metadata_score, track_id)

    ranked_candidates.sort(key=_ranking_sort_key)

    if limit is not None and limit > 0:
        result = ranked_candidates[:limit]
    else:
        result = ranked_candidates

    top_score = result[0].final_score if result else 0.0
    logger.info(
        "Candidate ranking completed: %d input candidate(s) -> %d ranked candidate(s) (top_score=%.4f).",
        len(candidates),
        len(result),
        top_score,
    )

    return result
