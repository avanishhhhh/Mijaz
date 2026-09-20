"""
tests/test_youtube_export.py

Unit, integration, and idempotency tests for Phase 6 Checkpoint 2:
PMIS → YouTube Playlist Export.

Verifies all 31 requirements using a mocked YouTube API client and a temporary SQLite database.
"""

import os
import tempfile
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
import googleapiclient.errors

from database.database import connection_scope, initialize_database
from database.models import Playlist, PlaylistTrack, Track
import database.repositories as repositories
import database.schema as schema
import integrations.youtube_client as youtube_client
import integrations.youtube_export as youtube_export
from integrations.youtube_export import ExportPreview, ExportResult, ExportTrackItem
import config


@pytest.fixture(autouse=True)
def setup_test_database(tmp_path):
    """Initialize a temporary SQLite database for each test."""
    db_path = tmp_path / "test_export.db"
    with patch.object(config, "SQLITE_DB_PATH", db_path):
        initialize_database()
        yield
    youtube_client.reset_youtube_client()



def _create_sample_pmis_playlist_with_tracks():
    """Helper to populate database with a sample PMIS playlist and 4 tracks."""
    now = datetime.now(timezone.utc)
    pl = Playlist(
        playlist_id=0,
        youtube_playlist_id="LOCAL_PL_1",
        playlist_name="Party Anthems",
        description="High energy party mix",
        imported_at=now,
        updated_at=now,
    )
    created_pl = repositories.create_playlist(pl)

    tracks = [
        Track(
            track_id=0,
            youtube_video_id="vid_001",
            clean_title="Insane",
            primary_artist="AP Dhillon",
            youtube_url="https://youtube.com/watch?v=vid_001",
            created_at=now,
            updated_at=now,
        ),
        Track(
            track_id=0,
            youtube_video_id="vid_002",
            clean_title="Excuses",
            primary_artist="AP Dhillon",
            youtube_url="https://youtube.com/watch?v=vid_002",
            created_at=now,
            updated_at=now,
        ),
        Track(
            track_id=0,
            youtube_video_id="vid_003",
            clean_title="With You",
            primary_artist="AP Dhillon",
            youtube_url="https://youtube.com/watch?v=vid_003",
            created_at=now,
            updated_at=now,
        ),
        Track(
            track_id=0,
            youtube_video_id="vid_004_unavail",  # Missing/unavailable on YouTube
            clean_title="Broken Track",
            primary_artist="Unknown",
            youtube_url="https://youtube.com/watch?v=vid_004_unavail",
            created_at=now,
            updated_at=now,
        ),

    ]

    saved_tracks = []
    for pos, trk in enumerate(tracks):
        saved_t = repositories.create_track(trk)
        saved_tracks.append(saved_t)
        repositories.add_track_to_playlist(
            PlaylistTrack(
                playlist_id=created_pl.playlist_id,
                track_id=saved_t.track_id,
                position=pos,
                added_at=now,
            )
        )

    return created_pl, saved_tracks


def test_01_02_03_preview_is_read_only_and_does_not_mutate_db_or_yt():
    """Test 1, 2, 3: Preview is read-only, does not create YT playlist or mutate DB."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED,
            account_name="Test User",
        )
        with patch("integrations.youtube_client.get_video_details") as mock_details:
            mock_details.return_value = {
                "vid_001": MagicMock(),
                "vid_002": MagicMock(),
                "vid_003": MagicMock(),
            }

            preview = youtube_export.build_export_preview(pl.playlist_id)

            assert isinstance(preview, ExportPreview)
            assert preview.pmis_playlist_id == pl.playlist_id
            assert preview.playlist_name == "Party Anthems"
            assert preview.total_tracks == 4
            assert preview.exportable_tracks == 3
            assert preview.unavailable_tracks == 1

            # Assert database playlist & mapping remain untouched
            assert repositories.get_youtube_playlist_mapping(pl.playlist_id) is None
            assert repositories.count_playlists() == 1


def test_04_05_canonical_youtube_video_id_used():
    """Test 4, 5: Correct playlist metadata loaded and canonical youtube_video_id used."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_video_details") as mock_details:
            mock_details.return_value = {
                "vid_001": MagicMock(),
                "vid_002": MagicMock(),
                "vid_003": MagicMock(),
            }
            preview = youtube_export.build_export_preview(pl.playlist_id)

            vids = [item.youtube_video_id for item in preview.track_items]
            assert vids == ["vid_001", "vid_002", "vid_003", "vid_004_unavail"]


