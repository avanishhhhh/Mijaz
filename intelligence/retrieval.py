"""
intelligence/retrieval.py

Retrieval execution layer for the Personal Music Intelligence System (PMIS).

This module takes a `ParsedQuery` (from `intelligence.query_parser`) and executes
candidate retrieval using PMIS's two retrieval mechanisms:
    1. SQLite deterministic metadata retrieval (via `database.repositories`)
    2. ChromaDB semantic vector retrieval (via `integrations.openai_client` embeddings)

Flow:
    User Query (str)
        ↓
    intelligence/query_parser.py (ParsedQuery)
        ↓
    intelligence/retrieval.py (this module)
        ├── SQLite metadata filtering
        └── ChromaDB semantic search
        ↓
    Candidate Results (list[RetrievalCandidate])
        ↓
    ranking.py (scoring & fusion)
        ↓
    recommender.py

This module performs RETRIEVAL only. It does NOT:
    - Rank final recommendations or calculate recommendation weights
    - Recommend tracks or build playlists/queues
    - Call YouTube APIs or yt-dlp
    - Call OpenAI directly (uses `integrations.openai_client.create_embedding`)
    - Perform LLM query parsing
    - Modify the SQLite database or ChromaDB index
    - Render UI components or perform analytics
    - Implement forgotten-music / rediscovery logic
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import chromadb

import config
import database.repositories as repositories
from database.models import Track
from integrations.openai_client import create_embedding
from intelligence.query_parser import ParsedQuery, parse_query
from logger import get_logger

logger = get_logger(__name__)

# Default collection name for ChromaDB vector storage
DEFAULT_CHROMA_COLLECTION_NAME: Final[str] = "pmis_tracks"


@dataclass(frozen=True)
class RetrievalCandidate:
    """Immutable representation of a track candidate retrieved during search execution.

    Attributes:
        track: Authoritative Track entity from SQLite database.
        from_metadata: True if candidate was retrieved via SQLite metadata filtering.
        from_vector: True if candidate was retrieved via ChromaDB semantic retrieval.
        vector_distance: Raw distance value returned by ChromaDB vector search (if available).
        similarity_score: Cosine similarity score [0.0, 1.0] derived from vector distance (if available).
    """

    track: Track
    from_metadata: bool = False
    from_vector: bool = False
    vector_distance: float | None = None
    similarity_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation of this retrieval candidate."""
        return {
            "track": self.track.to_dict() if hasattr(self.track, "to_dict") else str(self.track),
            "from_metadata": self.from_metadata,
            "from_vector": self.from_vector,
            "vector_distance": self.vector_distance,
            "similarity_score": self.similarity_score,
        }


def _has_metadata_filters(query: ParsedQuery) -> bool:
    """Return True if ParsedQuery contains any deterministic metadata filter constraints."""
    return any(
        [
            query.artist is not None,
            query.composer is not None,
            query.language is not None,
            query.genre is not None,
            query.era_decade is not None,
            query.release_year is not None,
            bool(query.actors_featured),
        ]
    )


def _matches_filters(track: Track, query: ParsedQuery) -> bool:
    """Check if a Track entity satisfies all active deterministic metadata filters in ParsedQuery.

    Enforces strict AND semantics across all specified filters.
    """
    if query.artist is not None:
        q_art = query.artist.lower().strip()
        from pipeline.enricher import split_artists
        track_artist_raw = getattr(track, "primary_artist", None) or getattr(track, "artist", None)
        normalized_names = [a.lower() for a in split_artists(track_artist_raw)] if track_artist_raw else []
        matched = any(q_art == a or q_art in a or a in q_art for a in normalized_names)
        if not matched and track_artist_raw:
            matched = q_art in track_artist_raw.lower()
        if not matched:
            return False

    if query.composer is not None:
        track_composer = getattr(track, "composer", None)
        if not track_composer or query.composer.lower() not in track_composer.lower():
            return False

    if query.language is not None:
        track_language = getattr(track, "language", None)
        if not track_language or query.language.lower() != track_language.lower():
            return False

    if query.genre is not None:
        track_genre = getattr(track, "genre", None)
        if not track_genre or (query.genre.lower() not in track_genre.lower() and track_genre.lower() not in query.genre.lower()):
            return False

    if query.era_decade is not None:
        track_era = getattr(track, "era_decade", None)
        if not track_era or query.era_decade.lower() != track_era.lower():
            return False

    if query.release_year is not None:
        track_year = getattr(track, "release_year", None)
        if track_year != query.release_year:
            return False

    if query.actors_featured:
        track_actors = [a.lower() for a in (getattr(track, "actors_featured", []) or [])]
        for req_actor in query.actors_featured:
            if not any(req_actor.lower() in a for a in track_actors):
                return False

    return True


