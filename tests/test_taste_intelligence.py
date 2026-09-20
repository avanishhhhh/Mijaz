"""
tests/test_taste_intelligence.py

Unit test suite for Taste Intelligence Engine:
- DNA Confidence calculations
- Taste Fingerprint dimensions and interpretations
- Musical Center of Gravity detection
- Most "You" songs ranking
- Taste Contradictions & Hidden Preferences
- Playlist Overlap & Uniqueness Matrix
- Playlist vs. Library DNA multipliers
- Long-tail structure analysis
"""

import os
import sys
import tempfile
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
from analytics.taste_intelligence import (
    calculate_center_of_gravity,
    calculate_dna_confidence,
    calculate_long_tail,
    calculate_playlist_overlap_matrix,
    calculate_taste_boundary,
    calculate_taste_fingerprint,
    compare_playlist_vs_library,
    find_hidden_preferences,
    find_most_you_songs,
    find_taste_contradictions,
)
from database.database import initialize_database
from database.models import Playlist, PlaylistTrack, Track
import database.repositories as repositories


@pytest.fixture
def sample_library():
    now = datetime.now(timezone.utc)
    tracks = [
        Track(
            track_id=1,
            youtube_video_id="v1",
            clean_title="Song A",
            youtube_url="...",
            primary_artist="Sukhwinder Singh",
            composer="A.R. Rahman",
            release_year=1998,
            era_decade="1990s",
            language="Hindi",
            genre="Soundtrack",
            moods=["Energetic", "Workout"],
            created_at=now,
            updated_at=now,
            duration_seconds=240,
        ),
        Track(
            track_id=2,
            youtube_video_id="v2",
            clean_title="Song B",
            youtube_url="...",
            primary_artist="Sukhwinder Singh",
            composer="A.R. Rahman",
            release_year=1998,
            era_decade="1990s",
            language="Hindi",
            genre="Soundtrack",
            moods=["Energetic"],
            created_at=now,
            updated_at=now,
            duration_seconds=220,
        ),
        Track(
            track_id=3,
            youtube_video_id="v3",
            clean_title="Song C",
            youtube_url="...",
            primary_artist="Shankar Mahadevan",
            composer="Shankar-Ehsaan-Loy",
            release_year=2013,
            era_decade="2010s",
            language="Hindi",
            genre="Soundtrack",
            moods=["Inspirational"],
            created_at=now,
            updated_at=now,
            duration_seconds=210,
        ),
        Track(
            track_id=4,
            youtube_video_id="v4",
            clean_title="Song D",
            youtube_url="...",
            primary_artist="Lucky Ali",
            composer="Mithoon",
            release_year=2006,
            era_decade="2000s",
            language="Hindi",
            genre="Soulful",
            moods=["Soulful", "Acoustic"],
            created_at=now,
            updated_at=now,
            duration_seconds=300,
        ),
    ]
    return tracks


def test_dna_confidence(sample_library):
    """Verify DNA confidence computes high score when fields are enriched."""
    conf = calculate_dna_confidence(sample_library)
    assert conf["overall"] >= 90
    assert conf["artist"] == 100
    assert conf["year"] == 100
    assert conf["genre"] == 100


def test_taste_fingerprint(sample_library):
    """Verify taste fingerprint returns normalized scores and interpretation."""
    fp = calculate_taste_fingerprint(sample_library)
    assert 0 <= fp["energy"] <= 100
    assert 0 <= fp["nostalgia"] <= 100
    assert 0 <= fp["artist_loyalty"] <= 100
    assert len(fp["interpretation"]) > 10


def test_center_of_gravity(sample_library):
    """Verify center of gravity identifies the dominant core tuple."""
    cog = calculate_center_of_gravity(sample_library)
    assert "A.R. Rahman" in cog["core_label"] or "1990s" in cog["core_label"]
    assert cog["matching_pct"] > 0


def test_most_you_songs(sample_library):
    """Verify top anchor songs are ranked with high match percentages."""
    anchors = find_most_you_songs(sample_library, top_n=2)
    assert len(anchors) == 2
    track, match_p = anchors[0]
    assert match_p >= 85
    assert isinstance(track, Track)


def test_contradictions_and_hidden_preferences(sample_library):
    """Verify paradox detection and hidden multi-attribute tuples."""
    contra = find_taste_contradictions(sample_library)
    assert len(contra["headline"]) > 0
    assert len(contra["explanation"]) > 0

    hidden = find_hidden_preferences(sample_library)
    assert "A.R. Rahman" in hidden["signature"] or "Sukhwinder" in hidden["signature"]


def test_taste_boundary(sample_library):
    """Verify boundary detects missing Western styles."""
    b = calculate_taste_boundary(sample_library)
    assert len(b["you_love"]) > 0
    assert any("Western" in r or "Trap" in r for r in b["rarely_cross"])


def test_playlist_overlap_matrix():
    """Verify playlist overlap matrix calculates pairwise intersections."""
    with tempfile.TemporaryDirectory() as tmp:
        db_p = os.path.join(tmp, "overlap.db")
        with patch.object(config, "SQLITE_DB_PATH", db_p):
            initialize_database()
            now = datetime.now(timezone.utc)

            t1 = repositories.create_track(Track(track_id=0, youtube_video_id="v1", clean_title="T1", youtube_url="...", created_at=now, updated_at=now))
            t2 = repositories.create_track(Track(track_id=0, youtube_video_id="v2", clean_title="T2", youtube_url="...", created_at=now, updated_at=now))
            t3 = repositories.create_track(Track(track_id=0, youtube_video_id="v3", clean_title="T3", youtube_url="...", created_at=now, updated_at=now))

            pl1 = repositories.create_playlist(Playlist(playlist_id=0, youtube_playlist_id="P1", playlist_name="Workout", description="...", imported_at=now, updated_at=now))
            pl2 = repositories.create_playlist(Playlist(playlist_id=0, youtube_playlist_id="P2", playlist_name="Road Trip", description="...", imported_at=now, updated_at=now))

            # pl1 has t1, t2; pl2 has t2, t3 (t2 is shared)
            repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=t1.track_id, position=0, added_at=now))
            repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=t2.track_id, position=1, added_at=now))

            repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=t2.track_id, position=0, added_at=now))
            repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=t3.track_id, position=1, added_at=now))

            res = calculate_playlist_overlap_matrix([pl1, pl2])
            assert len(res["pairs"]) == 1
            pair = res["pairs"][0]
            assert pair["shared_count"] == 1
            assert pair["overlap_pct"] == 50  # 1 shared out of 2 = 50%

            u1 = res["uniqueness"][pl1.playlist_id]
            assert u1["unique_count"] == 1
            assert u1["uniqueness_pct"] == 50
