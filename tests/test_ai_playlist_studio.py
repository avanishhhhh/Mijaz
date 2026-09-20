"""
tests/test_ai_playlist_studio.py

Unit and integration test suite for AI Natural Language Playlist Studio ("Ask PMIS").
Verifies Phase 1 functionality:
- Natural language query understanding & curation
- Smart runtime budgeting (duration accumulation)
- AI Radio DJ storytelling & track cultural anecdotes
- Direct SQLite playlist persistence
"""

import os
import sys
import tempfile
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
from database.database import initialize_database
from database.models import Track
import database.repositories as repositories
import intelligence.ai_dj as ai_dj


@pytest.fixture
def clean_db():
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db_path = os.path.join(tmp_dir, "test_studio.db")
        with patch.object(config, "SQLITE_DB_PATH", test_db_path):
            initialize_database()
            # Seed 5 sample tracks with real durations
            now = datetime.now(timezone.utc)
            tracks = [
                Track(
                    track_id=0,
                    youtube_video_id="vid_rahman_1",
                    clean_title="Chaiyya Chaiyya",
                    youtube_url="https://youtube.com/watch?v=vid_rahman_1",
                    created_at=now,
                    updated_at=now,
                    primary_artist="Sukhwinder Singh",
                    composer="A.R. Rahman",
                    album="Dil Se",
                    release_year=1998,
                    era_decade="1990s",
                    genre="Soundtrack",
                    moods=["Energetic", "Dance"],
                    duration_seconds=410,  # ~6.8 mins
                ),
                Track(
                    track_id=0,
                    youtube_video_id="vid_rahman_2",
                    clean_title="Dil Se Re",
                    youtube_url="https://youtube.com/watch?v=vid_rahman_2",
                    created_at=now,
                    updated_at=now,
                    primary_artist="A.R. Rahman",
                    composer="A.R. Rahman",
                    album="Dil Se",
                    release_year=1998,
                    era_decade="1990s",
                    genre="Soundtrack",
                    moods=["Soulful", "Passionate"],
                    duration_seconds=390,  # ~6.5 mins
                ),
                Track(
                    track_id=0,
                    youtube_video_id="vid_sel_1",
                    clean_title="Zinda",
                    youtube_url="https://youtube.com/watch?v=vid_sel_1",
                    created_at=now,
                    updated_at=now,
                    primary_artist="Siddharth Mahadevan",
                    composer="Shankar-Ehsaan-Loy",
                    album="Bhaag Milkha Bhaag",
                    release_year=2013,
                    era_decade="2010s",
                    genre="Soundtrack",
                    moods=["Inspirational", "Energetic"],
                    duration_seconds=211,  # ~3.5 mins
                ),
                Track(
                    track_id=0,
                    youtube_video_id="vid_mithoon_1",
                    clean_title="Chak Lein De",
                    youtube_url="https://youtube.com/watch?v=vid_mithoon_1",
                    created_at=now,
                    updated_at=now,
                    primary_artist="Kailash Kher",
                    composer="Mithoon",
                    album="Chandni Chowk To China",
                    release_year=2008,
                    era_decade="2000s",
                    genre="Soundtrack",
                    moods=["Inspirational", "Energetic"],
                    duration_seconds=260,  # ~4.3 mins
                ),
            ]
            for t in tracks:
                repositories.create_track(t)

            yield test_db_path


def test_ai_dj_curation_runtime_budgeting(clean_db):
    """Verify AI DJ limits track selections according to target runtime."""
    sample_tracks = repositories.list_tracks()
    assert len(sample_tracks) >= 3

    from intelligence.retrieval import RetrievalCandidate
    mock_candidates = [
        RetrievalCandidate(
            track=t,
            similarity_score=0.95 - (idx * 0.05),
            from_metadata=True,
            from_vector=True,
        )
        for idx, t in enumerate(sample_tracks)
    ]

    with patch("intelligence.ai_dj.retrieve", return_value=mock_candidates):
        # Target 10 minutes (~600 seconds)
        # sample_tracks[0] is 410s, sample_tracks[1] is 390s -> 410+390 = 800s >= 600s
        res = ai_dj.curate_studio_playlist("energetic songs by A.R. Rahman", target_duration_minutes=10)

    assert res is not None
    assert len(res.tracks) >= 1
    assert res.total_duration_seconds > 0
    assert "A.R. Rahman" in res.query