def _retrieve_sqlite_candidates(query: ParsedQuery) -> list[Track]:
    """Retrieve candidate tracks from SQLite using repository layer matching ParsedQuery filters.

    Uses single-column repository endpoints where available, enforcing combined AND semantics
    in Python. Limit is controlled by config.RETRIEVAL_SQL_CANDIDATE_LIMIT.
    """
    sql_limit = max(500, config.RETRIEVAL_SQL_CANDIDATE_LIMIT)
    initial_tracks: list[Track] = []

    if not _has_metadata_filters(query):
        logger.debug("No hard metadata filters present in ParsedQuery. Fetching full candidate pool for ranking.")
        return repositories.list_tracks(limit=sql_limit)

    # Use available repository helpers for initial query selection
    if query.artist is not None:
        initial_tracks = repositories.get_tracks_by_artist(query.artist, limit=sql_limit)
    elif query.composer is not None:
        initial_tracks = repositories.get_tracks_by_composer(query.composer, limit=sql_limit)
    elif query.language is not None:
        initial_tracks = repositories.get_tracks_by_language(query.language, limit=sql_limit)
    elif query.genre is not None:
        initial_tracks = repositories.get_tracks_by_genre(query.genre, limit=sql_limit)
    elif query.era_decade is not None:
        initial_tracks = repositories.get_tracks_by_era(query.era_decade, limit=sql_limit)
    else:
        # Fall back to list_tracks when only unindexed/multi-valued scalar filters are present
        initial_tracks = repositories.list_tracks(limit=sql_limit)

    # Apply strict combined AND filtering in Python
    filtered_tracks = [track for track in initial_tracks if _matches_filters(track, query)]

    logger.info(
        "SQLite metadata retrieval fetched %d initial track(s), %d matched all filters.",
        len(initial_tracks),
        len(filtered_tracks),
    )

    return filtered_tracks[:sql_limit]


def _retrieve_vector_candidates(query: ParsedQuery) -> list[tuple[Track, float | None, float | None]]:
    """Retrieve candidate tracks from ChromaDB using semantic vector retrieval.

    Returns:
        List of tuples: (Track, vector_distance, similarity_score).
    """
    semantic_text = query.semantic_query.strip()
    if not semantic_text:
        return []

    # 1. Generate vector embedding using centralized OpenAI client integration
    try:
        query_embedding = create_embedding(semantic_text)
    except Exception as err:
        logger.warning("Vector embedding generation failed for query %r: %s; falling back to metadata search.", semantic_text, err)
        return []

    # 2. Access ChromaDB persistent collection via centralized client
    try:
        from integrations.chroma_client import get_or_create_collection
        collection = get_or_create_collection(
            collection_name=DEFAULT_CHROMA_COLLECTION_NAME,
            path=config.CHROMA_DB_DIR,
            metadata={"hnsw:space": config.RETRIEVAL_SIMILARITY_METRIC},
        )
        collection_count = collection.count()
        if collection_count == 0:
            logger.info("ChromaDB vector collection '%s' is empty. Returning 0 vector candidates.", DEFAULT_CHROMA_COLLECTION_NAME)
            return []

        candidate_limit = min(config.RETRIEVAL_VECTOR_CANDIDATE_LIMIT, collection_count)

        # 3. Query ChromaDB collection
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=candidate_limit,
            include=["metadatas", "documents", "distances"],
        )
    except Exception as exc:
        logger.warning("ChromaDB vector query/connection failed: %s; falling back to metadata search.", exc)
        return []

    raw_ids = results.get("ids", [[]])[0] if results and "ids" in results else []
    raw_distances = results.get("distances", [[]])[0] if results and "distances" in results else []
    raw_metadatas = results.get("metadatas", [[]])[0] if results and "metadatas" in results else []

    vector_candidates: list[tuple[Track, float | None, float | None]] = []

    # 4. Map vector hits back to authoritative SQLite Track entities
    for idx, doc_id in enumerate(raw_ids):
        distance = raw_distances[idx] if idx < len(raw_distances) else None
        meta = raw_metadatas[idx] if idx < len(raw_metadatas) and isinstance(raw_metadatas[idx], dict) else {}

        track_id_val = meta.get("track_id")
        video_id_val = meta.get("youtube_video_id") or doc_id

        track: Track | None = None
        if track_id_val is not None:
            try:
                track = repositories.get_track_by_id(int(track_id_val))
            except Exception:
                track = None

        if track is None and video_id_val:
            track = repositories.get_track_by_youtube_video_id(str(video_id_val))

        if track is None:
            logger.warning(
                "ChromaDB vector hit doc_id=%s (video_id=%s) not found in SQLite repository.",
                doc_id,
                video_id_val,
            )
            continue

        # Convert cosine distance to cosine similarity score [0.0, 1.0]
        similarity_score: float | None = None
        if distance is not None:
            if config.RETRIEVAL_SIMILARITY_METRIC == "cosine":
                similarity_score = 1.0 - float(distance)
            else:
                similarity_score = 1.0 / (1.0 + float(distance))

        vector_candidates.append((track, distance, similarity_score))

    logger.info(
        "ChromaDB vector retrieval returned %d hit(s), %d mapped to SQLite tracks.",
        len(raw_ids),
        len(vector_candidates),
    )

    return vector_candidates


