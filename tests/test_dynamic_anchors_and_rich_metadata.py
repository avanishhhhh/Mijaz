"""
tests/test_dynamic_anchors_and_rich_metadata.py

Unit tests for:
1. Dynamic multi-anchor extraction (extract_track_anchors)
2. Rich metadata fields (album, sub_genres, lyricist, moods, composer, actors_featured)
3. Schema persistence and repository round-trip
4. Graceful handling when anchors are missing (1, 2, or 3 anchors)
"""

import os
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
import config
from database.database import initialize_database
import database.repositories as repositories
from database.models import Track
from pipeline.enricher import (
    ExtractedTrackAnchors,
    extract_track_anchors,
    clean_youtube_metadata,
    canonicalize_genre,
    EnrichedTrack,
)


@contextmanager
def setup_test_db():
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_rich_metadata.db")
        config.SQLITE_DB_PATH = test_db
        initialize_database()
        try:
            yield
        finally:
            config.SQLITE_DB_PATH = orig_path


def test_fast_path_western_anchor_extraction():
    """Western title 'Artist - Title' takes the deterministic fast-path without AI overhead."""
    anchors = extract_track_anchors("Coldplay - Yellow", "ColdplayVEVO")
    assert anchors.title == "Yellow"
    assert anchors.artists == ["Coldplay"]
    assert anchors.album_or_film is None
    assert anchors.track_type == "original"


def test_ai_multi_anchor_extraction_mocked():
    """Complex Bollywood video title correctly extracts song, movie, singer, composer, and actors."""
    mock_resp = {
        "title": "Chaiyya Chaiyya",
        "album_or_film": "Dil Se",
        "artists": ["Sukhwinder Singh"],
        "composer": "A. R. Rahman",
        "actors": ["Shah Rukh Khan", "Malaika Arora"],
        "track_type": "original",
    }
    with patch("pipeline.enricher.openai_client.generate_structured_response", return_value=mock_resp):
        raw_title = "Chaiyya Chaiyya - Lyrical Video | Dil Se | Sukhwinder Singh | A R Rahman | Ishtar Music"
        anchors = extract_track_anchors(raw_title, "Ishtar Music")

        assert anchors.title == "Chaiyya Chaiyya"
        assert anchors.album_or_film == "Dil Se"
        assert anchors.artists == ["Sukhwinder Singh"]
        assert anchors.composer == "A. R. Rahman"
        assert "Shah Rukh Khan" in anchors.actors


def test_missing_anchors_graceful_degradation():
    """If movie or composer or artist is missing, parser degrades cleanly without failing."""
    mock_resp = {
        "title": "Midnight City",
        "album_or_film": None,
        "artists": ["M83"],
        "composer": None,
        "actors": [],
        "track_type": "original",
    }
    with patch("pipeline.enricher.openai_client.generate_structured_response", return_value=mock_resp):
        raw_title = "M83 - Midnight City (Official Video)"
        anchors = extract_track_anchors(raw_title, "M83")

        assert anchors.title == "Midnight City"
        assert anchors.album_or_film is None
        assert anchors.artists == ["M83"]
        assert anchors.composer is None


def test_database_persistence_of_10_plus_fields():
    """Verify tracks table stores and retrieves album, sub_genres, lyricist, and rich cultural fields."""
    with setup_test_db():
        now = datetime.now(timezone.utc)
        track = Track(
            track_id=None,
            youtube_video_id="test_vid_10",
            clean_title="Chaiyya Chaiyya",
            youtube_url="https://youtube.com/watch?v=test_vid_10",
            primary_artist="Sukhwinder Singh, Sapna Awasthi",
            composer="A. R. Rahman",
            release_year=1998,
            era_decade="1990s",
            language="Hindi",
            genre="Soundtrack",
            sub_genres=["Folk-Fusion", "Dance"],
            moods=["Energetic", "Celebratory", "Spiritual"],
            actors_featured=["Shah Rukh Khan", "Malaika Arora"],
            album="Dil Se",
            lyricist="Gulzar",
            duration_seconds=398,
            created_at=now,
            updated_at=now,
        )

        saved = repositories.create_track(track)
        assert saved.track_id is not None
        assert saved.album == "Dil Se"
        assert saved.sub_genres == ["Folk-Fusion", "Dance"]
        assert saved.lyricist == "Gulzar"

        retrieved = repositories.get_track_by_id(saved.track_id)
        assert retrieved is not None
        assert retrieved.clean_title == "Chaiyya Chaiyya"
        assert retrieved.album == "Dil Se"
        assert retrieved.sub_genres == ["Folk-Fusion", "Dance"]
        assert retrieved.lyricist == "Gulzar"
        assert retrieved.composer == "A. R. Rahman"
        assert retrieved.genre == "Soundtrack"
        assert "Shah Rukh Khan" in retrieved.actors_featured

        # Test update_track round-trip
        updated = repositories.update_track(
            Track(
                track_id=saved.track_id,
                youtube_video_id=saved.youtube_video_id,
                clean_title="Chaiyya Chaiyya (Remastered)",
                youtube_url=saved.youtube_url,
                created_at=saved.created_at,
                updated_at=datetime.now(timezone.utc),
                primary_artist=saved.primary_artist,
                composer=saved.composer,
                release_year=saved.release_year,
                era_decade=saved.era_decade,
                language=saved.language,
                genre="Folk-Fusion",
                sub_genres=["Sufi", "Qawwali"],
                moods=saved.moods,
                actors_featured=saved.actors_featured,
                album="Dil Se (Special Edition)",
                lyricist="Gulzar",
                duration_seconds=saved.duration_seconds,
            )
        )
        assert updated.clean_title == "Chaiyya Chaiyya (Remastered)"
        assert updated.album == "Dil Se (Special Edition)"
        assert updated.sub_genres == ["Sufi", "Qawwali"]
        assert updated.genre == "Folk-Fusion"


def test_canonicalize_genre_preserves_specific_musical_styles():
    """Verify specific musical genres are preserved rather than collapsed to generic labels."""
    assert canonicalize_genre("sufi") == "Sufi"
    assert canonicalize_genre("qawwali") == "Qawwali"
    assert canonicalize_genre("folk-fusion") == "Folk-Fusion"
    assert canonicalize_genre("lofi") == "Lofi"
    assert canonicalize_genre("soundtrack") == "Soundtrack"
    assert canonicalize_genre("punjabi pop") == "Punjabi Pop"
    assert canonicalize_genre("dance") == "Electronic"