def test_ai_dj_storytelling_and_anecdotes(clean_db):
    """Verify AI DJ produces structured monologue intro and track anecdotes."""
    sample_tracks = repositories.list_tracks()
    assert len(sample_tracks) >= 2

    from intelligence.retrieval import RetrievalCandidate
    mock_candidates = [
        RetrievalCandidate(
            track=t,
            similarity_score=0.90,
            from_metadata=True,
            from_vector=False,
        )
        for t in sample_tracks
    ]

    with patch("intelligence.ai_dj.retrieve", return_value=mock_candidates):
        res = ai_dj.curate_studio_playlist("high energy gym workout", target_duration_minutes=30)

    assert res.suggested_title != ""
    assert res.dj_intro != ""
    assert len(res.tracks) > 0

    # Verify every track has an anecdote and match reason
    for item in res.tracks:
        assert item.anecdote != ""
        assert item.match_reason != ""
        assert item.track.clean_title != ""


def test_one_click_playlist_persistence(clean_db):
    """Verify saving a curated playlist stores it in SQLite with all track mappings."""
    all_tracks = repositories.list_tracks()
    assert len(all_tracks) >= 3

    saved_pl = ai_dj.save_curated_playlist(
        name="Rahman Workout Energy",
        description="High intensity gym session",
        tracks=all_tracks[:3],
    )

    assert saved_pl.playlist_id > 0
    assert saved_pl.playlist_name == "Rahman Workout Energy"
    assert saved_pl.youtube_playlist_id.startswith("PMIS_AI_")

    # Verify playlist tracks in database
    pl_tracks = repositories.get_playlist_tracks(saved_pl.playlist_id)
    assert len(pl_tracks) == 3
    assert pl_tracks[0].clean_title == all_tracks[0].clean_title
    assert pl_tracks[1].clean_title == all_tracks[1].clean_title
    assert pl_tracks[2].clean_title == all_tracks[2].clean_title


def test_ai_dj_similarity_threshold_unlimited_results(clean_db):
    """Verify AI DJ returns all 60+ candidates that meet the similarity score threshold (no 20 limit)."""
    from intelligence.retrieval import RetrievalCandidate
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    # Create 60 high similarity candidates (score 0.75 - 0.95) and 10 low similarity candidates (score 0.15)
    high_sim_candidates = [
        RetrievalCandidate(
            track=Track(
                track_id=100 + i,
                youtube_video_id=f"high_vid_{i:03d}",
                clean_title=f"Rahman Song {i:03d}",
                youtube_url=f"https://youtube.com/watch?v=high_vid_{i:03d}",
                created_at=now,
                updated_at=now,
                primary_artist="A.R. Rahman",
                genre="Soundtrack",
                moods=["Soulful"],
                duration_seconds=200,
            ),
            similarity_score=0.85,
            from_metadata=True,
            from_vector=True,
        )
        for i in range(60)
    ]

    low_sim_candidates = [
        RetrievalCandidate(
            track=Track(
                track_id=200 + i,
                youtube_video_id=f"low_vid_{i:03d}",
                clean_title=f"Unrelated Song {i:03d}",
                youtube_url=f"https://youtube.com/watch?v=low_vid_{i:03d}",
                created_at=now,
                updated_at=now,
                primary_artist="Random Artist",
                genre="Metal",
                moods=["Aggressive"],
                duration_seconds=200,
            ),
            similarity_score=0.10,
            from_metadata=False,
            from_vector=True,
        )
        for i in range(10)
    ]

    all_mock_candidates = high_sim_candidates + low_sim_candidates

    with patch("intelligence.ai_dj.retrieve", return_value=all_mock_candidates):
        # Flexible runtime / No duration limit
        res = ai_dj.curate_studio_playlist("A.R. Rahman soulful masterpieces", target_duration_minutes=None)

    assert res is not None
    # All 60 high similarity tracks must be returned (not capped at 20!)
    assert len(res.tracks) == 60, f"Expected 60 tracks returned, got {len(res.tracks)}"
    # All returned tracks must have valid score >= 0.35
    for item in res.tracks:
        assert item.score >= 0.35, f"Expected score >= 0.35, got {item.score}"
        assert item.track.primary_artist == "A.R. Rahman"
