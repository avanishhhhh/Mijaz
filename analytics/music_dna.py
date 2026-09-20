"""
analytics/music_dna.py

Music DNA analytics and library clustering module for the Personal Music
Intelligence System (PMIS).

This module analyzes the user's music library and produces a deterministic,
immutable "Music DNA" profile (`MusicDNAProfile`) containing high-level library
summaries and discovered clusters (`MusicDNACluster`).

Architectural boundary:
    * Reads tracks directly or via `database.repositories`.
    * Performs deterministic feature vectorization and scikit-learn KMeans clustering.
    * Returns typed, immutable dataclasses.
    * Does NOT call OpenAI, YouTube, ChromaDB, or raw SQL.
    * Does NOT perform recommendation, ranking, or queue generation.
    * Does NOT contain UI code or persist clustering results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import numpy as np
from sklearn.cluster import KMeans
from sklearn.feature_extraction import DictVectorizer

import config
import database.repositories as repositories
from database.models import Track
from logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MusicDNACluster:
    """Represents a single discovered cluster in the Music DNA profile.

    Attributes:
        cluster_id: Deterministic integer ID for the cluster (0-indexed).
        label: Human-readable summary label generated from dominant metadata.
        track_ids: List of internal Track IDs belonging to this cluster.
        track_count: Number of tracks assigned to this cluster.
        percentage: Percentage of total analyzed library represented by this cluster.
        dominant_genres: Top dominant genres within this cluster.
        dominant_languages: Top dominant languages within this cluster.
        dominant_eras: Top dominant eras/decades within this cluster.
        dominant_moods: Top dominant moods within this cluster.
        dominant_artists: Top dominant artists within this cluster.
    """

    cluster_id: int
    label: str
    track_ids: list[int]
    track_count: int
    percentage: float
    dominant_genres: list[str] = field(default_factory=list)
    dominant_languages: list[str] = field(default_factory=list)
    dominant_eras: list[str] = field(default_factory=list)
    dominant_moods: list[str] = field(default_factory=list)
    dominant_artists: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict representation of this cluster."""
        return {
            "cluster_id": self.cluster_id,
            "label": self.label,
            "track_ids": list(self.track_ids),
            "track_count": self.track_count,
            "percentage": self.percentage,
            "dominant_genres": list(self.dominant_genres),
            "dominant_languages": list(self.dominant_languages),
            "dominant_eras": list(self.dominant_eras),
            "dominant_moods": list(self.dominant_moods),
            "dominant_artists": list(self.dominant_artists),
        }


