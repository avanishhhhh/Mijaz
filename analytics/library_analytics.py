"""
analytics/library_analytics.py

Library-level descriptive analytics module for the Personal Music Intelligence
System (PMIS).

This module provides deterministic, descriptive analytics over the user's
persisted music library. It aggregates metrics such as library size, listening
duration, metadata completeness, and distributions across genres, languages,
decades (eras), moods, artists, and composers.

Architectural boundaries:
    - Reads tracks directly or via `database.repositories`.
    - Returns typed, immutable dataclasses (`LibraryAnalytics`, `MetadataCompleteness`, `FieldCompleteness`).
    - Does NOT call OpenAI, YouTube Data APIs, or ChromaDB.
    - Does NOT execute raw SQL or handle SQLite connections directly.
    - Does NOT implement Music DNA clustering, recommendations, ranking, retrieval, smart queue generation, or UI logic.
    - Does NOT mutate input Track instances.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Final

import database.repositories as repositories
from database.models import Track
from logger import get_logger

logger = get_logger(__name__)

# Core metadata fields evaluated for library completeness
EVALUATED_METADATA_FIELDS: Final[tuple[str, ...]] = (
    "primary_artist",
    "composer",
    "release_year",
    "era_decade",
    "language",
    "genre",
    "moods",
    "actors_featured",
    "duration_seconds",
)

# Recommended Top-N default limit
DEFAULT_TOP_N_LIMIT: Final[int] = 10


@dataclass(frozen=True)
class FieldCompleteness:
    """Completeness metrics for a single metadata field across the library.

    Attributes:
        field_name: Name of the evaluated metadata field.
        populated_count: Number of tracks where this field is populated.
        missing_count: Number of tracks where this field is missing/empty.
        completeness_ratio: Ratio of populated tracks to total tracks (0.0 to 1.0).
    """

    field_name: str
    populated_count: int
    missing_count: int
    completeness_ratio: float

    def __post_init__(self) -> None:
        if isinstance(self.populated_count, bool) or not isinstance(self.populated_count, int):
            raise ValueError(
                f"populated_count must be an integer, got {type(self.populated_count).__name__}"
            )
        if isinstance(self.missing_count, bool) or not isinstance(self.missing_count, int):
            raise ValueError(
                f"missing_count must be an integer, got {type(self.missing_count).__name__}"
            )
        if isinstance(self.completeness_ratio, bool) or not isinstance(
            self.completeness_ratio, (int, float)
        ):
            raise ValueError(
                f"completeness_ratio must be a float, got {type(self.completeness_ratio).__name__}"
            )
        if self.populated_count < 0:
            raise ValueError(f"populated_count cannot be negative: {self.populated_count}")
        if self.missing_count < 0:
            raise ValueError(f"missing_count cannot be negative: {self.missing_count}")
        if not (0.0 <= float(self.completeness_ratio) <= 1.0):
            raise ValueError(
                f"completeness_ratio must be between 0.0 and 1.0, got: {self.completeness_ratio}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict representation of field completeness metrics."""
        return {
            "field_name": self.field_name,
            "populated_count": self.populated_count,
            "missing_count": self.missing_count,
            "completeness_ratio": round(float(self.completeness_ratio), 4),
        }


