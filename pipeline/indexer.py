"""
pipeline/indexer.py

Persistence and indexing layer for the Personal Music Intelligence System (PMIS).

This module is responsible for persisting the results of the ingestion and
enrichment pipeline (RawPlaylist, RawTrack, EnrichedTrack) into the
authoritative SQLite database using the database repository abstractions
(database.repositories).

Flow:
    YouTube
       ↓
    pipeline/fetcher.py (RawPlaylist / RawTrack)
       ↓
    pipeline/enricher.py (EnrichedTrack)
       ↓
    pipeline/indexer.py (this module)
       ↓
    SQLite metadata storage (playlists, tracks, playlist_tracks, track_sources)

This module MUST NOT:
    - Call YouTube APIs or yt-dlp
    - Call OpenAI or perform LLM enrichment
    - Generate vector embeddings or access ChromaDB
    - Perform search, ranking, recommendation, or analytics
    - Issue raw SQL statements or manage SQLite connections directly
    - Render UI components or contain Streamlit code
"""

from __future__ import annotations

import json
from typing import Any, Callable
from datetime import datetime, timezone

import config
from database.database import initialize_database
from database.models import Playlist, PlaylistTrack, Track, TrackSource
from database.repositories import (
    add_to_review_queue,
    set_track_artists,
    upsert_field_provenance,
    upsert_playlist,
    upsert_playlist_track,
    upsert_track,
    upsert_track_source,
)
from logger import get_logger
from pipeline.enricher import EnrichedTrack, split_artists
from pipeline.fetcher import RawPlaylist, RawTrack

logger = get_logger(__name__)


def _validate_inputs(
    raw_playlist: RawPlaylist,
    enriched_tracks: list[EnrichedTrack],
) -> tuple[dict[str, RawTrack], dict[str, EnrichedTrack]]:
    """Validate input objects and contract consistency between pipeline stages.

    Args:
        raw_playlist: RawPlaylist instance from YouTube ingestion stage.
        enriched_tracks: List of EnrichedTrack instances from enrichment stage.

    Returns:
        Tuple of (raw_tracks_by_video_id, enriched_tracks_by_video_id) mappings.

    Raises:
        ValueError: If input objects are invalid, empty, or fail 1-to-1 matching.
    """
    if raw_playlist is None or not isinstance(raw_playlist, RawPlaylist):
        raise ValueError("raw_playlist must be a valid RawPlaylist instance.")

    if not raw_playlist.youtube_playlist_id or not raw_playlist.youtube_playlist_id.strip():
        raise ValueError("raw_playlist.youtube_playlist_id must not be empty.")

    if not raw_playlist.playlist_name or not raw_playlist.playlist_name.strip():
        raise ValueError("raw_playlist.playlist_name must not be empty.")

    if enriched_tracks is None or not isinstance(enriched_tracks, list):
        raise ValueError("enriched_tracks must be a list of EnrichedTrack instances.")

    if raw_playlist.tracks is None or not isinstance(raw_playlist.tracks, list):
        raise ValueError("raw_playlist.tracks must be a list of RawTrack instances.")

    for idx, track in enumerate(raw_playlist.tracks):
        if not isinstance(track, RawTrack):
            raise ValueError(
                f"raw_playlist.tracks[{idx}] must be a RawTrack instance, got {type(track).__name__}."
            )
        if not track.youtube_video_id or not track.youtube_video_id.strip():
            raise ValueError(f"raw_playlist.tracks[{idx}].youtube_video_id must not be empty.")

    for idx, track in enumerate(enriched_tracks):
        if not isinstance(track, EnrichedTrack):
            raise ValueError(
                f"enriched_tracks[{idx}] must be an EnrichedTrack instance, got {type(track).__name__}."
            )
        if not track.youtube_video_id or not track.youtube_video_id.strip():
            raise ValueError(f"enriched_tracks[{idx}].youtube_video_id must not be empty.")
        if not track.clean_title or not track.clean_title.strip():
            raise ValueError(f"enriched_tracks[{idx}].clean_title must not be empty.")
        if not track.youtube_url or not track.youtube_url.strip():
            raise ValueError(f"enriched_tracks[{idx}].youtube_url must not be empty.")

    raw_count = len(raw_playlist.tracks)
    enriched_count = len(enriched_tracks)

    if raw_count != enriched_count:
        raise ValueError(
            f"Pipeline contract mismatch: raw_playlist contains {raw_count} track(s), "
            f"but enriched_tracks contains {enriched_count} track(s)."
        )

    # Check duplicate video IDs within raw_playlist.tracks
    raw_tracks_by_id: dict[str, RawTrack] = {}
    for track in raw_playlist.tracks:
        vid = track.youtube_video_id.strip()
        if vid in raw_tracks_by_id:
            raise ValueError(f"Duplicate youtube_video_id '{vid}' found in raw_playlist.tracks.")
        raw_tracks_by_id[vid] = track

    # Check duplicate video IDs within enriched_tracks
    enriched_tracks_by_id: dict[str, EnrichedTrack] = {}
    for track in enriched_tracks:
        vid = track.youtube_video_id.strip()
        if vid in enriched_tracks_by_id:
            raise ValueError(f"Duplicate youtube_video_id '{vid}' found in enriched_tracks.")
        enriched_tracks_by_id[vid] = track

    # Verify exact 1-to-1 key alignment by canonical YouTube video ID
    if set(raw_tracks_by_id.keys()) != set(enriched_tracks_by_id.keys()):
        missing_in_enriched = set(raw_tracks_by_id.keys()) - set(enriched_tracks_by_id.keys())
        missing_in_raw = set(enriched_tracks_by_id.keys()) - set(raw_tracks_by_id.keys())
        details = []
        if missing_in_enriched:
            details.append(f"video IDs in raw but missing in enriched: {sorted(missing_in_enriched)}")
        if missing_in_raw:
            details.append(f"video IDs in enriched but missing in raw: {sorted(missing_in_raw)}")
        raise ValueError(f"Raw and enriched track collections do not match. Details: {'; '.join(details)}")

    return raw_tracks_by_id, enriched_tracks_by_id


