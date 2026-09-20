"""
tests/test_library_management.py

Comprehensive unit & integration test suite for PMIS 2.0 Permanent Library Management,
Safe Deletion, and YouTube Safety guarantees.

Verifies:
- Delete Playlist (playlist_only mode): preserves unique and shared tracks.
- Delete Playlist (playlist_and_unused mode): deletes unique tracks, retains shared tracks.
- Delete Playlist (Let me choose mode): deletes selected unique tracks, retains deselected and shared tracks.
- Delete Individual Song: removes track from library, playlist memberships, lyrics, provenance, and index.
- Clear Music Library: clears all library data, preserves schema and configuration.
- YouTube Safety Architectural Rule: confirms 0 YouTube API destructive operations occur.
- Retrieval & Analytics Regression: deleted tracks do not appear in search or analytics.
"""

import os
import sys
import tempfile
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
from database.database import connection_scope, initialize_database
import database.repositories as repositories
from database.models import (
    Artist,
    FieldProvenance,
    Playlist,
    PlaylistTrack,
    Track,
    TrackLyrics,
    TrackSource,
)
from analytics.library_analytics import analyze_library


@pytest.fixture(autouse=True)
def setup_test_database():
    """Fixture providing isolated temporary SQLite database for library management tests."""
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_library_mgmt.db")
        config.SQLITE_DB_PATH = test_db
        initialize_database()
        yield
        config.SQLITE_DB_PATH = orig_path


def _create_sample_track(vid: str, title: str, artist: str = "Test Artist", genre: str = "Pop") -> Track:
    now = datetime.now(timezone.utc)
    return repositories.create_track(
        Track(
            track_id=0,
            youtube_video_id=vid,
            clean_title=title,
            youtube_url=f"https://www.youtube.com/watch?v={vid}",
            created_at=now,
            updated_at=now,
            primary_artist=artist,
            genre=genre,
            duration_seconds=200,
        )
    )


def _create_sample_playlist(yt_id: str, name: str) -> Playlist:
    now = datetime.now(timezone.utc)
    return repositories.create_playlist(
        Playlist(
            playlist_id=0,
            youtube_playlist_id=yt_id,
            playlist_name=name,
            description=f"Description for {name}",
            imported_at=now,
            updated_at=now,
        )
    )


def test_delete_playlist_only_preserves_songs():
    """Verify deleting a playlist in 'playlist_only' mode keeps all songs in My Library."""
    pl1 = _create_sample_playlist("PL_ZMUSIC", "ZMusic")
    pl2 = _create_sample_playlist("PL_FAVS", "Favorites")

    tr1 = _create_sample_track("vid_1", "Unique Song 1")
    tr2 = _create_sample_track("vid_2", "Shared Song 2")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr1.track_id, position=1, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr2.track_id, position=2, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=tr2.track_id, position=1, added_at=now))

    initial_tracks_count = repositories.count_tracks()
    assert initial_tracks_count == 2

    # Delete ZMusic (playlist_only)
    res = repositories.delete_playlist_with_options(pl1.playlist_id, mode="playlist_only")
    assert res["success"] is True
    assert res["deleted_tracks_count"] == 0
    assert res["kept_tracks_count"] == 2

    # Playlist ZMusic deleted
    assert repositories.get_playlist_by_id(pl1.playlist_id) is None
    # Playlist Favorites remains
    assert repositories.get_playlist_by_id(pl2.playlist_id) is not None

    # Both tracks remain in Master Library
    assert repositories.count_tracks() == 2
    assert repositories.get_track_by_id(tr1.track_id) is not None
    assert repositories.get_track_by_id(tr2.track_id) is not None


