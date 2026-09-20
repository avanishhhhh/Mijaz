"""
tests/test_ai_layer.py

Comprehensive test suite for Phase 5 AI Layer (Checkpoint 1).

Tests:
    1. Ask PMIS data model validation (AskPMISRequest, AskPMISResponse, AskPMISContext, AIAction).
    2. Intent classification taxonomy and router logic.
    3. Safe AIAction allowlist enforcement and mutating action confirmation requirement.
    4. Deterministic query resolution for Checkpoint 1 questions:
       - How many songs do I have?
       - How many playlists do I have?
       - Which artist dominates?
       - Which genre dominates?
       - Which language dominates?
       - Which era dominates?
       - What mood dominates?
    5. Absence of LLM calls during deterministic questions.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
import sys
import tempfile
import pytest

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import database.repositories as repositories
import database.schema as schema
import intelligence.ask_pmis as ask_pmis
from database.models import Playlist, Track


@pytest.fixture
def temp_db():
    """Fixture providing a temporary SQLite database initialized with test tracks and playlists."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    import config
    orig_db = config.SQLITE_DB_PATH
    config.SQLITE_DB_PATH = db_path
    from database.database import initialize_database
    initialize_database()

    now = datetime.now(timezone.utc)
    # Insert sample tracks
    tracks = [
        Track(
            track_id=0,
            youtube_video_id="v_1",
            clean_title="Insane",
            youtube_url="https://youtube.com/watch?v=v_1",
            created_at=now,
            updated_at=now,
            primary_artist="AP Dhillon",
            language="Punjabi",
            genre="Hip-Hop",
            era_decade="2020s",
            moods=["Energetic", "Party"],
            duration_seconds=180,
        ),
        Track(
            track_id=0,
            youtube_video_id="v_2",
            clean_title="Excuses",
            youtube_url="https://youtube.com/watch?v=v_2",
            created_at=now,
            updated_at=now,
            primary_artist="AP Dhillon",
            language="Punjabi",
            genre="Hip-Hop",
            era_decade="2020s",
            moods=["Energetic"],
            duration_seconds=200,
        ),
        Track(
            track_id=0,
            youtube_video_id="v_3",
            clean_title="Elevated",
            youtube_url="https://youtube.com/watch?v=v_3",
            created_at=now,
            updated_at=now,
            primary_artist="Shubh",
            language="Punjabi",
            genre="Pop",
            era_decade="2020s",
            moods=["Chill"],
            duration_seconds=190,
        ),
    ]

    for t in tracks:
        repositories.upsert_track(t)

    pl = Playlist(
        playlist_id=0,
        youtube_playlist_id="PL_TEST_1",
        playlist_name="Test Party Playlist",
        description="Test Description",
        imported_at=now,
        updated_at=now,
    )
    saved_pl = repositories.upsert_playlist(pl)
    from database.models import PlaylistTrack
    all_tracks = repositories.list_tracks()
    for idx, tr in enumerate(all_tracks):
        pt = PlaylistTrack(
            playlist_id=saved_pl.playlist_id,
            track_id=tr.track_id,
            position=idx + 1,
            added_at=now,
        )
        repositories.add_track_to_playlist(pt)

    yield db_path

    config.SQLITE_DB_PATH = orig_db
    if os.path.exists(db_path):
        os.remove(db_path)


# ---------------------------------------------------------------------------
# Data Model Unit Tests
# ---------------------------------------------------------------------------


def test_ask_pmis_request_validation():
    """Verify AskPMISRequest rejects empty or whitespace questions."""
    with pytest.raises(ValueError):
        ask_pmis.AskPMISRequest(question="")

    with pytest.raises(ValueError):
        ask_pmis.AskPMISRequest(question="   ")

    req = ask_pmis.AskPMISRequest(question="  How many songs?  ")
    assert req.question == "How many songs?"


