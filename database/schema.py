"""
database/schema.py

SQLite schema definitions and initialization for the Personal Music
Intelligence System (PMIS).

SQLite is the authoritative source of truth for structured music metadata.
ChromaDB (configured elsewhere) is a derived vector index that can always
be deleted and rebuilt from the data represented by this schema.

This module is responsible ONLY for defining and initializing the schema
against a supplied SQLite connection. It does not create connections, run
migrations beyond additive/idempotent schema creation, or contain any
business logic, external API calls, or UI code.
"""

from __future__ import annotations

import sqlite3

from logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Table schema SQL
# ---------------------------------------------------------------------------
# All timestamp columns store ISO-8601 strings (e.g. "2026-08-09T12:30:15"),
# consistent with Python's `datetime.isoformat()`. Timezone handling is
# intentionally kept simple: callers are responsible for consistently using
# either naive local time or UTC when generating these values; the schema
# itself does not enforce a timezone.

RECORDINGS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS recordings (
    recording_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    isrc               TEXT UNIQUE,
    canonical_title    TEXT NOT NULL,
    canonical_artist   TEXT NOT NULL,
    composer           TEXT,
    album              TEXT,
    release_year       INTEGER,
    genre              TEXT,
    duration_seconds   INTEGER,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
"""

TRACKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tracks (
    track_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id        INTEGER REFERENCES recordings (recording_id),
    youtube_video_id     TEXT NOT NULL UNIQUE,
    clean_title          TEXT NOT NULL,
    primary_artist       TEXT,
    composer             TEXT,
    release_year         INTEGER,
    era_decade           TEXT,
    language             TEXT,
    genre                TEXT,
    moods                TEXT,
    actors_featured      TEXT,
    duration_seconds     INTEGER,
    youtube_url          TEXT NOT NULL,
    last_enrichment_attempt_at TEXT,
    last_enrichment_status     TEXT,
    album                TEXT,
    sub_genres           TEXT,
    lyricist             TEXT,
    track_type           TEXT DEFAULT 'original',
    bpm                  REAL,
    musical_key          TEXT,
    camelot_key          TEXT,
    loudness_lufs        REAL,
    spectral_centroid    REAL,
    tag_weights          TEXT,
    catalog_type         TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
"""



API_QUERY_CACHE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS api_query_cache (
    cache_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    provider          TEXT NOT NULL,
    query_key         TEXT NOT NULL,
    response_json     TEXT NOT NULL,
    cached_at         TEXT NOT NULL,
    UNIQUE(provider, query_key)
);
"""

ARTISTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS artists (
    artist_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name    TEXT NOT NULL UNIQUE,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
"""

TRACK_ARTISTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS track_artists (
    track_id          INTEGER NOT NULL,
    artist_id         INTEGER NOT NULL,
    position          INTEGER NOT NULL DEFAULT 1,
    role              TEXT DEFAULT 'primary',
    PRIMARY KEY (track_id, artist_id),
    FOREIGN KEY (track_id) REFERENCES tracks (track_id) ON DELETE CASCADE,
    FOREIGN KEY (artist_id) REFERENCES artists (artist_id) ON DELETE CASCADE
);
"""

FIELD_PROVENANCE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS field_provenance (
    provenance_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id          INTEGER NOT NULL,
    field_name        TEXT NOT NULL,
    value             TEXT,
    source            TEXT NOT NULL,
    confidence        REAL NOT NULL,
    updated_at        TEXT NOT NULL,
    UNIQUE(track_id, field_name),
    FOREIGN KEY (track_id) REFERENCES tracks (track_id) ON DELETE CASCADE
);
"""

METADATA_REVIEW_QUEUE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS metadata_review_queue (
    queue_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id              INTEGER NOT NULL,
    field_name            TEXT NOT NULL,
    existing_value        TEXT,
    candidate_value       TEXT,
    existing_source       TEXT,
    candidate_source      TEXT,
    existing_confidence   REAL,
    candidate_confidence  REAL,
    status                TEXT NOT NULL DEFAULT 'pending',
    created_at            TEXT NOT NULL,
    FOREIGN KEY (track_id) REFERENCES tracks (track_id) ON DELETE CASCADE
);
"""

TRACK_LYRICS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS track_lyrics (
    track_id         INTEGER PRIMARY KEY,
    plain_lyrics     TEXT,
    synced_lyrics    TEXT,
    source           TEXT NOT NULL,
    status           TEXT NOT NULL,
    fetched_at       TEXT NOT NULL,
    FOREIGN KEY (track_id) REFERENCES tracks (track_id) ON DELETE CASCADE
);
"""

PLAYLISTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS playlists (
    playlist_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_playlist_id  TEXT NOT NULL UNIQUE,
    playlist_name        TEXT NOT NULL,
    description          TEXT,
    imported_at          TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
"""

PLAYLIST_TRACKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id          INTEGER NOT NULL,
    track_id             INTEGER NOT NULL,
    position              INTEGER NOT NULL,
    added_at             TEXT NOT NULL,
    PRIMARY KEY (playlist_id, track_id),
    FOREIGN KEY (playlist_id)
        REFERENCES playlists (playlist_id)
        ON DELETE CASCADE,
    FOREIGN KEY (track_id)
        REFERENCES tracks (track_id)
        ON DELETE CASCADE
);
"""

TRACK_SOURCES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS track_sources (
    track_id             INTEGER NOT NULL,
    youtube_video_id     TEXT NOT NULL UNIQUE,
    raw_title            TEXT NOT NULL,
    raw_description      TEXT,
    raw_channel          TEXT,
    raw_duration         INTEGER,
    source_url           TEXT NOT NULL,
    fetched_at           TEXT NOT NULL,
    FOREIGN KEY (track_id)
        REFERENCES tracks (track_id)
        ON DELETE CASCADE
);
"""

YOUTUBE_PLAYLIST_MAPPING_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS youtube_playlist_mapping (
    mapping_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pmis_playlist_id    INTEGER NOT NULL UNIQUE,
    youtube_playlist_id TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    FOREIGN KEY (pmis_playlist_id)
        REFERENCES playlists (playlist_id)
        ON DELETE CASCADE
);
"""

YOUTUBE_SYNC_STATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS youtube_sync_state (
    sync_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    pmis_playlist_id     INTEGER NOT NULL UNIQUE,
    last_synced_at       TEXT,
    last_sync_status     TEXT NOT NULL,
    last_error           TEXT,
    synchronized_snapshot TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    FOREIGN KEY (pmis_playlist_id)
        REFERENCES playlists (playlist_id)
        ON DELETE CASCADE
);
"""

# Index SQL
TRACKS_YOUTUBE_VIDEO_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_youtube_video_id ON tracks (youtube_video_id);"
TRACKS_PRIMARY_ARTIST_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_primary_artist ON tracks (primary_artist);"
TRACKS_LANGUAGE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_language ON tracks (language);"
TRACKS_GENRE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_genre ON tracks (genre);"
TRACKS_ERA_DECADE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_era_decade ON tracks (era_decade);"
TRACKS_RELEASE_YEAR_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_tracks_release_year ON tracks (release_year);"
ARTISTS_CANONICAL_NAME_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_artists_canonical_name ON artists (canonical_name);"
TRACK_ARTISTS_TRACK_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_track_artists_track_id ON track_artists (track_id);"
TRACK_ARTISTS_ARTIST_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_track_artists_artist_id ON track_artists (artist_id);"
FIELD_PROVENANCE_TRACK_FIELD_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_field_provenance_track_field ON field_provenance (track_id, field_name);"
METADATA_REVIEW_QUEUE_TRACK_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_review_queue_track_id ON metadata_review_queue (track_id);"
PLAYLIST_TRACKS_PLAYLIST_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_playlist_tracks_playlist_id ON playlist_tracks (playlist_id);"
PLAYLIST_TRACKS_TRACK_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_playlist_tracks_track_id ON playlist_tracks (track_id);"
TRACK_SOURCES_YOUTUBE_VIDEO_ID_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_track_sources_youtube_video_id ON track_sources (youtube_video_id);"
YOUTUBE_PLAYLIST_MAPPING_PMIS_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_yt_mapping_pmis_playlist_id ON youtube_playlist_mapping (pmis_playlist_id);"
YOUTUBE_PLAYLIST_MAPPING_YT_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_yt_mapping_youtube_playlist_id ON youtube_playlist_mapping (youtube_playlist_id);"
YOUTUBE_SYNC_STATE_PMIS_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_yt_sync_state_pmis_playlist_id ON youtube_sync_state (pmis_playlist_id);"
API_QUERY_CACHE_PROVIDER_KEY_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_api_cache_provider_key ON api_query_cache (provider, query_key);"

RECORDINGS_ISRC_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_recordings_isrc ON recordings (isrc);"
RECORDINGS_CANONICAL_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_recordings_canonical ON recordings (canonical_title, canonical_artist);"

_TABLE_STATEMENTS: tuple[str, ...] = (
    RECORDINGS_TABLE_SQL,
    TRACKS_TABLE_SQL,
    ARTISTS_TABLE_SQL,
    TRACK_ARTISTS_TABLE_SQL,
    FIELD_PROVENANCE_TABLE_SQL,
    METADATA_REVIEW_QUEUE_TABLE_SQL,
    TRACK_LYRICS_TABLE_SQL,
    PLAYLISTS_TABLE_SQL,
    PLAYLIST_TRACKS_TABLE_SQL,
    TRACK_SOURCES_TABLE_SQL,
    YOUTUBE_PLAYLIST_MAPPING_TABLE_SQL,
    YOUTUBE_SYNC_STATE_TABLE_SQL,
    API_QUERY_CACHE_TABLE_SQL,
)

_INDEX_STATEMENTS: tuple[str, ...] = (
    RECORDINGS_ISRC_INDEX_SQL,
    RECORDINGS_CANONICAL_INDEX_SQL,
    TRACKS_YOUTUBE_VIDEO_ID_INDEX_SQL,
    TRACKS_PRIMARY_ARTIST_INDEX_SQL,
    TRACKS_LANGUAGE_INDEX_SQL,
    TRACKS_GENRE_INDEX_SQL,
    TRACKS_ERA_DECADE_INDEX_SQL,
    TRACKS_RELEASE_YEAR_INDEX_SQL,
    ARTISTS_CANONICAL_NAME_INDEX_SQL,
    TRACK_ARTISTS_TRACK_ID_INDEX_SQL,
    TRACK_ARTISTS_ARTIST_ID_INDEX_SQL,
    FIELD_PROVENANCE_TRACK_FIELD_INDEX_SQL,
    METADATA_REVIEW_QUEUE_TRACK_ID_INDEX_SQL,
    PLAYLIST_TRACKS_PLAYLIST_ID_INDEX_SQL,
    PLAYLIST_TRACKS_TRACK_ID_INDEX_SQL,
    TRACK_SOURCES_YOUTUBE_VIDEO_ID_INDEX_SQL,
    YOUTUBE_PLAYLIST_MAPPING_PMIS_INDEX_SQL,
    YOUTUBE_PLAYLIST_MAPPING_YT_INDEX_SQL,
    YOUTUBE_SYNC_STATE_PMIS_INDEX_SQL,
    API_QUERY_CACHE_PROVIDER_KEY_INDEX_SQL,
)


def initialize_schema(connection: sqlite3.Connection) -> None:
    """Create the PMIS schema (tables and indexes) if it does not exist."""
    try:
        cursor = connection.cursor()

        for statement in _TABLE_STATEMENTS:
            cursor.execute(statement)

        for statement in _INDEX_STATEMENTS:
            cursor.execute(statement)

        # Migration helper: ensure additive columns exist on tracks table
        cursor.execute("PRAGMA table_info(tracks)")
        columns = [row[1] for row in cursor.fetchall()]
        if "recording_id" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN recording_id INTEGER REFERENCES recordings(recording_id)")
        if "last_enrichment_attempt_at" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN last_enrichment_attempt_at TEXT")
        if "last_enrichment_status" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN last_enrichment_status TEXT")
        if "album" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN album TEXT")
        if "sub_genres" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN sub_genres TEXT")
        if "lyricist" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN lyricist TEXT")
        if "track_type" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN track_type TEXT DEFAULT 'original'")
        if "bpm" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN bpm REAL")
        if "musical_key" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN musical_key TEXT")
        if "camelot_key" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN camelot_key TEXT")
        if "loudness_lufs" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN loudness_lufs REAL")
        if "spectral_centroid" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN spectral_centroid REAL")
        if "tag_weights" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN tag_weights TEXT")
        if "catalog_type" not in columns:
            cursor.execute("ALTER TABLE tracks ADD COLUMN catalog_type TEXT")

        connection.commit()


    except sqlite3.Error:
        logger.exception("PMIS schema initialization failed while creating tables/indexes.")
        raise

    logger.info(
        "PMIS schema initialized (%d tables, %d indexes verified).",
        len(_TABLE_STATEMENTS),
        len(_INDEX_STATEMENTS),
    )