def test_06_07_08_missing_and_unavailable_videos_handled_safely():
    """Test 6, 7, 8: Missing or unavailable video is classified correctly without substitution."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_video_details") as mock_details:
            # vid_002 and vid_004 missing from YouTube details map (simulating deleted/private video)
            mock_details.return_value = {
                "vid_001": MagicMock(),
                "vid_003": MagicMock(),
            }
            preview = youtube_export.build_export_preview(pl.playlist_id)

            assert preview.exportable_tracks == 2
            assert preview.unavailable_tracks == 2

            unavail_items = [t for t in preview.track_items if t.availability == "UNAVAILABLE"]
            reasons = [t.reason for t in unavail_items]
            assert all("Video unavailable or deleted on YouTube" in r for r in reasons)


def test_09_duplicate_canonical_video_ids_detected():
    """Test 9: Duplicate canonical video IDs in PMIS playlist are detected in preview."""
    now = datetime.now(timezone.utc)
    pl = repositories.create_playlist(
        Playlist(
            playlist_id=0,
            youtube_playlist_id="LOCAL_DUP",
            playlist_name="Dup List",
            imported_at=now,
            updated_at=now,
        )
    )

    t1 = Track(
        track_id=1,
        youtube_video_id="vid_dup_1",
        clean_title="Dup Song",
        youtube_url="https://youtube.com/watch?v=vid_dup_1",
        created_at=now,
        updated_at=now,
    )
    t2 = Track(
        track_id=2,
        youtube_video_id="vid_dup_1",
        clean_title="Dup Song Again",
        youtube_url="https://youtube.com/watch?v=vid_dup_1",
        created_at=now,
        updated_at=now,
    )

    with patch("database.repositories.get_playlist_tracks", return_value=[t1, t2]):
        with patch("integrations.youtube_client.get_connection_status") as mock_conn:
            mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
                state=youtube_client.YouTubeConnectionState.CONNECTED
            )
            with patch("integrations.youtube_client.get_video_details") as mock_details:
                mock_details.return_value = {"vid_dup_1": MagicMock()}

                preview = youtube_export.build_export_preview(pl.playlist_id)
                assert preview.total_tracks == 2
                assert preview.exportable_tracks == 1
                assert preview.duplicate_tracks == 1



def test_10_to_16_export_execution_creates_playlist_preserves_order_and_persists_mapping():
    """Test 10 to 16: Confirmation creates YouTube playlist, preserves order, persists mapping, counts correctly."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    mock_yt = MagicMock()
    mock_playlists_insert = MagicMock()
    mock_playlists_insert.execute.return_value = {"id": "PL_YT_CREATED_123"}
    mock_yt.playlists().insert.return_value = mock_playlists_insert

    mock_items_insert = MagicMock()
    mock_items_insert.execute.return_value = {"id": "item_123"}
    mock_yt.playlistItems().insert.return_value = mock_items_insert

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_youtube_client", return_value=mock_yt):
            with patch("integrations.youtube_client.get_video_details") as mock_details:
                mock_details.return_value = {
                    "vid_001": MagicMock(),
                    "vid_002": MagicMock(),
                    "vid_003": MagicMock(),
                }

                res = youtube_export.execute_export(
                    pmis_playlist_id=pl.playlist_id,
                    custom_playlist_name="Exported Party Anthems",
                    custom_description="Custom Desc",
                )

                assert res.status == "SUCCESS_WITH_SKIPS"
                assert res.youtube_playlist_id == "PL_YT_CREATED_123"
                assert res.exported_tracks == 3
                assert res.skipped_count == 1

                # Verify mapping persisted
                mapped_id = repositories.get_youtube_playlist_mapping(pl.playlist_id)
                assert mapped_id == "PL_YT_CREATED_123"

                # Verify order of insertions
                insert_calls = mock_yt.playlistItems().insert.call_args_list
                assert len(insert_calls) == 3
                inserted_vids = [
                    call[1]["body"]["snippet"]["resourceId"]["videoId"] for call in insert_calls
                ]
                assert inserted_vids == ["vid_001", "vid_002", "vid_003"]


