"""
database/models.py

Python-side data models for the Personal Music Intelligence System (PMIS)
core relational entities.

These models are plain dataclasses that mirror the SQLite schema defined in
`database/schema.py`. They exist purely to give application code typed,
validated, transparent structures to pass around; they do not create
database connections, execute SQL, or perform any I/O.

Core entities:
    Track          - canonical, enriched music track
    Playlist       - imported YouTube playlist
    PlaylistTrack  - many-to-many playlist/track membership
    TrackSource    - raw, unenriched YouTube ingestion data for a track
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


def _require_non_empty(value: str, field_name: str) -> None:
    """Raise ValueError if a required string field is empty/blank."""
    if not value or not value.strip():
        raise ValueError(f"'{field_name}' cannot be empty.")


def _require_non_negative(value: int, field_name: str) -> None:
    """Raise ValueError if a numeric field is negative."""
    if value < 0:
        raise ValueError(f"'{field_name}' cannot be negative.")


@dataclass
class Artist:
    """Artist entity representation."""

    artist_id: int
    canonical_name: str
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        _require_non_empty(self.canonical_name, "canonical_name")

    def to_dict(self) -> dict[str, object]:
        return {
            "artist_id": self.artist_id,
            "canonical_name": self.canonical_name,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass
class TrackArtist:
    """Join record between track and normalized artist."""

    track_id: int
    artist_id: int
    position: int = 1
    role: str = "primary"


@dataclass
class FieldProvenance:
    """Field-level metadata provenance record."""

    provenance_id: int
    track_id: int
    field_name: str
    source: str
    confidence: float
    updated_at: datetime
    value: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "provenance_id": self.provenance_id,
            "track_id": self.track_id,
            "field_name": self.field_name,
            "value": self.value,
            "source": self.source,
            "confidence": self.confidence,
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass
class MetadataReviewItem:
    """Metadata conflict review queue entry."""

    queue_id: int
    track_id: int
    field_name: str
    created_at: datetime
    existing_value: str | None = None
    candidate_value: str | None = None
    existing_source: str | None = None
    candidate_source: str | None = None
    existing_confidence: float | None = None
    candidate_confidence: float | None = None
    status: str = "pending"

    def to_dict(self) -> dict[str, object]:
        return {
            "queue_id": self.queue_id,
            "track_id": self.track_id,
            "field_name": self.field_name,
            "existing_value": self.existing_value,
            "candidate_value": self.candidate_value,
            "existing_source": self.existing_source,
            "candidate_source": self.candidate_source,
            "existing_confidence": self.existing_confidence,
            "candidate_confidence": self.candidate_confidence,
            "status": self.status,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class TrackLyrics:
    """Lyrics persistence record for a track."""

    track_id: int
    source: str
    status: str  # 'found', 'checked_not_found', 'instrumental', 'never_checked'
    fetched_at: datetime
    plain_lyrics: str | None = None
    synced_lyrics: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "track_id": self.track_id,
            "plain_lyrics": self.plain_lyrics,
            "synced_lyrics": self.synced_lyrics,
            "source": self.source,
            "status": self.status,
            "fetched_at": self.fetched_at.isoformat(),
        }


@dataclass
class Recording:
    """Canonical music recording work entity representation."""

    recording_id: int
    canonical_title: str
    canonical_artist: str
    created_at: datetime
    updated_at: datetime
    isrc: str | None = None
    composer: str | None = None
    album: str | None = None
    release_year: int | None = None
    genre: str | None = None
    duration_seconds: int | None = None

    def __post_init__(self) -> None:
        _require_non_empty(self.canonical_title, "canonical_title")
        _require_non_empty(self.canonical_artist, "canonical_artist")

    def to_dict(self) -> dict[str, object]:
        return {
            "recording_id": self.recording_id,
            "isrc": self.isrc,
            "canonical_title": self.canonical_title,
            "canonical_artist": self.canonical_artist,
            "composer": self.composer,
            "album": self.album,
            "release_year": self.release_year,
            "genre": self.genre,
            "duration_seconds": self.duration_seconds,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass
class Track:
    """A canonical, enriched music track."""

    track_id: int
    youtube_video_id: str
    clean_title: str
    youtube_url: str
    created_at: datetime
    updated_at: datetime
    recording_id: int | None = None
    primary_artist: str | None = None
    composer: str | None = None
    release_year: int | None = None
    era_decade: str | None = None
    language: str | None = None
    genre: str | None = None
    moods: list[str] = field(default_factory=list)
    actors_featured: list[str] = field(default_factory=list)
    duration_seconds: int | None = None
    last_enrichment_attempt_at: datetime | None = None
    last_enrichment_status: str | None = None
    album: str | None = None
    sub_genres: list[str] = field(default_factory=list)
    lyricist: str | None = None
    track_type: str = "original"
    bpm: float | None = None
    musical_key: str | None = None
    camelot_key: str | None = None
    loudness_lufs: float | None = None
    spectral_centroid: float | None = None
    tag_weights: dict[str, float] = field(default_factory=dict)
    catalog_type: str | None = None


    def __post_init__(self) -> None:
        _require_non_empty(self.youtube_video_id, "youtube_video_id")
        _require_non_empty(self.clean_title, "clean_title")
        _require_non_empty(self.youtube_url, "youtube_url")

        if self.duration_seconds is not None:
            _require_non_negative(self.duration_seconds, "duration_seconds")

        if self.release_year is not None:
            _require_non_negative(self.release_year, "release_year")

    @property
    def title(self) -> str:
        """Property alias for clean_title to support generic track title access."""
        return self.clean_title

    @property
    def album_movie(self) -> str | None:
        """Property alias for album to support album_movie attribute access."""
        return self.album

    def to_dict(self) -> dict[str, object]:
        """Return a plain-dict representation of this track."""
        return {
            "track_id": self.track_id,
            "recording_id": self.recording_id,
            "youtube_video_id": self.youtube_video_id,
            "clean_title": self.clean_title,
            "primary_artist": self.primary_artist,
            "composer": self.composer,
            "release_year": self.release_year,
            "era_decade": self.era_decade,
            "language": self.language,
            "genre": self.genre,
            "sub_genres": list(self.sub_genres),
            "moods": list(self.moods),
            "actors_featured": list(self.actors_featured),
            "duration_seconds": self.duration_seconds,
            "youtube_url": self.youtube_url,
            "album": self.album,
            "lyricist": self.lyricist,
            "track_type": self.track_type,
            "bpm": self.bpm,
            "musical_key": self.musical_key,
            "camelot_key": self.camelot_key,
            "loudness_lufs": self.loudness_lufs,
            "spectral_centroid": self.spectral_centroid,
            "tag_weights": dict(self.tag_weights),
            "catalog_type": self.catalog_type,
            "last_enrichment_attempt_at": self.last_enrichment_attempt_at.isoformat() if self.last_enrichment_attempt_at else None,
            "last_enrichment_status": self.last_enrichment_status,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }





@dataclass
class Playlist:
    """An imported YouTube playlist.

    `youtube_playlist_id` is the playlist's external canonical identity
    (the YouTube playlist ID). `playlist_id` is PMIS's internal
    identifier, assigned by SQLite on insert; use `playlist_id=0` as a
    placeholder for a not-yet-persisted playlist.
    """

    playlist_id: int
    youtube_playlist_id: str
    playlist_name: str
    imported_at: datetime
    updated_at: datetime
    description: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty(self.youtube_playlist_id, "youtube_playlist_id")
        _require_non_empty(self.playlist_name, "playlist_name")

    def to_dict(self) -> dict[str, object]:
        """Return a plain-dict representation of this playlist."""
        return {
            "playlist_id": self.playlist_id,
            "youtube_playlist_id": self.youtube_playlist_id,
            "playlist_name": self.playlist_name,
            "description": self.description,
            "imported_at": self.imported_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass
class PlaylistTrack:
    """A single playlist-to-track membership record.

    Represents one row of the many-to-many relationship between playlists
    and tracks; it does not carry any track- or playlist-specific
    metadata, which belongs on `Track` and `Playlist` respectively.

    `position` records the track's original ordering within the playlist.
    """

    playlist_id: int
    track_id: int
    position: int
    added_at: datetime

    def __post_init__(self) -> None:
        _require_non_negative(self.position, "position")

    def to_dict(self) -> dict[str, object]:
        """Return a plain-dict representation of this membership record."""
        return {
            "playlist_id": self.playlist_id,
            "track_id": self.track_id,
            "position": self.position,
            "added_at": self.added_at.isoformat(),
        }


@dataclass
class TrackSource:
    """Raw, unenriched YouTube metadata captured during ingestion.

    Kept separate from `Track` so that LLM-based metadata enrichment can be
    re-run at any time without re-fetching data from YouTube:

        YouTube raw metadata -> TrackSource -> LLM enrichment -> Track
    """

    track_id: int
    youtube_video_id: str
    raw_title: str
    source_url: str
    fetched_at: datetime
    raw_description: str | None = None
    raw_channel: str | None = None
    raw_duration: int | None = None

    def __post_init__(self) -> None:
        _require_non_empty(self.youtube_video_id, "youtube_video_id")
        _require_non_empty(self.raw_title, "raw_title")
        _require_non_empty(self.source_url, "source_url")

        if self.raw_duration is not None:
            _require_non_negative(self.raw_duration, "raw_duration")

    def to_dict(self) -> dict[str, object]:
        """Return a plain-dict representation of this raw source record."""
        return {
            "track_id": self.track_id,
            "youtube_video_id": self.youtube_video_id,
            "raw_title": self.raw_title,
            "raw_description": self.raw_description,
            "raw_channel": self.raw_channel,
            "raw_duration": self.raw_duration,
            "source_url": self.source_url,
            "fetched_at": self.fetched_at.isoformat(),
        }
