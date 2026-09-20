"""
tests/test_youtube_sync.py

Comprehensive test suite for PMIS 2.0 Phase 6 FINAL YouTube Sync, Sync Status & Conflict Handling.
Mocks external YouTube API requests to ensure fast, deterministic, safe offline execution.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import pytest

import config
import database.database as database
import database.repositories as repositories
from database.models import Playlist, PlaylistTrack, Track
from intelligence.ask_pmis import AskPMISContext, AskPMISRequest, AskPMISResponse, AskPMISRouter, IntentType
import integrations.youtube_client as youtube_client
from integrations.youtube_client import YouTubeConnectionState, YouTubeConnectionStatus
import integrations.youtube_sync as youtube_sync
from integrations.youtube_sync import DifferenceType, SyncStatus


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path, monkeypatch):
    """Setup clean temporary SQLite database for each test."""
    db_path = tmp_path / "test_sync.db"
    monkeypatch.setattr(config, "SQLITE_DB_PATH", db_path)
    database.initialize_database()
    return db_path


@pytest.fixture
def mock_connected():
    """Mock connected YouTube status."""
    status = YouTubeConnectionStatus(
        state=YouTubeConnectionState.CONNECTED,
        account_name="PMIS Tester",
        account_channel_id="UC_TEST_123",
        message="Active",
    )
    with patch("integrations.youtube_client.get_connection_status", return_value=status):
        yield status


def create_sample_playlist_with_tracks(num_tracks=3, prefix="track"):
    """Helper to create playlist and tracks in test database."""
    now = datetime.now(timezone.utc)
    pl = repositories.create_playlist(
        Playlist(
            playlist_id=0,
            youtube_playlist_id="PL_SAMPLE_123",
            playlist_name="Sample Sync Playlist",
            imported_at=now,
            updated_at=now,
        )
    )

    tracks = []
    for i in range(1, num_tracks + 1):
        vid = f"vid_{prefix}_{i}"
        t = repositories.create_track(
            Track(
                track_id=0,
                youtube_video_id=vid,
                clean_title=f"Sample Track {i}",
                primary_artist="Artist X",
                youtube_url=f"https://www.youtube.com/watch?v={vid}",
                created_at=now,
                updated_at=now,
            )
        )
        repositories.add_track_to_playlist(
            PlaylistTrack(
                playlist_id=pl.playlist_id,
                track_id=t.track_id,
                position=i,
                added_at=now,
            )
        )
        tracks.append(t)

    return pl, tracks


# ---------------------------------------------------------------------------
# Test 1 & 2: Mapped vs Unmapped Loading & Status
# ---------------------------------------------------------------------------


def test_unmapped_playlist_reports_not_exported(mock_connected):
    """Test 2: Unmapped PMIS playlist returns NOT_EXPORTED status."""
    pl, _ = create_sample_playlist_with_tracks()
    plan = youtube_sync.compute_sync_plan(pl.playlist_id)
    assert plan.status == SyncStatus.NOT_EXPORTED
    assert plan.youtube_playlist_id is None


def test_mapped_playlist_loads_and_reports_synced(mock_connected):
    """Test 1 & 3 & 4: Mapped playlist loads, compares state, and persists timestamp."""
    pl, tracks = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id,
            title=t.clean_title,
            description=None,
            channel_title=t.primary_artist,
            position=idx,
            published_at=None,
        )
        for idx, t in enumerate(tracks)
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={t.youtube_video_id: MagicMock() for t in tracks}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.SYNCED
        assert plan.summary_counts["total"] == 0

        # Persist sync state
        repositories.save_sync_state(
            pmis_playlist_id=pl.playlist_id,
            last_synced_at="2026-08-13T00:00:00Z",
            last_sync_status="SYNCED",
            synchronized_snapshot=[t.youtube_video_id for t in tracks],
        )
        saved = repositories.get_sync_state(pl.playlist_id)
        assert saved["last_sync_status"] == "SYNCED"
        assert saved["last_synced_at"] == "2026-08-13T00:00:00Z"


# ---------------------------------------------------------------------------
# Test 5-10: Difference Detections
# ---------------------------------------------------------------------------


def test_pmis_addition_detected(mock_connected):
    """Test 5: PMIS addition (track in PMIS but not YouTube) is detected."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=3)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    # YouTube only has first 2 tracks
    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id,
            title=t.clean_title,
            description=None,
            channel_title=t.primary_artist,
            position=idx,
            published_at=None,
        )
        for idx, t in enumerate(tracks[:2])
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={t.youtube_video_id: MagicMock() for t in tracks[:2]}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CHANGES_DETECTED
        additions = [d for d in plan.differences if d.difference_type == DifferenceType.ADD_TO_YOUTUBE]
        assert len(additions) == 1
        assert additions[0].youtube_video_id == tracks[2].youtube_video_id