def _build_playlist_model(raw_playlist: RawPlaylist, now: datetime) -> Playlist:
    """Construct a Playlist model entity from raw playlist ingestion metadata.

    Args:
        raw_playlist: RawPlaylist ingestion object.
        now: Timestamp to assign for imported_at and updated_at.

    Returns:
        A database.models.Playlist dataclass instance.
    """
    return Playlist(
        playlist_id=0,
        youtube_playlist_id=raw_playlist.youtube_playlist_id.strip(),
        playlist_name=raw_playlist.playlist_name.strip(),
        imported_at=now,
        updated_at=now,
        description=raw_playlist.description.strip() if raw_playlist.description else None,
    )


def _build_track_model(enriched_track: EnrichedTrack, now: datetime) -> Track:
    """Construct a Track model entity from enriched track metadata.

    Args:
        enriched_track: EnrichedTrack instance.
        now: Timestamp to assign for created_at and updated_at.

    Returns:
        A database.models.Track dataclass instance.
    """
    return Track(
        track_id=0,
        youtube_video_id=enriched_track.youtube_video_id.strip(),
        clean_title=enriched_track.clean_title.strip(),
        youtube_url=enriched_track.youtube_url.strip(),
        created_at=now,
        updated_at=now,
        primary_artist=enriched_track.primary_artist,
        composer=enriched_track.composer,
        release_year=enriched_track.release_year,
        era_decade=enriched_track.era_decade,
        language=enriched_track.language,
        genre=enriched_track.genre,
        moods=list(enriched_track.moods) if enriched_track.moods else [],
        actors_featured=list(enriched_track.actors_featured) if enriched_track.actors_featured else [],
        duration_seconds=enriched_track.duration_seconds,
    )


def _build_track_source_model(
    raw_track: RawTrack,
    track_id: int,
    now: datetime,
) -> TrackSource:
    """Construct a TrackSource model entity from raw YouTube track metadata.

    Args:
        raw_track: RawTrack ingestion object.
        track_id: Internal SQLite track ID of the persisted track.
        now: Timestamp to assign for fetched_at.

    Returns:
        A database.models.TrackSource dataclass instance.
    """
    return TrackSource(
        track_id=track_id,
        youtube_video_id=raw_track.youtube_video_id.strip(),
        raw_title=raw_track.raw_title.strip(),
        source_url=raw_track.source_url.strip(),
        fetched_at=now,
        raw_description=raw_track.raw_description,
        raw_channel=raw_track.raw_channel,
        raw_duration=raw_track.raw_duration,
    )


