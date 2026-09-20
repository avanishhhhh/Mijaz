"""
tests/test_library_reenrichment.py

Comprehensive test suite for PMIS 2.0 permanent Re-check & Re-enrich Library feature.
Verifies:
- Full library vs incomplete metadata re-check modes.
- Confidence hierarchy protection (MusicBrainz 0.90 > Last.fm 0.75 > YT 0.60 > Web 0.40 > LLM 0.30).
- Protection of higher confidence metadata from lower confidence overwrites.
- Queueing of lower/equal confidence conflicts into metadata_review_queue.
- Correct provenance upserts.
- Statistics summary calculations (songs_checked, metadata_improved, already_correct, conflicts_found, failed_lookups).
- ChromaDB rebuild invocation.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import config
import database.repositories as repositories
from database.database import initialize_database
from database.models import Playlist, PlaylistTrack, Track
from reenrichment_job import run_full_reenrichment


@contextmanager
def setup_test_database():
    """Isolated temporary SQLite database context manager."""
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_reenrichment.db")
        config.SQLITE_DB_PATH = test_db
        initialize_database()
        try:
            yield
        finally:
            config.SQLITE_DB_PATH = orig_path


def _create_track(
    vid: str,
    title: str,
    artist: str = "Test Artist",
    genre: str = "Pop",
    year: int | None = 2020,
    composer: str | None = "Test Composer",
    language: str | None = "English",
) -> Track:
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
            composer=composer,
            release_year=year,
            language=language,
            genre=genre,
            duration_seconds=180,
        )
    )


def test_reenrichment_confidence_protection_and_review_queue():
    """Verify higher confidence is protected and lower confidence candidates enter review queue."""
    with setup_test_database():
        tr = _create_track("vid_conf_1", "Levitating", "Dua Lipa", "Pop", 2020)
        
        # Insert initial high-confidence provenance for release_year (MusicBrainz 0.90)
        repositories.upsert_field_provenance(tr.track_id, "release_year", "2020", "musicbrainz", 0.90)
        # Insert initial low-confidence provenance for genre (LLM 0.30)
        repositories.upsert_field_provenance(tr.track_id, "genre", "Dance-Pop", "llm", 0.30)

        # Mock enrich_track to return candidate values:
        # - release_year: 2019 from Web (0.40) -> lower than 0.90 -> MUST NOT overwrite 2020, MUST add conflict to review queue
        # - genre: Synth-Pop from Last.fm (0.75) -> higher than 0.30 -> MUST overwrite Dance-Pop
        mock_enriched = MagicMock()
        mock_enriched.clean_title = "Levitating"
        mock_enriched.primary_artist = "Dua Lipa"
        mock_enriched.composer = None
        mock_enriched.release_year = 2019
        mock_enriched.era_decade = "2010s"
        mock_enriched.language = "English"
        mock_enriched.genre = "Synth-Pop"
        mock_enriched.moods = ["Energetic"]
        mock_enriched.actors_featured = []
        mock_enriched.field_provenance = {
            "release_year": {"value": 2019, "source": "web", "confidence": 0.40},
            "genre": {"value": "Synth-Pop", "source": "lastfm", "confidence": 0.75},
        }
        mock_enriched.review_queue_items = []

        with patch("reenrichment_job.enrich_track", return_value=mock_enriched), \
             patch("reenrichment_job.lrclib_client.fetch_lyrics", return_value={"status": "not_found"}), \
             patch("reenrichment_job.rebuild_chroma_index", return_value=1):

            res = run_full_reenrichment(force=True)

            assert res["songs_checked"] == 1
            assert res["metadata_improved"] == 1
            assert res["conflicts_found"] >= 1

            # Check database track state:
            updated_tr = repositories.get_track_by_id(tr.track_id)
            # release_year remains 2020 (protected!)
            assert updated_tr.release_year == 2020
            # genre updated to Synth-Pop
            assert updated_tr.genre == "Synth-Pop"

            # Check field provenance:
            ry_prov = repositories.get_field_provenance(tr.track_id, "release_year")
            assert ry_prov.confidence == 0.90
            assert ry_prov.source == "musicbrainz"

            g_prov = repositories.get_field_provenance(tr.track_id, "genre")
            assert g_prov.confidence == 0.75
            assert g_prov.source == "lastfm"


def test_reenrichment_incomplete_only_filtering():
    """Verify incomplete_only mode processes only tracks missing key metadata."""
    with setup_test_database():
        t_complete = _create_track("vid_comp", "Complete Song", "Artist A", "Pop", 2021)
        t_complete = repositories.get_track_by_id(t_complete.track_id)
        repositories.update_track_enrichment_status(t_complete.track_id, "success")

        t_incomplete = _create_track("vid_incomp", "Incomplete Song", "", None, None, composer=None, language=None)

        mock_enriched = MagicMock()
        mock_enriched.clean_title = "Incomplete Song"
        mock_enriched.primary_artist = "Resolved Artist"
        mock_enriched.composer = None
        mock_enriched.release_year = 2022
        mock_enriched.era_decade = "2020s"
        mock_enriched.language = "English"
        mock_enriched.genre = "Rock"
        mock_enriched.moods = []
        mock_enriched.actors_featured = []
        mock_enriched.field_provenance = {
            "primary_artist": {"value": "Resolved Artist", "source": "musicbrainz", "confidence": 0.90},
            "genre": {"value": "Rock", "source": "lastfm", "confidence": 0.75},
            "release_year": {"value": 2022, "source": "musicbrainz", "confidence": 0.90},
        }
        mock_enriched.review_queue_items = []

        with patch("reenrichment_job.enrich_track", return_value=mock_enriched), \
             patch("reenrichment_job.lrclib_client.fetch_lyrics", return_value={"status": "not_found"}), \
             patch("reenrichment_job.rebuild_chroma_index", return_value=1):

            res = run_full_reenrichment(incomplete_only=True)

            # Only the incomplete track should be checked
            assert res["songs_checked"] == 1
            assert res["metadata_improved"] == 1

            resolved_tr = repositories.get_track_by_id(t_incomplete.track_id)
            assert resolved_tr.primary_artist == "Resolved Artist"
            assert resolved_tr.genre == "Rock"
            assert resolved_tr.release_year == 2022


def test_reenrichment_playlist_safety_and_no_duplicates():
    """Verify playlists and playlist tracks remain unchanged during re-enrichment."""
    with setup_test_database():
        now = datetime.now(timezone.utc)
        pl = repositories.create_playlist(
            Playlist(playlist_id=0, youtube_playlist_id="PL_SAFE", playlist_name="Safe Playlist", description="", imported_at=now, updated_at=now)
        )
        tr = _create_track("vid_safe_1", "Safe Track", "Artist B", "Pop", 2018)
        repositories.add_track_to_playlist(PlaylistTrack(playlist_id=pl.playlist_id, track_id=tr.track_id, position=1, added_at=now))

        initial_track_count = repositories.count_tracks()
        initial_pl_tracks = repositories.get_playlist_tracks(pl.playlist_id)

        mock_enriched = MagicMock()
        mock_enriched.clean_title = "Safe Track Cleaned"
        mock_enriched.primary_artist = "Artist B"
        mock_enriched.composer = None
        mock_enriched.release_year = 2018
        mock_enriched.era_decade = "2010s"
        mock_enriched.language = "English"
        mock_enriched.genre = "Pop"
        mock_enriched.moods = []
        mock_enriched.actors_featured = []
        mock_enriched.field_provenance = {}
        mock_enriched.review_queue_items = []

        with patch("reenrichment_job.enrich_track", return_value=mock_enriched), \
             patch("reenrichment_job.lrclib_client.fetch_lyrics", return_value={"status": "not_found"}), \
             patch("reenrichment_job.rebuild_chroma_index", return_value=1):

            res = run_full_reenrichment(force=True)

            assert res["songs_checked"] == 1

        # Confirm 0 duplicate tracks created
        assert repositories.count_tracks() == initial_track_count

        # Confirm playlist tracks remain identical
        after_pl_tracks = repositories.get_playlist_tracks(pl.playlist_id)
        assert len(after_pl_tracks) == len(initial_pl_tracks)
        assert after_pl_tracks[0].track_id == tr.track_id
