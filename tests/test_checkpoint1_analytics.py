"""
tests/test_checkpoint1_analytics.py

Unit tests for Checkpoint 1 — Playlist Analytics Foundation.
"""

import unittest
from datetime import datetime, timezone
import tempfile
import os

import config
from database.models import Playlist, Track
from database.database import initialize_database
import database.repositories as repositories
from analytics.playlist_analytics import analyze_playlist, PlaylistAnalyticsResult


class TestCheckpoint1PlaylistAnalytics(unittest.TestCase):
    def setUp(self):
        self.orig_db_path = config.SQLITE_DB_PATH
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_playlist_analytics.db")
        config.SQLITE_DB_PATH = self.db_path
        initialize_database()

        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        config.SQLITE_DB_PATH = self.orig_db_path
        self.tmp_dir.cleanup()


    def test_playlist_analytics_calculation(self):
        # Create playlist
        pl = repositories.create_playlist(
            Playlist(
                playlist_id=0,
                youtube_playlist_id="PL_TEST_1",
                playlist_name="Test Punjabi Party",
                description="Test Description",
                imported_at=self.now,
                updated_at=self.now,
            )
        )

        # Create tracks
        t1 = repositories.create_track(
            Track(
                track_id=0,
                youtube_video_id="vid_1",
                clean_title="Insane",
                youtube_url="https://youtube.com/watch?v=vid_1",
                created_at=self.now,
                updated_at=self.now,
                primary_artist="AP Dhillon",
                genre="Punjabi",
                language="Punjabi",
                era_decade="2020s",
                moods=["Energetic"],
                duration_seconds=180,
            )
        )

        t2 = repositories.create_track(
            Track(
                track_id=0,
                youtube_video_id="vid_2",
                clean_title="Excuses",
                youtube_url="https://youtube.com/watch?v=vid_2",
                created_at=self.now,
                updated_at=self.now,
                primary_artist="AP Dhillon",
                genre="Punjabi",
                language="Punjabi",
                era_decade="2020s",
                moods=["Energetic"],
                duration_seconds=200,
            )
        )

        t3 = repositories.create_track(
            Track(
                track_id=0,
                youtube_video_id="vid_3",
                clean_title="Baller",
                youtube_url="https://youtube.com/watch?v=vid_3",
                created_at=self.now,
                updated_at=self.now,
                primary_artist="Shubh",
                genre="Punjabi Hip-Hop",
                language="Punjabi",
                era_decade="2020s",
                moods=["Confident"],
                duration_seconds=190,
            )
        )

        # Add tracks to playlist
        repositories.add_track_to_playlist(
            repositories.PlaylistTrack(playlist_id=pl.playlist_id, track_id=t1.track_id, position=1, added_at=self.now)
        )
        repositories.add_track_to_playlist(
            repositories.PlaylistTrack(playlist_id=pl.playlist_id, track_id=t2.track_id, position=2, added_at=self.now)
        )
        repositories.add_track_to_playlist(
            repositories.PlaylistTrack(playlist_id=pl.playlist_id, track_id=t3.track_id, position=3, added_at=self.now)
        )

        # Analyze playlist
        result = analyze_playlist(pl.playlist_id)

        self.assertIsInstance(result, PlaylistAnalyticsResult)
        self.assertEqual(result.playlist_id, pl.playlist_id)
        self.assertEqual(result.playlist_name, "Test Punjabi Party")
        self.assertEqual(result.total_tracks, 3)
        self.assertEqual(result.total_duration_seconds, 570)  # 180 + 200 + 190
        self.assertEqual(result.formatted_duration, "9m")
        self.assertEqual(result.unique_artists, 2)
        self.assertEqual(result.top_artist, "AP Dhillon")
        self.assertEqual(result.top_language, "Punjabi")
        self.assertEqual(result.top_era, "2020s")
        self.assertEqual(result.artist_distribution["AP Dhillon"], 2)
        self.assertEqual(result.artist_distribution["Shubh"], 1)

    def test_empty_playlist_analytics(self):
        pl = repositories.create_playlist(
            Playlist(
                playlist_id=0,
                youtube_playlist_id="PL_EMPTY",
                playlist_name="Empty Playlist",
                description="No tracks",
                imported_at=self.now,
                updated_at=self.now,
            )
        )

        result = analyze_playlist(pl.playlist_id)
        self.assertEqual(result.total_tracks, 0)
        self.assertEqual(result.total_duration_seconds, 0)
        self.assertEqual(result.formatted_duration, "0m")
        self.assertIsNone(result.top_artist)
        self.assertIsNone(result.top_genre)
        self.assertIsNone(result.top_language)
        self.assertIsNone(result.top_mood)
        self.assertIsNone(result.top_era)

    def test_invalid_playlist_id_raises_value_error(self):
        with self.assertRaises(ValueError):
            analyze_playlist(0)
        with self.assertRaises(ValueError):
            analyze_playlist(-5)


if __name__ == "__main__":
    unittest.main()