def _build_playlist_track_model(
    playlist_id: int,
    track_id: int,
    position: int,
    now: datetime,
) -> PlaylistTrack:
    """Construct a PlaylistTrack membership entity.

    Args:
        playlist_id: Internal SQLite playlist ID.
        track_id: Internal SQLite track ID.
        position: Original position of track within the playlist.
        now: Timestamp to assign for added_at.

    Returns:
        A database.models.PlaylistTrack dataclass instance.
    """
    return PlaylistTrack(
        playlist_id=playlist_id,
        track_id=track_id,
        position=position,
        added_at=now,
    )


def index_playlist(
    raw_playlist: RawPlaylist,
    enriched_tracks: list[EnrichedTrack],
    on_track_indexed: Callable[[int, int, Track], None] | None = None,
) -> Playlist:
    """Persist ingestion and enrichment pipeline results into the SQLite database.

    Executes input validation, ensures database schema initialization, upserts
    playlist metadata, upserts each track entity in original playlist order,
    persists raw track source metadata, and records playlist membership.

    Operations are executed in deterministic sequence using repository functions:
        1. initialize_database()
        2. upsert_playlist()
        3. For each track in raw position order:
           a. upsert_track()
           b. upsert_track_source()
           c. upsert_playlist_track()

    Args:
        raw_playlist: RawPlaylist object containing playlist details and RawTracks.
        enriched_tracks: List of EnrichedTrack objects corresponding 1-to-1 with RawTracks.
        on_track_indexed: Optional callback(current_index, total, persisted_track)
            called after each track is persisted in SQLite.

    Returns:
        The persisted database.models.Playlist entity.

    Raises:
        ValueError: If input validation or contract matching fails.
        Exception: Re-raises any underlying database or repository exception.
    """
    playlist_id_str = raw_playlist.youtube_playlist_id if raw_playlist else "UNKNOWN"
    playlist_name_str = raw_playlist.playlist_name if raw_playlist else "UNKNOWN"

    logger.info(
        "Starting playlist indexing for YouTube playlist ID: %s (name=%r)",
        playlist_id_str,
        playlist_name_str,
    )

    try:
        raw_tracks_by_id, enriched_tracks_by_id = _validate_inputs(raw_playlist, enriched_tracks)
    except ValueError as exc:
        logger.error(
            "Input validation failed for playlist ID %s: %s",
            playlist_id_str,
            exc,
        )
        raise

    total_tracks = len(raw_playlist.tracks)
    logger.info(
        "Validation passed for playlist %s (%r): %d track(s) ready to index.",
        playlist_id_str,
        playlist_name_str,
        total_tracks,
    )

    try:
        # Step 1: Verify / initialize database schema
        initialize_database()

        now = datetime.now(timezone.utc)

        # Step 2: Upsert playlist entity
        playlist_model = _build_playlist_model(raw_playlist, now)
        persisted_playlist = upsert_playlist(playlist_model)

        # Retrieve internal playlist_id from persisted entity if available
        playlist_id = getattr(persisted_playlist, "playlist_id", 0)

        logger.info(
            "Playlist upserted successfully: internal playlist_id=%d, youtube_playlist_id=%s",
            playlist_id,
            raw_playlist.youtube_playlist_id,
        )

        if total_tracks == 0:
            logger.info("Playlist %s is empty. Indexing completed.", playlist_id_str)
            return persisted_playlist

        # Step 3: Process and persist each track in raw playlist position order
        persisted_tracks: list[Track] = []
        for track_index, raw_track in enumerate(raw_playlist.tracks, start=1):
            vid = raw_track.youtube_video_id.strip()
            enriched_track = enriched_tracks_by_id[vid]

            # 3a. Upsert canonical Track entity
            track_model = _build_track_model(enriched_track, now)
            persisted_track = upsert_track(track_model)
            persisted_tracks.append(persisted_track)
            track_id = getattr(persisted_track, "track_id", 0)

            # Persist normalized artists & provenances
            if track_id > 0:
                if persisted_track.primary_artist:
                    artist_names = split_artists(persisted_track.primary_artist)
                    set_track_artists(track_id, artist_names)

                if hasattr(enriched_track, "field_provenance") and enriched_track.field_provenance:
                    for f_name, f_prov in enriched_track.field_provenance.items():
                        val = f_prov.get("value")
                        src = f_prov.get("source", "enricher")
                        conf = f_prov.get("confidence", 0.60)
                        if val is not None and val != [] and val != "":
                            str_val = json.dumps(val) if isinstance(val, (list, dict)) else str(val)
                            upsert_field_provenance(track_id, f_name, str_val, src, conf)
                    if persisted_track.primary_artist:
                        upsert_field_provenance(track_id, "primary_artist", persisted_track.primary_artist, "youtube", 0.60)
                    if persisted_track.genre:
                        upsert_field_provenance(track_id, "genre", persisted_track.genre, "youtube", 0.60)
                    if persisted_track.release_year:
                        upsert_field_provenance(track_id, "release_year", str(persisted_track.release_year), "youtube", 0.60)
                    if persisted_track.language:
                        upsert_field_provenance(track_id, "language", persisted_track.language, "youtube", 0.60)

                if hasattr(enriched_track, "review_queue_items") and enriched_track.review_queue_items:
                    for rq in enriched_track.review_queue_items:
                        add_to_review_queue(
                            track_id=track_id,
                            field_name=rq["field_name"],
                            existing_value=rq["existing_value"],
                            candidate_value=rq["candidate_value"],
                            existing_source=rq["existing_source"],
                            candidate_source=rq["candidate_source"],
                            existing_confidence=rq["existing_confidence"],
                            candidate_confidence=rq["candidate_confidence"],
                        )

            # 3b. Upsert raw TrackSource entity
            source_model = _build_track_source_model(raw_track, track_id, now)
            upsert_track_source(source_model)

            # 3c. Upsert PlaylistTrack membership entity
            membership_model = _build_playlist_track_model(
                playlist_id=playlist_id,
                track_id=track_id,
                position=raw_track.position,
                now=now,
            )
            upsert_playlist_track(membership_model)

            if on_track_indexed:
                try:
                    on_track_indexed(track_index, total_tracks, persisted_track)
                except Exception as cb_err:
                    logger.warning("on_track_indexed callback failed for track %s: %s", vid, cb_err)

            logger.debug(
                "Indexed track %d/%d: video_id=%s, internal track_id=%d, position=%d",
                track_index,
                total_tracks,
                vid,
                track_id,
                raw_track.position,
            )

        # Step 4: Vector Indexing (Derived Index)
        _index_track_vectors(persisted_tracks)

        logger.info(
            "Successfully completed indexing for playlist %s (%r): %d track(s) indexed.",
            playlist_id_str,
            playlist_name_str,
            total_tracks,
        )

        return persisted_playlist

    except Exception as exc:
        logger.exception(
            "Failed during indexing of playlist %s (%r): %s",
            playlist_id_str,
            playlist_name_str,
            exc,
        )
        raise