def test_delete_playlist_and_unused_songs():
    """Verify deleting a playlist in 'playlist_and_unused' mode deletes unique tracks but keeps shared tracks."""
    pl1 = _create_sample_playlist("PL_WORKOUT", "Workout")
    pl2 = _create_sample_playlist("PL_PARTY", "Party")

    tr_unique = _create_sample_track("vid_u1", "Unique Track A")
    tr_shared = _create_sample_track("vid_s1", "Shared Track B")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr_unique.track_id, position=1, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr_shared.track_id, position=2, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=tr_shared.track_id, position=1, added_at=now))

    # Add metadata records for unique track to ensure cascading cleanup
    repositories.set_track_artists(tr_unique.track_id, ["Unique Artist"])
    repositories.upsert_track_lyrics(tr_unique.track_id, "Lrc text", None, "lrclib", "synced")
    repositories.upsert_field_provenance(tr_unique.track_id, "genre", "Pop", "enricher", 0.8)

    # Delete Workout + unused songs
    res = repositories.delete_playlist_with_options(pl1.playlist_id, mode="playlist_and_unused")
    assert res["success"] is True
    assert res["deleted_tracks_count"] == 1
    assert res["kept_tracks_count"] == 1

    # Unique track deleted
    assert repositories.get_track_by_id(tr_unique.track_id) is None
    assert repositories.get_track_lyrics(tr_unique.track_id) is None
    assert repositories.get_all_provenance_for_track(tr_unique.track_id) == []

    # Shared track retained
    assert repositories.get_track_by_id(tr_shared.track_id) is not None
    assert repositories.get_playlist_tracks(pl2.playlist_id)[0].track_id == tr_shared.track_id


def test_delete_playlist_let_me_choose_mode():
    """Verify 'Let me choose' mode deletes selected unique tracks while preserving unselected and shared tracks."""
    pl = _create_sample_playlist("PL_CUSTOM", "Custom Mix")
    pl_other = _create_sample_playlist("PL_OTHER", "Other Mix")

    tr1 = _create_sample_track("vid_c1", "Track 1 Unique")
    tr2 = _create_sample_track("vid_c2", "Track 2 Unique")
    tr3 = _create_sample_track("vid_c3", "Track 3 Shared")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr1.track_id, position=1, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr2.track_id, position=2, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr3.track_id, position=3, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl_other.playlist_id, track_id=tr3.track_id, position=1, added_at=now))

    # User chooses to delete only Track 1
    res = repositories.delete_playlist_with_options(
        pl.playlist_id,
        mode="custom",
        specific_track_ids_to_delete=[tr1.track_id],
    )
    assert res["success"] is True
    assert res["deleted_tracks_count"] == 1
    assert res["kept_tracks_count"] == 2

    # Track 1 deleted
    assert repositories.get_track_by_id(tr1.track_id) is None
    # Track 2 (unselected unique) kept
    assert repositories.get_track_by_id(tr2.track_id) is not None
    # Track 3 (shared) kept
    assert repositories.get_track_by_id(tr3.track_id) is not None


def test_delete_playlist_and_all_songs():
    """Verify deleting a playlist in 'playlist_and_all' mode deletes all tracks including shared ones."""
    pl1 = _create_sample_playlist("PL_ALL_1", "All Test 1")
    pl2 = _create_sample_playlist("PL_ALL_2", "All Test 2")

    tr_unique = _create_sample_track("vid_all_u", "Unique Song All")
    tr_shared = _create_sample_track("vid_all_s", "Shared Song All")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr_unique.track_id, position=1, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr_shared.track_id, position=2, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=tr_shared.track_id, position=1, added_at=now))

    res = repositories.delete_playlist_with_options(pl1.playlist_id, mode="playlist_and_all")
    assert res["success"] is True
    assert res["deleted_tracks_count"] == 2
    assert res["kept_tracks_count"] == 0

    assert repositories.get_playlist_by_id(pl1.playlist_id) is None
    assert repositories.get_track_by_id(tr_unique.track_id) is None
    assert repositories.get_track_by_id(tr_shared.track_id) is None
    assert repositories.get_playlist_tracks(pl2.playlist_id) == []


def test_delete_individual_song():
    """Verify deleting an individual song removes it from all playlists and cleans up all track-specific metadata."""
    pl1 = _create_sample_playlist("PL_S1", "Playlist 1")
    pl2 = _create_sample_playlist("PL_S2", "Playlist 2")

    tr = _create_sample_track("vid_single", "Insane", "AP Dhillon")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl1.playlist_id, track_id=tr.track_id, position=1, added_at=now))
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl2.playlist_id, track_id=tr.track_id, position=1, added_at=now))

    repositories.set_track_artists(tr.track_id, ["AP Dhillon", "Gurinder Gill"])
    repositories.upsert_track_lyrics(tr.track_id, "Plain lyrics", "Synced lyrics", "lrclib", "found")
    repositories.upsert_field_provenance(tr.track_id, "genre", "Punjabi", "enricher", 0.9)
    repositories.add_to_review_queue(tr.track_id, "genre", "Pop", "Punjabi", "source1", "source2", 0.5, 0.9)

    # Confirm parent playlists helper
    parent_pls = repositories.get_playlists_for_track(tr.track_id)
    assert len(parent_pls) == 2

    # Delete single song
    deleted = repositories.delete_single_track(tr.track_id)
    assert deleted is True

    # Check track and metadata cleaned up
    assert repositories.get_track_by_id(tr.track_id) is None
    assert repositories.get_playlist_tracks(pl1.playlist_id) == []
    assert repositories.get_playlist_tracks(pl2.playlist_id) == []
    assert repositories.get_artists_for_track(tr.track_id) == []
    assert repositories.get_track_lyrics(tr.track_id) is None
    assert repositories.get_all_provenance_for_track(tr.track_id) == []


