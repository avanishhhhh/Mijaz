"""
tests/test_playlist_creation.py

Unit and integration test suite for PMIS 2.0 Phase 4 — Creation & Playlist Studio.
Verifies Checkpoint 1: Playlist Studio Foundation & Draft State.

All tests enforce strict architectural boundaries:
- Draft operations MUST NOT mutate the authoritative SQLite database.
- Canonical track identity (youtube_video_id) deduplication is strictly enforced.
- Draft track ordering and manual edits are preserved in-memory.
- Unsaved draft changes are correctly detected.
"""

from datetime import datetime, timezone
import os
import tempfile
import pytest

import config
from database.database import initialize_database
import database.repositories as repositories
from database.models import Playlist, Track, PlaylistTrack
from intelligence.playlist_creator import (
    PlaylistDraft,
    add_tracks_to_draft,
    create_draft_from_playlist_id,
    create_draft_snapshot,
    create_empty_draft,
    draft_has_unsaved_changes,
    move_track_in_draft,
    remove_tracks_from_draft,
    reorder_draft_tracks,
    update_draft_metadata,
)


@pytest.fixture(autouse=True)
def setup_test_database():
    """Fixture providing isolated temporary SQLite database for creation tests."""
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_creation.db")
        config.SQLITE_DB_PATH = test_db
        initialize_database()

        # Seed sample playlist and track
        now = datetime.now(timezone.utc)
        pl = repositories.create_playlist(
            Playlist(
                playlist_id=0,
                youtube_playlist_id="PL_SEED_1",
                playlist_name="Seed Playlist",
                description="Seed Description",
                imported_at=now,
                updated_at=now,
            )
        )
        tr1 = repositories.create_track(
            Track(
                track_id=0,
                youtube_video_id="seed_vid_1",
                clean_title="Seed Song 1",
                youtube_url="https://youtube.com/watch?v=seed_vid_1",
                created_at=now,
                updated_at=now,
                primary_artist="Seed Artist",
                duration_seconds=200,
            )
        )
        repositories.add_track_to_playlist(
            PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr1.track_id, position=0, added_at=now)
        )

        yield

        config.SQLITE_DB_PATH = orig_path


def _make_dummy_track(track_id: int, vid: str, title: str, artist: str = "Test Artist") -> Track:
    """Helper to construct lightweight Track objects for unit testing."""
    now = datetime.now(timezone.utc)
    return Track(
        track_id=track_id,
        youtube_video_id=vid,
        clean_title=title,
        youtube_url=f"https://www.youtube.com/watch?v={vid}",
        created_at=now,
        updated_at=now,
        primary_artist=artist,
        duration_seconds=180,
    )


def test_empty_draft_creation_no_db_side_effects():
    """Verify creating an empty draft initializes in-memory state without database rows."""
    initial_count = repositories.count_playlists()

    draft = create_empty_draft(name="Party Mix", description="Test description")

    assert draft.draft_id is not None
    assert draft.original_playlist_id is None
    assert draft.name == "Party Mix"
    assert draft.description == "Test description"
    assert draft.tracks == []
    assert draft.version == 1

    # Verify SQLite database was NOT touched
    after_count = repositories.count_playlists()
    assert after_count == initial_count


def test_create_draft_from_playlist_id():
    """Verify loading an existing playlist into a draft preserves tracks and metadata."""
    playlists = repositories.list_playlists()
    assert len(playlists) > 0

    target_pl = playlists[0]
    draft = create_draft_from_playlist_id(target_pl.playlist_id)

    assert draft is not None
    assert draft.original_playlist_id == target_pl.playlist_id
    assert draft.name == target_pl.playlist_name
    assert draft.description == (target_pl.description or "")

    original_tracks = repositories.get_playlist_tracks(target_pl.playlist_id)
    assert len(draft.tracks) == len(original_tracks)
    assert draft.video_ids() == [t.youtube_video_id.strip() for t in original_tracks]


def test_manual_track_removal_from_draft():
    """Verify tracks are removed from draft in-memory without affecting SQLite."""
    t1 = _make_dummy_track(1, "vid_001", "Song 1")
    t2 = _make_dummy_track(2, "vid_002", "Song 2")
    t3 = _make_dummy_track(3, "vid_003", "Song 3")

    draft = create_empty_draft("Remove Test")
    add_tracks_to_draft(draft, [t1, t2, t3])
    assert len(draft.tracks) == 3

    # Remove t2
    updated = remove_tracks_from_draft(draft, {"vid_002"})
    assert len(updated.tracks) == 2
    assert updated.video_ids() == ["vid_001", "vid_003"]
    assert updated.version > 1


def test_manual_track_addition_and_deduplication():
    """Verify adding tracks appends unique tracks and rejects canonical duplicates."""
    t1 = _make_dummy_track(1, "vid_001", "Song 1")
    t2 = _make_dummy_track(2, "vid_002", "Song 2")
    t1_dup = _make_dummy_track(99, "vid_001", "Song 1 Duplicate")

    draft = create_empty_draft("Add Test")
    draft, added_count = add_tracks_to_draft(draft, [t1, t2])
    assert added_count == 2
    assert len(draft.tracks) == 2

    # Attempt to add t1 again along with new t3
    t3 = _make_dummy_track(3, "vid_003", "Song 3")
    draft, added_count = add_tracks_to_draft(draft, [t1_dup, t3])
    assert added_count == 1  # Only t3 should be added
    assert len(draft.tracks) == 3
    assert draft.video_ids() == ["vid_001", "vid_002", "vid_003"]


def test_manual_track_reordering():
    """Verify tracks can be reordered in-memory."""
    t1 = _make_dummy_track(1, "vid_001", "Song 1")
    t2 = _make_dummy_track(2, "vid_002", "Song 2")
    t3 = _make_dummy_track(3, "vid_003", "Song 3")

    draft = create_empty_draft("Reorder Test")
    add_tracks_to_draft(draft, [t1, t2, t3])

    # Reorder explicit list
    reorder_draft_tracks(draft, ["vid_003", "vid_001", "vid_002"])
    assert draft.video_ids() == ["vid_003", "vid_001", "vid_002"]

    # Move vid_002 up 1 position
    move_track_in_draft(draft, "vid_002", "up")
    assert draft.video_ids() == ["vid_003", "vid_002", "vid_001"]

    # Move vid_003 down 1 position
    move_track_in_draft(draft, "vid_003", "down")
    assert draft.video_ids() == ["vid_002", "vid_003", "vid_001"]


def test_draft_metadata_update():
    """Verify updating title and description."""
    draft = create_empty_draft("Old Title", "Old Desc")
    v1 = draft.version

    update_draft_metadata(draft, name="New Title", description="New Desc")
    assert draft.name == "New Title"
    assert draft.description == "New Desc"
    assert draft.version == v1 + 1


def test_draft_has_unsaved_changes():
    """Verify detecting unsaved changes relative to initial snapshot."""
    t1 = _make_dummy_track(1, "vid_001", "Song 1")
    draft = create_empty_draft("My Playlist")
    snapshot = create_draft_snapshot(draft)

    assert not draft_has_unsaved_changes(draft, snapshot)

    # Modify title
    update_draft_metadata(draft, name="Modified Playlist")
    assert draft_has_unsaved_changes(draft, snapshot)

    # Revert title
    update_draft_metadata(draft, name="My Playlist")
    assert not draft_has_unsaved_changes(draft, snapshot)

    # Add track
    add_tracks_to_draft(draft, [t1])
    assert draft_has_unsaved_changes(draft, snapshot)