def _index_track_vectors(persisted_tracks: list[Track]) -> None:
    """Index persisted tracks into ChromaDB vector storage.

    Generates text embeddings using integrations.openai_client.create_embeddings
    in batch and upserts documents and metadata into the ChromaDB collection.

    Failure to vector-index logs an error without corrupting or rolling back
    authoritative SQLite persistence.
    """
    if not persisted_tracks:
        return

    try:
        import chromadb

        from integrations.chroma_client import get_or_create_collection
        from integrations.openai_client import create_embeddings

        collection = get_or_create_collection(collection_name=config.CHROMA_COLLECTION_NAME)

        ids: list[str] = []
        metadatas: list[dict[str, Any]] = []
        documents: list[str] = []
        valid_tracks: list[Track] = []

        for track in persisted_tracks:
            doc_parts = [
                f"Title: {track.clean_title}",
                f"Artist: {track.primary_artist or 'Unknown'}",
                f"Composer: {track.composer or 'Unknown'}",
                f"Genre: {track.genre or 'Unknown'}",
                f"Language: {track.language or 'Unknown'}",
                f"Era: {track.era_decade or 'Unknown'}",
            ]
            if track.moods:
                doc_parts.append(f"Moods: {', '.join(track.moods)}")
            if track.actors_featured:
                doc_parts.append(f"Actors: {', '.join(track.actors_featured)}")

            doc_text = " | ".join(doc_parts)

            metadata = {
                "track_id": track.track_id,
                "youtube_video_id": track.youtube_video_id,
                "clean_title": track.clean_title,
                "primary_artist": track.primary_artist or "",
                "genre": track.genre or "",
                "language": track.language or "",
                "era_decade": track.era_decade or "",
            }

            ids.append(str(track.track_id))
            metadatas.append(metadata)
            documents.append(doc_text)
            valid_tracks.append(track)

        if documents:
            try:
                embeddings = create_embeddings(documents)
            except Exception as emb_err:
                logger.warning(
                    "Batch embedding generation failed for %d tracks: %s",
                    len(documents),
                    emb_err,
                )
                embeddings = []

            if embeddings and len(embeddings) == len(ids):
                collection.upsert(
                    ids=ids,
                    embeddings=embeddings,
                    metadatas=metadatas,
                    documents=documents,
                )
                logger.info("Successfully vector-indexed %d tracks into ChromaDB.", len(ids))

    except Exception as exc:
        logger.error(
            "Vector indexing failed (SQLite persistence remains authoritative): %s",
            exc,
        )