def _merge_candidates(
    sqlite_tracks: list[Track],
    vector_hits: list[tuple[Track, float | None, float | None]],
    limit: int | None = None,
) -> list[RetrievalCandidate]:
    """Merge and deduplicate metadata candidates and vector candidates deterministically.

    Preserves source metadata (from_metadata, from_vector, vector_distance, similarity_score).
    """
    candidates_by_video_id: dict[str, RetrievalCandidate] = {}

    # 1. Add SQLite metadata candidates
    for track in sqlite_tracks:
        vid = track.youtube_video_id
        candidates_by_video_id[vid] = RetrievalCandidate(
            track=track,
            from_metadata=True,
            from_vector=False,
            vector_distance=None,
            similarity_score=None,
        )

    # 2. Add/Merge ChromaDB vector candidates
    for track, dist, sim in vector_hits:
        vid = track.youtube_video_id
        if vid in candidates_by_video_id:
            existing = candidates_by_video_id[vid]
            candidates_by_video_id[vid] = RetrievalCandidate(
                track=existing.track,
                from_metadata=True,
                from_vector=True,
                vector_distance=dist,
                similarity_score=sim,
            )
        else:
            candidates_by_video_id[vid] = RetrievalCandidate(
                track=track,
                from_metadata=False,
                from_vector=True,
                vector_distance=dist,
                similarity_score=sim,
            )

    merged_candidates = list(candidates_by_video_id.values())

    # 3. Stable, deterministic ordering:
    #    Vector candidates with similarity score (highest first),
    #    followed by pure metadata candidates (sorted by track_id).
    def _candidate_sort_key(c: RetrievalCandidate) -> tuple[int, float, int]:
        has_vector = 0 if c.from_vector else 1
        sim_val = -(c.similarity_score) if (c.from_vector and c.similarity_score is not None) else 0.0
        tid = c.track.track_id if c.track.track_id is not None else 0
        return (has_vector, sim_val, tid)

    merged_candidates.sort(key=_candidate_sort_key)

    if limit is not None and limit > 0:
        return merged_candidates[:limit]
    return merged_candidates