@dataclass(frozen=True)
class MetadataCompleteness:
    """Aggregated metadata completeness metrics across all tracked fields.

    Attributes:
        overall_completeness_ratio: Average completeness ratio across evaluated fields (0.0 to 1.0).
        field_completeness: Mapping of field name to FieldCompleteness object.
    """

    overall_completeness_ratio: float
    field_completeness: dict[str, FieldCompleteness]

    def __post_init__(self) -> None:
        if isinstance(self.overall_completeness_ratio, bool) or not isinstance(
            self.overall_completeness_ratio, (int, float)
        ):
            raise ValueError(
                f"overall_completeness_ratio must be a float, got {type(self.overall_completeness_ratio).__name__}"
            )
        if not (0.0 <= float(self.overall_completeness_ratio) <= 1.0):
            raise ValueError(
                f"overall_completeness_ratio must be between 0.0 and 1.0, got: {self.overall_completeness_ratio}"
            )
        object.__setattr__(self, "field_completeness", dict(self.field_completeness))

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict representation of overall metadata completeness."""
        return {
            "overall_completeness_ratio": round(float(self.overall_completeness_ratio), 4),
            "field_completeness": {
                key: fc.to_dict() for key, fc in self.field_completeness.items()
            },
        }


@dataclass(frozen=True)
class LibraryAnalytics:
    """Immutable aggregate analytics result for a music library.

    Attributes:
        total_tracks: Total number of tracks analyzed.
        total_duration_seconds: Sum of known track durations in seconds.
        tracks_with_duration: Number of tracks with a known duration.
        tracks_without_duration: Number of tracks with missing duration.
        unique_artists: Number of unique non-empty primary artists.
        unique_composers: Number of unique non-empty composers.
        unique_genres: Number of unique non-empty genres.
        unique_languages: Number of unique non-empty languages.
        unique_eras: Number of unique non-empty era/decade designations.
        genre_distribution: Frequency count by genre, sorted by count desc then label asc.
        language_distribution: Frequency count by language, sorted by count desc then label asc.
        era_distribution: Frequency count by era/decade, sorted by count desc then label asc.
        mood_distribution: Frequency count by mood, sorted by count desc then label asc.
        artist_track_counts: Track counts per primary artist, sorted by count desc then label asc.
        composer_track_counts: Track counts per composer, sorted by count desc then label asc.
        metadata_completeness: MetadataCompleteness report for the library.
        most_common_genre: Most frequent genre, or None if library has no genres.
        most_common_language: Most frequent language, or None if library has no languages.
        most_common_era: Most frequent era, or None if library has no eras.
        most_common_mood: Most frequent mood, or None if library has no moods.
        most_common_artist: Most frequent artist, or None if library has no artists.
        most_common_composer: Most frequent composer, or None if library has no composers.
    """

    total_tracks: int
    total_duration_seconds: int
    tracks_with_duration: int
    tracks_without_duration: int
    unique_artists: int
    unique_composers: int
    unique_genres: int
    unique_languages: int
    unique_eras: int
    genre_distribution: dict[str, int]
    language_distribution: dict[str, int]
    era_distribution: dict[str, int]
    mood_distribution: dict[str, int]
    artist_track_counts: dict[str, int]
    composer_track_counts: dict[str, int]
    metadata_completeness: MetadataCompleteness
    most_common_genre: str | None = None
    most_common_language: str | None = None
    most_common_era: str | None = None
    most_common_mood: str | None = None
    most_common_artist: str | None = None
    most_common_composer: str | None = None

    def __post_init__(self) -> None:
        # Validate integer fields and reject booleans
        for field_name in (
            "total_tracks",
            "total_duration_seconds",
            "tracks_with_duration",
            "tracks_without_duration",
            "unique_artists",
            "unique_composers",
            "unique_genres",
            "unique_languages",
            "unique_eras",
        ):
            val = getattr(self, field_name)
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"'{field_name}' must be an integer, got {type(val).__name__}")
            if val < 0:
                raise ValueError(f"'{field_name}' cannot be negative: {val}")

        if self.tracks_with_duration + self.tracks_without_duration != self.total_tracks:
            raise ValueError(
                f"Sum of tracks_with_duration ({self.tracks_with_duration}) and "
                f"tracks_without_duration ({self.tracks_without_duration}) must equal total_tracks ({self.total_tracks})."
            )

        # Make defensive copies of dictionaries
        object.__setattr__(self, "genre_distribution", dict(self.genre_distribution))
        object.__setattr__(self, "language_distribution", dict(self.language_distribution))
        object.__setattr__(self, "era_distribution", dict(self.era_distribution))
        object.__setattr__(self, "mood_distribution", dict(self.mood_distribution))
        object.__setattr__(self, "artist_track_counts", dict(self.artist_track_counts))
        object.__setattr__(self, "composer_track_counts", dict(self.composer_track_counts))

    @property
    def top_genres(self) -> dict[str, int]:
        """Return the top N genres by frequency (default 10)."""
        return dict(list(self.genre_distribution.items())[:DEFAULT_TOP_N_LIMIT])

    @property
    def top_languages(self) -> dict[str, int]:
        """Return the top N languages by frequency (default 10)."""
        return dict(list(self.language_distribution.items())[:DEFAULT_TOP_N_LIMIT])

    @property
    def top_eras(self) -> dict[str, int]:
        """Return the top N eras by frequency (default 10)."""
        return dict(list(self.era_distribution.items())[:DEFAULT_TOP_N_LIMIT])

    @property
    def top_moods(self) -> dict[str, int]:
        """Return the top N moods by frequency (default 10)."""
        return dict(list(self.mood_distribution.items())[:DEFAULT_TOP_N_LIMIT])

    @property
    def top_artists(self) -> dict[str, int]:
        """Return the top N artists by track count (default 10)."""
        return dict(list(self.artist_track_counts.items())[:DEFAULT_TOP_N_LIMIT])

    @property
    def top_composers(self) -> dict[str, int]:
        """Return the top N composers by track count (default 10)."""
        return dict(list(self.composer_track_counts.items())[:DEFAULT_TOP_N_LIMIT])

    def to_dict(self) -> dict[str, Any]:
        """Return a plain, JSON-serializable dictionary representation of the analytics."""
        return {
            "total_tracks": self.total_tracks,
            "total_duration_seconds": self.total_duration_seconds,
            "tracks_with_duration": self.tracks_with_duration,
            "tracks_without_duration": self.tracks_without_duration,
            "unique_artists": self.unique_artists,
            "unique_composers": self.unique_composers,
            "unique_genres": self.unique_genres,
            "unique_languages": self.unique_languages,
            "unique_eras": self.unique_eras,
            "genre_distribution": dict(self.genre_distribution),
            "language_distribution": dict(self.language_distribution),
            "era_distribution": dict(self.era_distribution),
            "mood_distribution": dict(self.mood_distribution),
            "artist_track_counts": dict(self.artist_track_counts),
            "composer_track_counts": dict(self.composer_track_counts),
            "metadata_completeness": self.metadata_completeness.to_dict(),
            "most_common_genre": self.most_common_genre,
            "most_common_language": self.most_common_language,
            "most_common_era": self.most_common_era,
            "most_common_mood": self.most_common_mood,
            "most_common_artist": self.most_common_artist,
            "most_common_composer": self.most_common_composer,
            "top_genres": self.top_genres,
            "top_languages": self.top_languages,
            "top_eras": self.top_eras,
            "top_moods": self.top_moods,
            "top_artists": self.top_artists,
            "top_composers": self.top_composers,
        }


# ---------------------------------------------------------------------------
# Private Helper Functions
# ---------------------------------------------------------------------------


def _validate_tracks_input(tracks: Any) -> None:
    """Validate supplied tracks argument to ensure it is a list of Track objects or None."""
    if tracks is None:
        return
    if not isinstance(tracks, list):
        raise ValueError(
            f"Expected 'tracks' to be a list of Track objects or None, got {type(tracks).__name__}"
        )
    for idx, element in enumerate(tracks):
        if element is None:
            raise ValueError(f"Invalid element at index {idx}: track is None.")
        if not isinstance(element, Track):
            raise ValueError(
                f"Invalid element at index {idx}: expected Track instance, got {type(element).__name__}."
            )


def _normalize_string(val: str | None) -> tuple[str, str] | None:
    """Normalize a scalar string field for analytics.

    Returns:
        A tuple of (lowercase_key, raw_stripped_str) if non-empty, else None.
    """
    if val is None:
        return None
    if not isinstance(val, str):
        return None
    cleaned = val.strip()
    if not cleaned:
        return None
    return cleaned.lower(), cleaned


class _CategoryAccumulator:
    """Helper accumulator for building normalized frequency distributions."""

    def __init__(self) -> None:
        # key -> count
        self.counts: dict[str, int] = defaultdict(int)
        # key -> Counter of raw variant spellings
        self.variants: dict[str, Counter[str]] = defaultdict(Counter)

    def add(self, raw_str: str) -> None:
        norm = _normalize_string(raw_str)
        if norm is None:
            return
        key, stripped = norm
        self.counts[key] += 1
        self.variants[key][stripped] += 1

    def build_distribution(self) -> dict[str, int]:
        """Build a deterministically ordered distribution mapping canonical_label -> count.

        Sorting order:
            1. Count descending
            2. Canonical label ascending
        """
        items: list[tuple[str, int]] = []
        for key, total_count in self.counts.items():
            # Pick canonical label: highest variant frequency, tie-break alphabetically ascending
            variant_counts = self.variants[key]
            canonical_label = sorted(
                variant_counts.items(), key=lambda x: (-x[1], x[0])
            )[0][0]
            items.append((canonical_label, total_count))

        # Sort items deterministically: count descending, label ascending
        items.sort(key=lambda x: (-x[1], x[0]))
        return {label: count for label, count in items}


def _is_populated_scalar(val: Any) -> bool:
    """Check if a scalar field is populated (not None and not empty string)."""
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    return True


def _is_populated_list(val_list: Any) -> bool:
    """Check if a list field is populated (non-empty and contains non-blank string)."""
    if not val_list or not isinstance(val_list, list):
        return False
    return any(isinstance(item, str) and bool(item.strip()) for item in val_list)


# ---------------------------------------------------------------------------
# Primary Public API
# ---------------------------------------------------------------------------


def analyze_library(
    tracks: list[Track] | None = None,
) -> LibraryAnalytics:
    """Perform deterministic descriptive analytics over the music library.

    Args:
        tracks: Optional list of Track objects. If None, retrieves the full
            authoritative library from `database.repositories`.

    Returns:
        An immutable `LibraryAnalytics` object containing aggregate metrics,
        distributions, and metadata completeness details.

    Raises:
        ValueError: If `tracks` contains non-Track elements or is malformed.
        Exception: Re-raises any repository failures after logging.
    """
    if tracks is not None:
        _validate_tracks_input(tracks)
        tracks_to_analyze = tracks
    else:
        logger.info("No tracks provided to analyze_library; fetching full library via repository.")
        try:
            tracks_to_analyze = repositories.list_tracks()
        except Exception:
            logger.exception("Failed to retrieve tracks from database.repositories.")
            raise

    total_tracks = len(tracks_to_analyze)
    logger.info("Starting descriptive library analytics for %d tracks.", total_tracks)

    if total_tracks == 0:
        logger.info("Library is empty. Returning empty LibraryAnalytics profile.")
        empty_field_completeness = {
            f_name: FieldCompleteness(
                field_name=f_name,
                populated_count=0,
                missing_count=0,
                completeness_ratio=0.0,
            )
            for f_name in EVALUATED_METADATA_FIELDS
        }
        empty_metadata_completeness = MetadataCompleteness(
            overall_completeness_ratio=0.0,
            field_completeness=empty_field_completeness,
        )
        return LibraryAnalytics(
            total_tracks=0,
            total_duration_seconds=0,
            tracks_with_duration=0,
            tracks_without_duration=0,
            unique_artists=0,
            unique_composers=0,
            unique_genres=0,
            unique_languages=0,
            unique_eras=0,
            genre_distribution={},
            language_distribution={},
            era_distribution={},
            mood_distribution={},
            artist_track_counts={},
            composer_track_counts={},
            metadata_completeness=empty_metadata_completeness,
            most_common_genre=None,
            most_common_language=None,
            most_common_era=None,
            most_common_mood=None,
            most_common_artist=None,
            most_common_composer=None,
        )

    # Accumulators for metrics
    total_duration_seconds = 0
    tracks_with_duration = 0
    tracks_without_duration = 0

    genre_acc = _CategoryAccumulator()
    language_acc = _CategoryAccumulator()
    era_acc = _CategoryAccumulator()
    mood_acc = _CategoryAccumulator()
    artist_acc = _CategoryAccumulator()
    composer_acc = _CategoryAccumulator()

    populated_counts: dict[str, int] = defaultdict(int)

    # Bulk fetch normalized artist entities for tracks
    track_ids = [t.track_id for t in tracks_to_analyze if hasattr(t, "track_id") and t.track_id]
    track_artists_map = repositories.get_artists_for_tracks(track_ids) if track_ids else {}

    # Single pass over track collection
    for track in tracks_to_analyze:
        # 1. Primary Artist / Normalized Artist Entities
        t_artists = track_artists_map.get(getattr(track, "track_id", 0), [])
        artist_names: list[str] = [a.canonical_name for a in t_artists]
        if not artist_names and (getattr(track, "primary_artist", None) or getattr(track, "artist", None)):
            from pipeline.enricher import split_artists
            raw_art = getattr(track, "primary_artist", None) or getattr(track, "artist", None)
            artist_names = split_artists(str(raw_art))

        if artist_names:
            populated_counts["primary_artist"] += 1
            seen_artist_keys: set[str] = set()
            for name in artist_names:
                norm = _normalize_string(name)
                if norm is not None:
                    key, stripped = norm
                    if key not in seen_artist_keys:
                        seen_artist_keys.add(key)
                        artist_acc.add(stripped)


        # 2. Composer
        if _is_populated_scalar(track.composer):
            populated_counts["composer"] += 1
            composer_acc.add(str(track.composer))

        # 3. Release Year
        if _is_populated_scalar(track.release_year):
            populated_counts["release_year"] += 1

        # 4. Era / Decade
        if _is_populated_scalar(track.era_decade):
            populated_counts["era_decade"] += 1
            era_acc.add(str(track.era_decade))

        # 5. Language
        if _is_populated_scalar(track.language):
            populated_counts["language"] += 1
            language_acc.add(str(track.language))

        # 6. Genre
        if _is_populated_scalar(track.genre):
            populated_counts["genre"] += 1
            genre_acc.add(str(track.genre))

        # 7. Moods (multi-valued list field)
        if _is_populated_list(track.moods):
            populated_counts["moods"] += 1
            # Deduplicate moods within the same track by lowercase key
            seen_mood_keys: set[str] = set()
            for mood_str in track.moods:
                norm = _normalize_string(mood_str)
                if norm is not None:
                    key, stripped = norm
                    if key not in seen_mood_keys:
                        seen_mood_keys.add(key)
                        mood_acc.add(stripped)

        # 8. Actors Featured (list field)
        if _is_populated_list(track.actors_featured):
            populated_counts["actors_featured"] += 1

        # 9. Duration Seconds
        if track.duration_seconds is not None:
            populated_counts["duration_seconds"] += 1
            tracks_with_duration += 1
            total_duration_seconds += int(track.duration_seconds)
        else:
            tracks_without_duration += 1

    # Build distributions
    genre_dist = genre_acc.build_distribution()
    language_dist = language_acc.build_distribution()
    era_dist = era_acc.build_distribution()
    mood_dist = mood_acc.build_distribution()
    artist_dist = artist_acc.build_distribution()
    composer_dist = composer_acc.build_distribution()

    # Calculate metadata completeness
    field_completeness_map: dict[str, FieldCompleteness] = {}
    for f_name in EVALUATED_METADATA_FIELDS:
        pop_cnt = populated_counts[f_name]
        miss_cnt = total_tracks - pop_cnt
        ratio = pop_cnt / float(total_tracks)
        field_completeness_map[f_name] = FieldCompleteness(
            field_name=f_name,
            populated_count=pop_cnt,
            missing_count=miss_cnt,
            completeness_ratio=ratio,
        )

    overall_ratio = sum(fc.completeness_ratio for fc in field_completeness_map.values()) / len(
        EVALUATED_METADATA_FIELDS
    )
    metadata_completeness = MetadataCompleteness(
        overall_completeness_ratio=overall_ratio,
        field_completeness=field_completeness_map,
    )

    # Top summary fields
    most_common_genre = next(iter(genre_dist.keys())) if genre_dist else None
    most_common_language = next(iter(language_dist.keys())) if language_dist else None
    most_common_era = next(iter(era_dist.keys())) if era_dist else None
    most_common_mood = next(iter(mood_dist.keys())) if mood_dist else None
    most_common_artist = next(iter(artist_dist.keys())) if artist_dist else None
    most_common_composer = next(iter(composer_dist.keys())) if composer_dist else None

    logger.info(
        "Library analysis complete: %d tracks, %d seconds duration, %.2f%% metadata completeness.",
        total_tracks,
        total_duration_seconds,
        overall_ratio * 100.0,
    )

    return LibraryAnalytics(
        total_tracks=total_tracks,
        total_duration_seconds=total_duration_seconds,
        tracks_with_duration=tracks_with_duration,
        tracks_without_duration=tracks_without_duration,
        unique_artists=len(artist_dist),
        unique_composers=len(composer_dist),
        unique_genres=len(genre_dist),
        unique_languages=len(language_dist),
        unique_eras=len(era_dist),
        genre_distribution=genre_dist,
        language_distribution=language_dist,
        era_distribution=era_dist,
        mood_distribution=mood_dist,
        artist_track_counts=artist_dist,
        composer_track_counts=composer_dist,
        metadata_completeness=metadata_completeness,
        most_common_genre=most_common_genre,
        most_common_language=most_common_language,
        most_common_era=most_common_era,
        most_common_mood=most_common_mood,
        most_common_artist=most_common_artist,
        most_common_composer=most_common_composer,
    )


def get_library_summary(
    analytics: LibraryAnalytics | None = None,
    tracks: list[Track] | None = None,
) -> dict[str, Any]:
    """Return a high-level summary dict of library analytics.

    Args:
        analytics: Optional pre-calculated LibraryAnalytics object.
        tracks: Optional list of Track objects to analyze if `analytics` is None.

    Returns:
        JSON-friendly summary dictionary.
    """
    if analytics is None:
        analytics = analyze_library(tracks)
    return {
        "total_tracks": analytics.total_tracks,
        "total_duration_seconds": analytics.total_duration_seconds,
        "tracks_with_duration": analytics.tracks_with_duration,
        "tracks_without_duration": analytics.tracks_without_duration,
        "unique_genres": analytics.unique_genres,
        "unique_artists": analytics.unique_artists,
        "unique_languages": analytics.unique_languages,
        "unique_eras": analytics.unique_eras,
        "unique_composers": analytics.unique_composers,
        "most_common_genre": analytics.most_common_genre,
        "most_common_artist": analytics.most_common_artist,
        "most_common_language": analytics.most_common_language,
        "most_common_era": analytics.most_common_era,
        "most_common_mood": analytics.most_common_mood,
        "overall_completeness_ratio": round(
            analytics.metadata_completeness.overall_completeness_ratio, 4
        ),
        "top_genres": analytics.top_genres,
        "top_artists": analytics.top_artists,
    }


def get_tracks_missing_metadata(
    tracks: list[Track] | None = None,
    field_names: list[str] | str | None = None,
) -> list[Track]:
    """Return tracks that are missing specified metadata fields.

    Args:
        tracks: Optional list of Track objects. If None, retrieves the full
            library from `database.repositories`.
        field_names: Field or list of fields to check (e.g., 'genre', 'primary_artist').
            If None, evaluates all standard metadata fields.

    Returns:
        List of Track objects missing at least one of the specified fields.
    """
    if tracks is not None:
        _validate_tracks_input(tracks)
        tracks_to_check = tracks
    else:
        tracks_to_check = repositories.list_tracks()

    if field_names is None:
        target_fields = list(EVALUATED_METADATA_FIELDS)
    elif isinstance(field_names, str):
        target_fields = [field_names]
    else:
        target_fields = list(field_names)

    missing_tracks: list[Track] = []

    for track in tracks_to_check:
        is_missing = False
        for f_name in target_fields:
            if f_name == "primary_artist":
                val = getattr(track, "primary_artist", None) or getattr(track, "artist", None)
                if not _is_populated_scalar(val):
                    is_missing = True
                    break
            elif f_name == "composer":
                if not _is_populated_scalar(track.composer):
                    is_missing = True
                    break
            elif f_name == "release_year":
                if not _is_populated_scalar(track.release_year):
                    is_missing = True
                    break
            elif f_name == "era_decade":
                if not _is_populated_scalar(track.era_decade):
                    is_missing = True
                    break
            elif f_name == "language":
                if not _is_populated_scalar(track.language):
                    is_missing = True
                    break
            elif f_name == "genre":
                if not _is_populated_scalar(track.genre):
                    is_missing = True
                    break
            elif f_name == "moods":
                if not _is_populated_list(track.moods):
                    is_missing = True
                    break
            elif f_name == "actors_featured":
                if not _is_populated_list(track.actors_featured):
                    is_missing = True
                    break
            elif f_name == "duration_seconds":
                if track.duration_seconds is None:
                    is_missing = True
                    break

        if is_missing:
            missing_tracks.append(track)

    return missing_tracks