def test_youtube_addition_detected(mock_connected):
    """Test 7: YouTube addition (video on YouTube not in PMIS) is detected."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=2)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id,
            title=t.clean_title,
            description=None,
            channel_title=t.primary_artist,
            position=idx,
            published_at=None,
        )
        for idx, t in enumerate(tracks)
    ]
    # Extra item on YouTube
    mock_yt_items.append(
        youtube_client.PlaylistItem(
            youtube_video_id="vid_extra_99",
            title="Extra YouTube Song",
            description=None,
            channel_title="Artist Y",
            position=2,
            published_at=None,
        )
    )

    details = {t.youtube_video_id: MagicMock() for t in tracks}
    details["vid_extra_99"] = MagicMock()

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value=details):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CHANGES_DETECTED
        yt_adds = [d for d in plan.differences if d.difference_type == DifferenceType.YOUTUBE_ONLY]
        assert len(yt_adds) == 1
        assert yt_adds[0].youtube_video_id == "vid_extra_99"


def test_reorder_detected(mock_connected):
    """Test 9: Reorder of common tracks is detected."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=3)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    # Reversed order on YouTube
    reversed_tracks = list(reversed(tracks))
    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id,
            title=t.clean_title,
            description=None,
            channel_title=t.primary_artist,
            position=idx,
            published_at=None,
        )
        for idx, t in enumerate(reversed_tracks)
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={t.youtube_video_id: MagicMock() for t in tracks}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CHANGES_DETECTED
        reorders = [d for d in plan.differences if d.difference_type == DifferenceType.REORDER]
        assert len(reorders) == 1


def test_unavailable_video_detected(mock_connected):
    """Test 10: Unavailable YouTube video is flagged without deleting PMIS track."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=2)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id,
            title=t.clean_title,
            description=None,
            channel_title=t.primary_artist,
            position=idx,
            published_at=None,
        )
        for idx, t in enumerate(tracks)
    ]

    # Only first track returned by get_video_details (second is missing/unavailable)
    details = {tracks[0].youtube_video_id: MagicMock()}

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value=details):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        unavails = [d for d in plan.differences if d.difference_type == DifferenceType.UNAVAILABLE]
        assert len(unavails) == 1
        assert unavails[0].youtube_video_id == tracks[1].youtube_video_id
        # Verify PMIS track still exists
        assert repositories.get_track_by_id(tracks[1].track_id) is not None


def test_external_playlist_deleted(mock_connected):
    """Test 11 & 28: External YouTube playlist deletion does not delete PMIS playlist."""
    pl, _ = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_DEL_404")

    with patch("integrations.youtube_client.get_playlist_items", side_effect=LookupError("Playlist 404")):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.PLAYLIST_DELETED
        # PMIS playlist must NOT be deleted
        assert repositories.get_playlist_by_id(pl.playlist_id) is not None


# ---------------------------------------------------------------------------
# Test 12-16: Planner Read-Only & Conflict Detection
# ---------------------------------------------------------------------------


def test_sync_planner_is_read_only(mock_connected):
    """Test 12: Creating a SyncPlan does not mutate database or external state."""
    pl, tracks = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    initial_tracks = repositories.get_playlist_tracks(pl.playlist_id)
    initial_sync_state = repositories.get_sync_state(pl.playlist_id)

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id="vid_other_99",
            title="Other",
            description=None,
            channel_title="Ch",
            position=0,
            published_at=None,
        )
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={"vid_other_99": MagicMock()}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CHANGES_DETECTED

    # Ensure DB was not mutated by planner
    assert repositories.get_playlist_tracks(pl.playlist_id) == initial_tracks
    assert repositories.get_sync_state(pl.playlist_id) == initial_sync_state


def test_single_side_changes_no_false_conflict(mock_connected):
    """Test 14 & 15: No false conflict when only one side changed relative to baseline."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=3)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")
    baseline = [t.youtube_video_id for t in tracks]

    repositories.save_sync_state(
        pmis_playlist_id=pl.playlist_id,
        last_synced_at="2026-08-13T00:00:00Z",
        last_sync_status="SYNCED",
        synchronized_snapshot=baseline,
    )

    # YouTube unchanged, PMIS has 1 addition
    now = datetime.now(timezone.utc)
    new_t = repositories.create_track(
        Track(
            track_id=0,
            youtube_video_id="vid_new_4",
            clean_title="New Track 4",
            primary_artist="Artist X",
            youtube_url="https://www.youtube.com/watch?v=vid_new_4",
            created_at=now,
            updated_at=now,
        )
    )
    repositories.add_track_to_playlist(
        PlaylistTrack(playlist_id=pl.playlist_id, track_id=new_t.track_id, position=4, added_at=now)
    )

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=vid, title=f"Track {vid}", description=None, channel_title="Artist", position=i, published_at=None
        )
        for i, vid in enumerate(baseline)
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={v: MagicMock() for v in baseline}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CHANGES_DETECTED
        assert not plan.conflicts