def retrieve(
    parsed_query: ParsedQuery,
    limit: int | None = None,
) -> list[RetrievalCandidate]:
    """Retrieve candidate tracks matching a ParsedQuery using constraint-aware hybrid search."""
    if parsed_query is None or not isinstance(parsed_query, ParsedQuery):
        raise ValueError("parsed_query must be a valid ParsedQuery instance.")

    if not parsed_query.semantic_query or not parsed_query.semantic_query.strip():
        raise ValueError("parsed_query.semantic_query must not be empty or whitespace-only.")

    final_limit = limit if (limit is not None and limit > 0) else None

    has_hard = _has_metadata_filters(parsed_query)

    logger.info(
        "Retrieval execution started for ParsedQuery (semantic_query=%r, artist=%s, era=%s, lang=%s, genre=%s, limit=%s, has_hard=%s)",
        parsed_query.semantic_query,
        parsed_query.artist,
        parsed_query.era_decade,
        parsed_query.language,
        parsed_query.genre,
        str(final_limit) if final_limit is not None else "No Limit",
        has_hard,
    )

    if has_hard:
        # 1. Apply hard metadata filters to constrain candidate pool first
        sqlite_tracks = _retrieve_sqlite_candidates(parsed_query)

        if sqlite_tracks:
            # Candidate pool is non-empty: vector search operates ONLY on candidate pool
            allowed_vids = {t.youtube_video_id for t in sqlite_tracks}
            all_vector_hits = _retrieve_vector_candidates(parsed_query)
            filtered_vector_hits = [hit for hit in all_vector_hits if hit[0].youtube_video_id in allowed_vids]

            candidates = _merge_candidates(sqlite_tracks, filtered_vector_hits, limit=final_limit)
            logger.info(
                "Hard constraint retrieval: %d hard-filtered candidate tracks, %d semantic hits within candidate pool.",
                len(sqlite_tracks),
                len(filtered_vector_hits),
            )
            return candidates
        else:
            # ZERO-RESULT FALLBACK: hard filter produced zero candidates
            logger.warning(
                "Hard metadata constraint produced ZERO candidates for query %r. Relaxing constraint to semantic fallback.",
                parsed_query.original_query,
            )
            all_vector_hits = _retrieve_vector_candidates(parsed_query)
            fallback_candidates = _merge_candidates([], all_vector_hits, limit=final_limit)
            if not fallback_candidates:
                fallback_limit = (final_limit * 5) if final_limit else 200
                fallback_sqlite = repositories.list_tracks(limit=fallback_limit)
                fallback_candidates = _merge_candidates(fallback_sqlite, [], limit=final_limit)

            result_candidates: list[RetrievalCandidate] = []
            for c in fallback_candidates:
                result_candidates.append(
                    RetrievalCandidate(
                        track=c.track,
                        from_metadata=c.from_metadata,
                        from_vector=c.from_vector,
                        vector_distance=c.vector_distance,
                        similarity_score=c.similarity_score,
                    )
                )
            return result_candidates
    else:
        # No hard metadata constraints: standard hybrid retrieval
        sqlite_tracks = _retrieve_sqlite_candidates(parsed_query)
        vector_hits = _retrieve_vector_candidates(parsed_query)
        candidates = _merge_candidates(sqlite_tracks, vector_hits, limit=final_limit)

        logger.info(
            "Standard hybrid retrieval completed: %d metadata track(s), %d vector track(s) -> %d final candidate(s).",
            len(sqlite_tracks),
            len(vector_hits),
            len(candidates),
        )
        return candidates



def retrieve_by_query(query: str, limit: int | None = None) -> list[RetrievalCandidate]:
    """Convenience function to parse a raw query string and retrieve candidates."""
    parsed_query = parse_query(query)
    return retrieve(parsed_query, limit=limit)


def retrieve_sound_alike_candidates(reference_track_id: int, limit: int = 10) -> list[RetrievalCandidate]:
    """Retrieve catalog candidates with closest Audio Sound Texture embedding to a reference track ID."""
    if not reference_track_id or reference_track_id <= 0:
        return []

    try:
        from integrations.chroma_client import get_or_create_collection
        collection = get_or_create_collection(
            collection_name=config.CHROMA_AUDIO_COLLECTION_NAME,
            path=config.CHROMA_DB_DIR,
        )

        ref_item = collection.get(ids=[str(reference_track_id)], include=["embeddings"])
        embs = ref_item.get("embeddings") if ref_item else None
        if embs is None or len(embs) == 0:
            logger.warning("No audio texture embedding found in ChromaDB for reference_track_id=%d", reference_track_id)
            return []


        ref_emb = ref_item["embeddings"][0]
        results = collection.query(query_embeddings=[ref_emb], n_results=limit + 1)

        hit_ids = results.get("ids", [[]])[0]
        distances = results.get("distances", [[]])[0]

        candidates: list[RetrievalCandidate] = []
        for str_id, dist in zip(hit_ids, distances):
            tid = int(str_id)
            if tid == reference_track_id:
                continue

            track = repositories.get_track_by_id(tid)
            if track:
                sim_score = max(0.0, min(1.0, 1.0 - (float(dist) / 2.0)))
                candidates.append(
                    RetrievalCandidate(
                        track=track,
                        from_metadata=False,
                        from_vector=True,
                        vector_distance=float(dist),
                        similarity_score=sim_score,
                    )
                )

        return candidates[:limit]

    except Exception as exc:
        logger.error("Failed to retrieve sound-alike candidates for reference_track_id=%d: %s", reference_track_id, exc)
        return []