def upsert_track_vector(track: Track) -> bool:
    """Atomically create embedding and upsert a single track vector into ChromaDB.

    Avoids dropping the ChromaDB collection or re-embedding other tracks.
    """
    if not isinstance(track, Track) or not track.track_id:
        return False
    try:
        _index_track_vectors([track])
        return True
    except Exception as exc:
        logger.error("Failed atomic vector upsert for track_id=%s: %s", track.track_id, exc)
        return False


def upsert_track_vectors(tracks: list[Track]) -> int:
    """Atomically create embeddings and upsert a batch of tracks into ChromaDB."""
    if not tracks:
        return 0
    try:
        _index_track_vectors(tracks)
        return len(tracks)
    except Exception as exc:
        logger.error("Failed batch vector upsert for %d tracks: %s", len(tracks), exc)
        return 0


def rebuild_chroma_index() -> int:
    """Fetch all tracks from SQLite and rebuild the ChromaDB vector index from scratch."""
    import database.repositories as repositories
    initialize_database()
    all_tracks = repositories.list_tracks(limit=100000)
    if not all_tracks:
        logger.info("No tracks in SQLite database to index into ChromaDB.")
        return 0

    try:
        from integrations.chroma_client import get_chroma_client
        import config

        client = get_chroma_client()
        try:
            client.delete_collection(name=config.CHROMA_COLLECTION_NAME)
        except Exception:
            pass
        client.get_or_create_collection(name=config.CHROMA_COLLECTION_NAME)
    except Exception as exc:
        logger.error("Failed to initialize ChromaDB for index rebuild: %s", exc)
        raise

    _index_track_vectors(all_tracks)
    return len(all_tracks)


def delete_track_vectors(track_ids: list[int]) -> None:
    """Remove vector embeddings for a list of track IDs from ChromaDB."""
    if not track_ids:
        return
    try:
        from integrations.chroma_client import get_chroma_client
        import config

        client = get_chroma_client()
        try:
            collection = client.get_collection(name=config.CHROMA_COLLECTION_NAME)
            str_ids = [str(tid) for tid in track_ids]
            collection.delete(ids=str_ids)
            logger.info("Removed %d track vector(s) from ChromaDB.", len(str_ids))
        except Exception as col_err:
            logger.debug("ChromaDB collection get/delete failed (may be empty or uninitialized): %s", col_err)
    except Exception as exc:
        logger.error("Failed to delete track vectors from ChromaDB: %s", exc)


def index_audio_texture_vector(track_id: int, youtube_video_id: str, audio_embedding: list[float]) -> bool:
    """Upsert a 128-dimensional audio sound texture vector into ChromaDB audio collection."""
    if not track_id or not youtube_video_id or not audio_embedding:
        return False

    try:
        from integrations.chroma_client import get_or_create_collection
        import config

        collection = get_or_create_collection(name=config.CHROMA_AUDIO_COLLECTION_NAME)

        collection.upsert(
            ids=[str(track_id)],
            embeddings=[audio_embedding],
            metadatas=[{
                "track_id": track_id,
                "youtube_video_id": youtube_video_id,
            }],
            documents=[f"Audio texture vector for track_id={track_id}"],
        )
        logger.info("Indexed 128-dim audio texture vector for track_id=%d in ChromaDB.", track_id)
        return True
    except Exception as exc:
        logger.error("Failed to index audio texture vector for track_id=%d: %s", track_id, exc)
        return False


def clear_chroma_index() -> None:
    """Reset and re-initialize the ChromaDB vector collection."""

    try:
        from integrations.chroma_client import get_chroma_client
        import config

        client = get_chroma_client()
        try:
            client.delete_collection(name=config.CHROMA_COLLECTION_NAME)
        except Exception:
            pass
        client.get_or_create_collection(name=config.CHROMA_COLLECTION_NAME)
        logger.info("ChromaDB vector collection cleared and reset.")
    except Exception as exc:
        logger.error("Failed to clear ChromaDB vector index: %s", exc)