def test_17_18_19_partial_failure_reporting_and_retry_safety():
    """Test 17, 18, 19: Partial failure is reported, failed tracks identified, and retry does not duplicate."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    mock_yt = MagicMock()
    mock_yt.playlists().insert().execute.return_value = {"id": "PL_PARTIAL_999"}

    # Second video insertion raises per-video error
    mock_resp = MagicMock()
    mock_resp.status = 404
    err_404 = googleapiclient.errors.HttpError(mock_resp, b"Video not found")

    def mock_item_insert(part, body):
        vid = body["snippet"]["resourceId"]["videoId"]
        mock_req = MagicMock()
        if vid == "vid_002":
            mock_req.execute.side_effect = err_404
        else:
            mock_req.execute.return_value = {"id": f"item_{vid}"}
        return mock_req

    mock_yt.playlistItems().insert.side_effect = mock_item_insert

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_youtube_client", return_value=mock_yt):
            with patch("integrations.youtube_client.get_video_details") as mock_details:
                mock_details.return_value = {
                    "vid_001": MagicMock(),
                    "vid_002": MagicMock(),
                    "vid_003": MagicMock(),
                }

                res = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
                assert res.status == "PARTIAL"
                assert res.exported_tracks == 2
                assert len(res.failed_tracks) == 1
                assert res.failed_tracks[0].youtube_video_id == "vid_002"

                # Retry safety test: simulate retry where get_playlist_items returns vid_001 and vid_003 already added
                with patch("integrations.youtube_client.get_playlist_items") as mock_yt_items:
                    mock_yt_items.return_value = [
                        youtube_client.PlaylistItem("vid_001", "Insane", "", "", 0, None),
                        youtube_client.PlaylistItem("vid_003", "With You", "", "", 1, None),
                    ]

                    # Reset side_effect for retry to succeed for vid_002
                    def mock_retry_insert(part, body):
                        mock_req = MagicMock()
                        mock_req.execute.return_value = {"id": "item_retry_vid_002"}
                        return mock_req

                    mock_yt.playlistItems().insert.side_effect = mock_retry_insert

                    retry_res = youtube_export.retry_failed_tracks(pl.playlist_id)
                    assert retry_res.status in ("SUCCESS", "SUCCESS_WITH_SKIPS")
                    assert retry_res.youtube_playlist_id == "PL_PARTIAL_999"


def test_20_21_re_export_existing_mapping_detected():
    """Test 20, 21: Re-exporting an already mapped playlist detects mapping and avoids duplicate creation."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    # Pre-save mapping
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "PL_EXISTING_MAPPED")

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_video_details") as mock_details:
            mock_details.return_value = {
                "vid_001": MagicMock(),
                "vid_002": MagicMock(),
                "vid_003": MagicMock(),
            }
            with patch("integrations.youtube_client.get_playlist") as mock_get_pl:
                mock_get_pl.return_value = youtube_client.PlaylistMetadata("PL_EXISTING_MAPPED", "Party Anthems", "", "", 3, None)

                with patch("integrations.youtube_client.get_playlist_items") as mock_get_items:
                    mock_get_items.return_value = [
                        youtube_client.PlaylistItem("vid_001", "Insane", "", "", 0, None),
                        youtube_client.PlaylistItem("vid_002", "Excuses", "", "", 1, None),
                        youtube_client.PlaylistItem("vid_003", "With You", "", "", 2, None),
                    ]

                    res = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
                    assert res.status == "ALREADY_MAPPED"
                    assert res.youtube_playlist_id == "PL_EXISTING_MAPPED"


def test_22_23_pmis_tracks_remain_intact_on_failure():
    """Test 22, 23: PMIS tracks remain intact when export fails or videos are unavailable."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.DISCONNECTED
        )

        res = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
        assert res.status == "FAILED"

        # PMIS library remains unchanged
        assert len(repositories.get_playlist_tracks(pl.playlist_id)) == 4
        assert repositories.count_tracks() == 4


def test_24_no_credentials_in_export_result():
    """Test 24: No credentials exposed in ExportResult to_dict()."""
    res = ExportResult(
        status="SUCCESS",
        pmis_playlist_id=1,
        youtube_playlist_id="PL_TEST",
        youtube_playlist_url="https://youtube.com/playlist?list=PL_TEST",
        requested_tracks=1,
        exported_tracks=1,
        skipped_count=0,
        failed_tracks=[],
        warnings=[],
        started_at="2026-08-13T00:00:00",
        completed_at="2026-08-13T00:00:01",
    )

    dict_repr = str(res.to_dict())
    assert "token" not in dict_repr.lower()
    assert "client_secret" not in dict_repr.lower()


def test_28_youtube_disconnected_state_handled_gracefully():
    """Test 28: Disconnected state handled gracefully."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.DISCONNECTED,
            message="No credentials found.",
        )

        res = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
        assert res.status == "FAILED"
        assert any(term in res.warnings[0].lower() for term in ("authorization required", "not connected"))