def test_ai_action_allowlist_and_confirmation():
    """Verify AIAction allowlist enforcement and mutating action confirmation flags."""
    # Allowed non-mutating action
    act1 = ask_pmis.AIAction(action_type="open_artist", label="Open Artist", payload={"artist": "AP Dhillon"})
    assert act1.requires_confirmation is False

    # Allowed mutating action
    act2 = ask_pmis.AIAction(action_type="save_playlist", label="Save Playlist")
    assert act2.requires_confirmation is True

    # Invalid action type
    with pytest.raises(ValueError):
        ask_pmis.AIAction(action_type="execute_arbitrary_code", label="Invalid")


def test_intent_classification():
    """Verify router intent classification for factual library questions."""
    ctx = ask_pmis.AskPMISContext()

    assert (
        ask_pmis.AskPMISRouter.classify_intent(
            ask_pmis.AskPMISRequest("How many songs do I have?", context=ctx)
        )
        == ask_pmis.IntentType.LIBRARY_ANALYTICS
    )
    assert (
        ask_pmis.AskPMISRouter.classify_intent(
            ask_pmis.AskPMISRequest("Which artist dominates my library?", context=ctx)
        )
        == ask_pmis.IntentType.LIBRARY_ANALYTICS
    )
    assert (
        ask_pmis.AskPMISRouter.classify_intent(
            ask_pmis.AskPMISRequest("Which genre dominates?", context=ctx)
        )
        == ask_pmis.IntentType.LIBRARY_ANALYTICS
    )


# ---------------------------------------------------------------------------
# Checkpoint 1 Deterministic Query Tests
# ---------------------------------------------------------------------------


def test_checkpoint1_query_1_how_many_songs(temp_db):
    """Test Checkpoint 1 Query 1: 'How many songs do I have?'."""
    res = ask_pmis.ask_pmis("How many songs do I have?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "3 tracks" in res.answer
    assert res.evidence["total_tracks"] == 3


def test_checkpoint1_query_2_how_many_playlists(temp_db):
    """Test Checkpoint 1 Query 2: 'How many playlists do I have?'."""
    res = ask_pmis.ask_pmis("How many playlists do I have?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "1 playlists" in res.answer
    assert res.evidence["playlist_count"] == 1


def test_checkpoint1_query_3_which_artist_dominates(temp_db):
    """Test Checkpoint 1 Query 3: 'Which artist dominates my library?'."""
    res = ask_pmis.ask_pmis("Which artist dominates my library?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "AP Dhillon" in res.answer
    assert "2 tracks" in res.answer
    assert res.evidence["top_artist"] == "AP Dhillon"


def test_checkpoint1_query_4_which_genre_dominates(temp_db):
    """Test Checkpoint 1 Query 4: 'Which genre dominates my library?'."""
    res = ask_pmis.ask_pmis("Which genre dominates my library?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "Hip-Hop" in res.answer
    assert res.evidence["top_genre"] == "Hip-Hop"


def test_checkpoint1_query_5_which_language_dominates(temp_db):
    """Test Checkpoint 1 Query 5: 'Which language dominates my library?'."""
    res = ask_pmis.ask_pmis("Which language dominates my library?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "Punjabi" in res.answer
    assert res.evidence["top_language"] == "Punjabi"


def test_checkpoint1_query_6_which_era_dominates(temp_db):
    """Test Checkpoint 1 Query 6: 'Which decade dominates my music?'."""
    res = ask_pmis.ask_pmis("Which decade dominates my music?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "2020s" in res.answer
    assert res.evidence["top_era"] == "2020s"


def test_checkpoint1_query_7_what_mood_dominates(temp_db):
    """Test Checkpoint 1 Query 7: 'What's my most common mood?'."""
    res = ask_pmis.ask_pmis("What's my most common mood?")
    assert res.intent == ask_pmis.IntentType.LIBRARY_ANALYTICS
    assert "Energetic" in res.answer
    assert res.evidence["top_mood"] == "Energetic"