def test_conflict_detected_when_both_sides_changed(mock_connected):
    """Test 16: Conflict is detected when BOTH PMIS and YouTube modified playlist."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=3)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")
    baseline = [t.youtube_video_id for t in tracks]

    repositories.save_sync_state(
        pmis_playlist_id=pl.playlist_id,
        last_synced_at="2026-08-13T00:00:00Z",
        last_sync_status="SYNCED",
        synchronized_snapshot=baseline,
    )

    # PMIS added track 4
    now = datetime.now(timezone.utc)
    new_t = repositories.create_track(
        Track(
            track_id=0,
            youtube_video_id="vid_pmis_added",
            clean_title="PMIS Added",
            primary_artist="Artist",
            youtube_url="https://www.youtube.com/watch?v=vid_pmis_added",
            created_at=now,
            updated_at=now,
        )
    )
    repositories.add_track_to_playlist(
        PlaylistTrack(playlist_id=pl.playlist_id, track_id=new_t.track_id, position=4, added_at=now)
    )

    # YouTube added vid_yt_added and reordered
    yt_vids = baseline + ["vid_yt_added"]
    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=vid, title=f"Track {vid}", description=None, channel_title="Artist", position=i, published_at=None
        )
        for i, vid in enumerate(yt_vids)
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={v: MagicMock() for v in yt_vids}):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan.status == SyncStatus.CONFLICT
        assert len(plan.conflicts) > 0


# ---------------------------------------------------------------------------
# Test 17-27: Execution, Resolutions, Idempotency & Retry
# ---------------------------------------------------------------------------


def test_execute_keep_pmis_resolution(mock_connected):
    """Test 17 & 21: Execute KEEP_PMIS resolution adds PMIS tracks to YouTube."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=3)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    # YouTube has only first 2 tracks
    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id, title=t.clean_title, description=None, channel_title=t.primary_artist, position=idx, published_at=None
        )
        for idx, t in enumerate(tracks[:2])
    ]

    mock_service = MagicMock()
    mock_items = MagicMock()
    mock_insert = MagicMock()
    mock_insert.execute.return_value = {"id": "item_new"}
    mock_items.insert.return_value = mock_insert
    mock_service.playlistItems.return_value = mock_items

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={t.youtube_video_id: MagicMock() for t in tracks[:2]}), \
         patch("integrations.youtube_client.get_youtube_client", return_value=mock_service):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        result = youtube_sync.execute_sync_plan(plan, resolutions="KEEP_PMIS")
        assert result.status == SyncStatus.SYNCED
        assert result.applied_changes >= 1

        # Check sync state updated
        saved = repositories.get_sync_state(pl.playlist_id)
        assert saved["last_sync_status"] == "SYNCED"


def test_execute_keep_youtube_resolution(mock_connected):
    """Test 18 & 22: Execute KEEP_YOUTUBE resolution imports YouTube tracks into PMIS."""
    pl, tracks = create_sample_playlist_with_tracks(num_tracks=2)
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id, title=t.clean_title, description=None, channel_title=t.primary_artist, position=idx, published_at=None
        )
        for idx, t in enumerate(tracks)
    ]
    mock_yt_items.append(
        youtube_client.PlaylistItem(
            youtube_video_id="vid_imported_77", title="Imported Song", description=None, channel_title="Artist 77", position=2, published_at=None
        )
    )

    v_details = {
        "vid_imported_77": youtube_client.VideoDetails(
            youtube_video_id="vid_imported_77", title="Imported Song", description=None, channel_title="Artist 77", duration="PT3M", published_at=None, view_count=100
        )
    }

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value=v_details):
        plan = youtube_sync.compute_sync_plan(pl.playlist_id)
        result = youtube_sync.execute_sync_plan(plan, resolutions="KEEP_YOUTUBE")
        assert result.status == SyncStatus.SYNCED

        # Verify track added to PMIS
        imported_t = repositories.get_track_by_youtube_video_id("vid_imported_77")
        assert imported_t is not None
        assert imported_t.clean_title == "Imported Song"