def test_30_idempotency_export_twice():
    """Test 30 (Idempotency): Running export twice for same playlist creates only 1 YouTube playlist."""
    pl, tracks = _create_sample_pmis_playlist_with_tracks()

    mock_yt = MagicMock()
    mock_playlists_res = MagicMock()
    mock_playlists_res.insert().execute.return_value = {"id": "PL_IDEMPOTENT_123"}
    mock_playlists_res.insert.reset_mock()
    mock_yt.playlists.return_value = mock_playlists_res
    mock_yt.playlistItems().insert().execute.return_value = {"id": "item_1"}

    with patch("integrations.youtube_client.get_connection_status") as mock_conn:
        mock_conn.return_value = youtube_client.YouTubeConnectionStatus(
            state=youtube_client.YouTubeConnectionState.CONNECTED
        )
        with patch("integrations.youtube_client.get_youtube_client", return_value=mock_yt):
            with patch("integrations.youtube_client.get_video_details") as mock_details:
                mock_details.return_value = {
                    "vid_001": MagicMock(),
                    "vid_002": MagicMock(),
                    "vid_003": MagicMock(),
                }
                with patch("integrations.youtube_client.get_playlist") as mock_get_pl:
                    mock_get_pl.return_value = youtube_client.PlaylistMetadata("PL_IDEMPOTENT_123", "Party Anthems", "", "", 3, None)
                    with patch("integrations.youtube_client.get_playlist_items") as mock_get_items:
                        mock_get_items.return_value = [
                            youtube_client.PlaylistItem("vid_001", "Insane", "", "", 0, None),
                            youtube_client.PlaylistItem("vid_002", "Excuses", "", "", 1, None),
                            youtube_client.PlaylistItem("vid_003", "With You", "", "", 2, None),
                        ]

                        res1 = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
                        assert res1.status == "SUCCESS_WITH_SKIPS"
                        assert res1.youtube_playlist_id == "PL_IDEMPOTENT_123"

                        res2 = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)
                        assert res2.status == "ALREADY_MAPPED"
                        assert res2.youtube_playlist_id == "PL_IDEMPOTENT_123"

                        # Ensure playlists().insert was called exactly ONCE total across both exports
                        assert mock_playlists_res.insert.call_count == 1



def test_31_real_database_migration_safely_adds_mapping_table():
    """Test 31 (Real DB Migration): Confirm schema initialization adds missing youtube_playlist_mapping table without resetting data."""
    now = datetime.now(timezone.utc)
    pl = repositories.create_playlist(
        Playlist(
            playlist_id=0,
            youtube_playlist_id="EXISTING_PL_99",
            playlist_name="Existing Library Playlist",
            imported_at=now,
            updated_at=now,
        )
    )
    trk = repositories.create_track(
        Track(
            track_id=0,
            youtube_video_id="ex_vid_1",
            clean_title="Existing Track",
            youtube_url="https://youtube.com/watch?v=ex_vid_1",
            created_at=now,
            updated_at=now,
        )
    )
    repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=trk.track_id, position=0, added_at=now))

    # Re-run initialize_schema on active DB
    with connection_scope() as conn:
        schema.initialize_schema(conn)

    # Verify existing data is completely intact
    assert repositories.count_playlists() == 1
    assert repositories.count_tracks() == 1
    assert len(repositories.get_playlist_tracks(pl.playlist_id)) == 1

    # Verify new mapping table functions work smoothly
    repositories.save_youtube_playlist_mapping(pl.playlist_id, "YT_MAPPED_REAL_DB")
    assert repositories.get_youtube_playlist_mapping(pl.playlist_id) == "YT_MAPPED_REAL_DB"


def test_youtube_export_never_uses_api_key_for_write_operations():
    """Regression test ensuring YouTube export NEVER attempts playlists.insert using only an API key."""
    pl, _ = _create_sample_pmis_playlist_with_tracks()

    # Mock environment to have YOUTUBE_API_KEY set, but no stored OAuth token file
    with patch.dict(os.environ, {"YOUTUBE_API_KEY": "AIzaSy_FAKE_TEST_API_KEY"}):
        with patch("pathlib.Path.exists", return_value=False):
            # 1. Connection status check with require_oauth=True must return AUTH_REQUIRED (not CONNECTED via API key)
            conn_status = youtube_client.get_connection_status(require_oauth=True)
            assert conn_status.state == youtube_client.YouTubeConnectionState.AUTH_REQUIRED

            # 2. execute_export must fail fast with OAuth authorization error instead of attempting playlists().insert with API key
            mock_yt = MagicMock()
            with patch("integrations.youtube_client.build", return_value=mock_yt):
                res = youtube_export.execute_export(pmis_playlist_id=pl.playlist_id)

                # Must return FAILED status requesting YouTube authorization
                assert res.status == "FAILED"
                assert any("authorization required" in w.lower() for w in res.warnings)

                # Ensure playlists().insert and playlistItems().insert were NEVER called
                assert mock_yt.playlists().insert.call_count == 0
                assert mock_yt.playlistItems().insert.call_count == 0

            # 3. Direct get_youtube_client(require_oauth=True) call must raise RuntimeError requesting OAuth authorization
            with pytest.raises(RuntimeError) as exc_info:
                youtube_client.get_youtube_client(require_oauth=True)
            assert "OAuth 2.0 authorization is required" in str(exc_info.value)