@dataclass(frozen=True)
class MusicDNAProfile:
    """Aggregated Music DNA analysis profile for a library of tracks.

    Attributes:
        total_tracks: Total number of tracks analyzed.
        cluster_count: Number of computed clusters (0 if clustering not available).
        clustering_available: True if library satisfied criteria and clustering ran.
        clustering_reason: Explanation if clustering was not available.
        clusters: List of discovered MusicDNACluster objects.
        dominant_genres: Top dominant genres across the entire library.
        dominant_languages: Top dominant languages across the entire library.
        dominant_eras: Top dominant eras/decades across the entire library.
        dominant_moods: Top dominant moods across the entire library.
    """

    total_tracks: int
    cluster_count: int
    clustering_available: bool
    clustering_reason: str | None = None
    clusters: list[MusicDNACluster] = field(default_factory=list)
    dominant_genres: list[str] = field(default_factory=list)
    dominant_languages: list[str] = field(default_factory=list)
    dominant_eras: list[str] = field(default_factory=list)
    dominant_moods: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict representation of this Music DNA profile."""
        return {
            "total_tracks": self.total_tracks,
            "cluster_count": self.cluster_count,
            "clustering_available": self.clustering_available,
            "clustering_reason": self.clustering_reason,
            "clusters": [c.to_dict() for c in self.clusters],
            "dominant_genres": list(self.dominant_genres),
            "dominant_languages": list(self.dominant_languages),
            "dominant_eras": list(self.dominant_eras),
            "dominant_moods": list(self.dominant_moods),
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _extract_dominant_values(
    items: list[str | None],
    top_n: int,
) -> list[str]:
    """Extract top N dominant string values sorted by frequency desc, then label asc.

    Filters out None, empty, whitespace-only strings, and 'unknown' (case-insensitive).
    Preserves clean original casing while normalizing keys for counting.
    """
    counts: dict[str, int] = {}
    display_names: dict[str, str] = {}

    for item in items:
        if item is None:
            continue
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key == "unknown":
            continue

        counts[key] = counts.get(key, 0) + 1
        if key not in display_names:
            display_names[key] = cleaned

    if not counts:
        return []

    # Sort by frequency descending (-counts[k]), then key ascending (k) for deterministic tie-breaking
    sorted_keys = sorted(counts.keys(), key=lambda k: (-counts[k], k))
    return [display_names[k] for k in sorted_keys[:top_n]]


def _generate_cluster_label(
    cluster_id: int,
    dominant_genres: list[str],
    dominant_languages: list[str],
    dominant_eras: list[str],
    dominant_moods: list[str],
) -> str:
    """Generate a human-readable deterministic label for a cluster from dominant features."""
    parts: list[str] = []
    if dominant_genres:
        parts.append(dominant_genres[0])
    if dominant_languages:
        parts.append(dominant_languages[0])
    if dominant_eras:
        parts.append(dominant_eras[0])
    if dominant_moods and len(parts) < 3:
        if dominant_moods[0] not in parts:
            parts.append(dominant_moods[0])

    if parts:
        unique_parts: list[str] = []
        for p in parts:
            if p not in unique_parts:
                unique_parts.append(p)
        return " • ".join(unique_parts)

    return f"Cluster {cluster_id}"


# ---------------------------------------------------------------------------
# Public Feature Matrix & Clustering Helpers
# ---------------------------------------------------------------------------


def build_feature_matrix(
    tracks: list[Track],
) -> tuple[np.ndarray, list[str]]:
    """Build a deterministic feature matrix from track metadata.

    Categorical and multi-label dimensions (genre, language, era_decade, moods)
    are One-Hot / Multi-Hot encoded using DictVectorizer. Identifier fields
    (track_id, youtube_video_id, clean_title, youtube_url) and high-cardinality
    fields (artist, composer) are intentionally excluded from the core matrix.

    Args:
        tracks: List of Track objects to encode.

    Returns:
        Tuple of (feature_matrix, feature_names) where feature_matrix is a
        2D numpy array of shape (n_tracks, n_features).
    """
    if not tracks:
        return np.empty((0, 0), dtype=float), []

    feature_dicts: list[dict[str, float]] = []

    for track in tracks:
        feat_dict: dict[str, float] = {}

        # Genre
        if track.genre and track.genre.strip():
            g_norm = track.genre.strip().lower()
            if g_norm != "unknown":
                feat_dict[f"genre:{g_norm}"] = 1.0

        # Language
        if track.language and track.language.strip():
            l_norm = track.language.strip().lower()
            if l_norm != "unknown":
                feat_dict[f"language:{l_norm}"] = 1.0

        # Era / Decade
        if track.era_decade and track.era_decade.strip():
            e_norm = track.era_decade.strip().lower()
            if e_norm != "unknown":
                feat_dict[f"era:{e_norm}"] = 1.0

        # Moods (multi-label)
        if track.moods:
            for m in track.moods:
                if m and m.strip():
                    m_norm = m.strip().lower()
                    if m_norm != "unknown":
                        feat_dict[f"mood:{m_norm}"] = 1.0

        feature_dicts.append(feat_dict)

    # Check if there are any non-trivial features across all tracks
    has_any_features = any(len(d) > 0 for d in feature_dicts)
    if not has_any_features:
        return np.empty((len(tracks), 0), dtype=float), []

    vectorizer = DictVectorizer(sparse=False)
    X = vectorizer.fit_transform(feature_dicts)
    feature_names = vectorizer.get_feature_names_out().tolist()

    return X, feature_names


def summarize_clusters(
    tracks: list[Track],
    labels: np.ndarray,
    n_clusters: int,
) -> list[MusicDNACluster]:
    """Summarize cluster assignments into structured MusicDNACluster objects.

    Args:
        tracks: List of Track objects analyzed.
        labels: 1D numpy array of cluster indices assigned to tracks.
        n_clusters: Number of clusters computed.

    Returns:
        List of MusicDNACluster objects ordered deterministically by size desc.
    """
    total_tracks = len(tracks)
    if total_tracks == 0:
        return []

    raw_clusters: list[dict[str, Any]] = []

    for c in range(n_clusters):
        cluster_tracks = [t for i, t in enumerate(tracks) if labels[i] == c]
        if not cluster_tracks:
            continue

        cluster_track_ids = [t.track_id for t in cluster_tracks]
        track_count = len(cluster_track_ids)
        percentage = (track_count / total_tracks) * 100.0

        dom_genres = _extract_dominant_values([t.genre for t in cluster_tracks], top_n=3)
        dom_langs = _extract_dominant_values([t.language for t in cluster_tracks], top_n=3)
        dom_eras = _extract_dominant_values([t.era_decade for t in cluster_tracks], top_n=3)

        flat_moods = [m for t in cluster_tracks for m in t.moods]
        dom_moods = _extract_dominant_values(flat_moods, top_n=5)

        cluster_artist_names: list[str] = []
        cluster_track_ids_list = [t.track_id for t in cluster_tracks if hasattr(t, "track_id") and t.track_id]
        if cluster_track_ids_list:
            cluster_artists_map = repositories.get_artists_for_tracks(cluster_track_ids_list)
            for t in cluster_tracks:
                t_arts = cluster_artists_map.get(getattr(t, "track_id", 0), [])
                if t_arts:
                    cluster_artist_names.extend([a.canonical_name for a in t_arts])
                elif t.primary_artist:
                    from pipeline.enricher import split_artists
                    cluster_artist_names.extend(split_artists(t.primary_artist))
        else:
            from pipeline.enricher import split_artists
            for t in cluster_tracks:
                if t.primary_artist:
                    cluster_artist_names.extend(split_artists(t.primary_artist))

        dom_artists = _extract_dominant_values(cluster_artist_names, top_n=3)


        raw_clusters.append({
            "track_ids": cluster_track_ids,
            "track_count": track_count,
            "percentage": percentage,
            "dominant_genres": dom_genres,
            "dominant_languages": dom_langs,
            "dominant_eras": dom_eras,
            "dominant_moods": dom_moods,
            "dominant_artists": dom_artists,
        })

    # Sort raw clusters deterministically: size desc, top genre, first track ID
    raw_clusters.sort(
        key=lambda item: (
            -item["track_count"],
            item["dominant_genres"][0] if item["dominant_genres"] else "",
            item["track_ids"][0] if item["track_ids"] else 0,
        )
    )

    final_clusters: list[MusicDNACluster] = []
    for idx, item in enumerate(raw_clusters):
        lbl = _generate_cluster_label(
            cluster_id=idx,
            dominant_genres=item["dominant_genres"],
            dominant_languages=item["dominant_languages"],
            dominant_eras=item["dominant_eras"],
            dominant_moods=item["dominant_moods"],
        )
        cluster = MusicDNACluster(
            cluster_id=idx,
            label=lbl,
            track_ids=item["track_ids"],
            track_count=item["track_count"],
            percentage=item["percentage"],
            dominant_genres=item["dominant_genres"],
            dominant_languages=item["dominant_languages"],
            dominant_eras=item["dominant_eras"],
            dominant_moods=item["dominant_moods"],
            dominant_artists=item["dominant_artists"],
        )
        final_clusters.append(cluster)

    return final_clusters


# ---------------------------------------------------------------------------
# Primary Public API
# ---------------------------------------------------------------------------


def analyze_music_dna(
    tracks: list[Track] | None = None,
    n_clusters: int | None = None,
) -> MusicDNAProfile:
    """Analyze the user's music library and produce a deterministic Music DNA profile.

    Args:
        tracks: Optional explicit list of Track objects to analyze. If None,
            retrieves all tracks using database.repositories.list_tracks().
        n_clusters: Optional requested number of clusters. Must be between
            config.MIN_CLUSTERS and config.MAX_CLUSTERS, and <= total tracks.
            Defaults to config.DEFAULT_CLUSTER_COUNT.

    Returns:
        MusicDNAProfile: Immutable profile containing aggregate statistics
        and cluster breakdown.

    Raises:
        ValueError: If n_clusters is invalid (boolean, non-integer, out of range,
            or exceeds total track count).
    """
    logger.info("Starting Music DNA analysis...")

    # 1. Retrieve library from repository layer if tracks not provided
    if tracks is None:
        logger.info("No explicit tracks provided; retrieving library from repository layer.")
        tracks = repositories.list_tracks()

    total_tracks = len(tracks)
    logger.info("Analyzing %d tracks...", total_tracks)

    # Extract overall dominant library metadata
    overall_genres = _extract_dominant_values([t.genre for t in tracks], top_n=5)
    overall_languages = _extract_dominant_values([t.language for t in tracks], top_n=5)
    overall_eras = _extract_dominant_values([t.era_decade for t in tracks], top_n=5)
    overall_flat_moods = [m for t in tracks for m in t.moods]
    overall_moods = _extract_dominant_values(overall_flat_moods, top_n=5)

    # 2. Empty library check
    if total_tracks == 0:
        logger.info("Library is empty. Returning empty MusicDNAProfile.")
        return MusicDNAProfile(
            total_tracks=0,
            cluster_count=0,
            clustering_available=False,
            clustering_reason="empty_library",
            clusters=[],
            dominant_genres=[],
            dominant_languages=[],
            dominant_eras=[],
            dominant_moods=[],
        )

    # 3. Validate n_clusters argument (type and range bounds)
    if n_clusters is not None:
        if isinstance(n_clusters, bool):
            raise ValueError("n_clusters must be an integer, got boolean.")
        if not isinstance(n_clusters, int):
            raise ValueError(
                f"n_clusters must be an integer, got {type(n_clusters).__name__}."
            )

    target_n_clusters = (
        config.DEFAULT_CLUSTER_COUNT if n_clusters is None else n_clusters
    )

    if isinstance(target_n_clusters, bool):
        raise ValueError("n_clusters must be an integer, got boolean.")

    if (
        target_n_clusters < config.MIN_CLUSTERS
        or target_n_clusters > config.MAX_CLUSTERS
    ):
        raise ValueError(
            f"n_clusters ({target_n_clusters}) must be between "
            f"{config.MIN_CLUSTERS} and {config.MAX_CLUSTERS}."
        )

    logger.info("Requested cluster count: %d", target_n_clusters)

    # 4. Minimum track requirement check
    if total_tracks < config.MIN_TRACKS_FOR_CLUSTERING:
        logger.info(
            "Insufficient tracks for clustering (%d < %d). Returning unclustered profile.",
            total_tracks,
            config.MIN_TRACKS_FOR_CLUSTERING,
        )
        return MusicDNAProfile(
            total_tracks=total_tracks,
            cluster_count=0,
            clustering_available=False,
            clustering_reason="insufficient_tracks",
            clusters=[],
            dominant_genres=overall_genres,
            dominant_languages=overall_languages,
            dominant_eras=overall_eras,
            dominant_moods=overall_moods,
        )

    # Validate n_clusters <= total_tracks
    if target_n_clusters > total_tracks:
        raise ValueError(
            f"n_clusters ({target_n_clusters}) cannot exceed total tracks ({total_tracks})."
        )

    # 5. Build feature matrix
    X, feature_names = build_feature_matrix(tracks)

    # Check for missing/empty metadata across the library
    if X.size == 0 or X.shape[1] == 0 or np.sum(X) == 0:
        logger.info(
            "Library lacks usable metadata for clustering. Returning unclustered profile."
        )
        return MusicDNAProfile(
            total_tracks=total_tracks,
            cluster_count=0,
            clustering_available=False,
            clustering_reason="insufficient_metadata",
            clusters=[],
            dominant_genres=overall_genres,
            dominant_languages=overall_languages,
            dominant_eras=overall_eras,
            dominant_moods=overall_moods,
        )

    # 6. Feature matrix validation (Section 25)
    if X.shape[0] != total_tracks:
        raise ValueError(
            f"Feature matrix row count ({X.shape[0]}) does not match total tracks ({total_tracks})."
        )
    if not np.all(np.isfinite(X)):
        raise ValueError("Feature matrix contains non-finite (NaN or Inf) values.")

    logger.info("Feature matrix generated: %d samples, %d features", X.shape[0], X.shape[1])

    # 7. Perform KMeans clustering
    kmeans = KMeans(
        n_clusters=target_n_clusters,
        random_state=config.CLUSTERING_RANDOM_SEED,
        n_init="auto",
    )
    labels = kmeans.fit_predict(X)

    # 8. Summarize clusters
    clusters = summarize_clusters(tracks, labels, target_n_clusters)
    logger.info("Successfully computed %d clusters.", len(clusters))

    return MusicDNAProfile(
        total_tracks=total_tracks,
        cluster_count=len(clusters),
        clustering_available=True,
        clustering_reason=None,
        clusters=clusters,
        dominant_genres=overall_genres,
        dominant_languages=overall_languages,
        dominant_eras=overall_eras,
        dominant_moods=overall_moods,
    )