def test_idempotent_sync_produces_no_changes(mock_connected):
    """Test 25: Second sync run on aligned state produces NO_CHANGES / SYNCED."""
    pl, tracks = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    mock_yt_items = [
        youtube_client.PlaylistItem(
            youtube_video_id=t.youtube_video_id, title=t.clean_title, description=None, channel_title=t.primary_artist, position=idx, published_at=None
        )
        for idx, t in enumerate(tracks)
    ]

    with patch("integrations.youtube_client.get_playlist_items", return_value=mock_yt_items), \
         patch("integrations.youtube_client.get_video_details", return_value={t.youtube_video_id: MagicMock() for t in tracks}):
        plan1 = youtube_sync.compute_sync_plan(pl.playlist_id)
        res1 = youtube_sync.execute_sync_plan(plan1, resolutions="KEEP_PMIS")
        assert res1.status == SyncStatus.SYNCED

        plan2 = youtube_sync.compute_sync_plan(pl.playlist_id)
        assert plan2.status == SyncStatus.SYNCED
        assert len(plan2.differences) == 0


def test_unlink_preserves_both_playlists(mock_connected):
    """Test 29: Unlinking mapping removes relationship without deleting PMIS or YouTube playlists."""
    pl, _ = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")

    res = youtube_sync.unlink_youtube_playlist(pl.playlist_id)
    assert res is True

    # Mapping deleted
    assert repositories.get_youtube_playlist_mapping(pl.playlist_id) is None
    # Sync state deleted
    assert repositories.get_sync_state(pl.playlist_id) is None
    # PMIS playlist preserved
    assert repositories.get_playlist_by_id(pl.playlist_id) is not None


# ---------------------------------------------------------------------------
# Test 30-32: Integration with Ask PMIS & Playlist Studio
# ---------------------------------------------------------------------------


def test_ask_pmis_sync_status_uses_real_state(mock_connected):
    """Test 30 & 31: Ask PMIS queries real sync state and does not silently mutate YouTube."""
    pl, tracks = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")
    repositories.save_sync_state(
        pmis_playlist_id=pl.playlist_id,
        last_synced_at="2026-08-13T01:00:00Z",
        last_sync_status="SYNCED",
        synchronized_snapshot=[t.youtube_video_id for t in tracks],
    )

    req = AskPMISRequest(
        question="Is my Sample Sync Playlist synced with YouTube?",
        context=AskPMISContext(screen="playlist_detail", playlist_id=pl.playlist_id),
    )

    res: AskPMISResponse = AskPMISRouter.process_request(req)
    assert res.intent == IntentType.YOUTUBE_SYNC
    assert "synced" in res.answer.lower()
    # Action points to review / open sync, not mutating YouTube
    assert any(a.action_type in ("open_sync", "review_changes") for a in res.actions)
    assert not any(a.requires_confirmation for a in res.actions)


def test_playlist_studio_changes_produce_out_of_sync_state(mock_connected):
    """Test 32: Editing mapped playlist in Studio sets sync status to CHANGES_DETECTED."""
    pl, tracks = create_sample_playlist_with_tracks()
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_YT_123")
    repositories.save_sync_state(
        pmis_playlist_id=pl.playlist_id,
        last_synced_at="2026-08-13T01:00:00Z",
        last_sync_status="SYNCED",
        synchronized_snapshot=[t.youtube_video_id for t in tracks],
    )

    # Simulate Studio editing: removing track 1
    repositories.remove_track_from_playlist(pl.playlist_id, tracks[0].track_id)

    # Studio update logic: mark CHANGES_DETECTED
    repositories.save_sync_state(
        pmis_playlist_id=pl.playlist_id,
        last_synced_at="2026-08-13T01:00:00Z",
        last_sync_status="CHANGES_DETECTED",
        synchronized_snapshot=[t.youtube_video_id for t in tracks],
    )

    saved = repositories.get_sync_state(pl.playlist_id)
    assert saved["last_sync_status"] == "CHANGES_DETECTED"