def test_clear_music_library():
    """Verify Clear Music Library removes all library data while preserving schema and configuration."""
    pl = _create_sample_playlist("PL_CLEAR", "Clear Test")
    tr = _create_sample_track("vid_clear", "Track to Clear")

    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr.track_id, position=1, added_at=now))
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "YT_PL_CLEAR")
    repositories.save_sync_state(pl.playlist_id, "2026-08-13T12:00:00", "SYNCED")

    stats = repositories.clear_music_library()
    assert stats.get("tracks", 0) > 0
    assert stats.get("playlists", 0) > 0

    assert repositories.count_tracks() == 0
    assert repositories.count_playlists() == 0

    # Ensure application schema & configuration remain valid
    with connection_scope() as conn:
        row = conn.execute("SELECT COUNT(*) as cnt FROM sqlite_master WHERE type='table'").fetchone()
        assert int(row["cnt"]) > 5

    # Confirm ingestion capability works cleanly post-clear
    new_tr = _create_sample_track("vid_post_clear", "Post Clear Track")
    assert repositories.count_tracks() == 1


def test_youtube_playlist_untouched_and_zero_destructive_api_calls():
    """HARD ARCHITECTURAL RULE TEST: Verify PMIS playlist deletion issues 0 YouTube API calls."""
    pl = _create_sample_playlist("PL_SAFE", "Safe Playlist")
    tr = _create_sample_track("vid_safe", "Safe Track")
    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr.track_id, position=1, added_at=now))
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "YT_PL_UNTOUCHED")

    # Mock any hypothetical YouTube API client methods
    mock_youtube = MagicMock()

    with patch("integrations.youtube_client.build", return_value=mock_youtube):
        # Execute deletion
        res = repositories.delete_playlist_with_options(pl.playlist_id, mode="playlist_only")
        assert res["success"] is True

        # Assert 0 calls were made to mock YouTube client
        assert mock_youtube.playlists().delete.call_count == 0
        assert mock_youtube.videos().delete.call_count == 0
        assert mock_youtube.playlistItems().delete.call_count == 0


def test_retrieval_and_analytics_reflection():
    """Verify deleted tracks are immediately absent from analytics."""
    tr1 = _create_sample_track("vid_an1", "Analytics Track 1", artist="Artist 1", genre="Rock")
    tr2 = _create_sample_track("vid_an2", "Analytics Track 2", artist="Artist 2", genre="Pop")

    analytics1 = analyze_library()
    assert analytics1.total_tracks == 2

    repositories.delete_single_track(tr1.track_id)

    analytics2 = analyze_library()
    assert analytics2.total_tracks == 1
    assert "Rock" not in analytics2.genre_distribution or analytics2.genre_distribution.get("Rock", 0) == 0


def test_delete_playlist_transaction_rollback():
    """Verify transaction rollback leaves all database data unchanged when an operation fails."""
    pl = _create_sample_playlist("yt_rb", "Rollback Playlist")
    tr = _create_sample_track("vid_rb", "Rollback Track")
    now = datetime.now(timezone.utc)
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr.track_id, position=1, added_at=now))

    with patch("database.repositories._delete_tracks_and_dependencies", side_effect=RuntimeError("DB write failure")):
        try:
            repositories.delete_playlist_with_options(pl.playlist_id, mode="playlist_and_unused")
        except RuntimeError:
            pass

    # Verify database state remained unchanged
    assert repositories.get_playlist_by_id(pl.playlist_id) is not None
    assert repositories.get_track_by_id(tr.track_id) is not None

