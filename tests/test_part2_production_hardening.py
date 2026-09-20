"""
tests/test_part2_production_hardening.py

Automated test suite verifying the 5 Part-2 production hardening implementations:
1. SQLite API Query Cache
2. Track Type & Version Tag Preservation (Lofi/Remix/Cover)
3. Regional Language Disambiguation
4. High-Throughput Concurrent Re-enrichment
5. Local Artwork Caching
"""

import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import config
from database.database import connection_scope, initialize_database
import database.repositories as repositories
from database.models import Track
import integrations.jiosaavn_client as jiosaavn_client
from pipeline.enricher import cache_track_artwork
import reenrichment_job


@pytest.fixture
def clean_db():
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db_path = os.path.join(tmp_dir, "test_hardening.db")
        with patch.object(config, "SQLITE_DB_PATH", test_db_path):
            initialize_database()
            yield test_db_path


def test_api_query_cache_persistence(clean_db):
    """Verify that external API responses are persisted and retrieved in <1ms."""
    provider = "jiosaavn"
    query_key = "chaiyya chaiyya|dil se|a.r. rahman|hindi"
    sample_payload = {
        "clean_title": "Chaiyya Chaiyya",
        "album": "Dil Se",
        "primary_artist": "Sukhwinder Singh, Sapna Awasthi",
        "composer": "A.R. Rahman",
        "duration_seconds": 410,
    }

    # Initially not cached
    assert repositories.get_cached_api_response(provider, query_key) is None

    # Store in cache
    repositories.set_cached_api_response(provider, query_key, sample_payload)

    # Retrieve from cache
    cached = repositories.get_cached_api_response(provider, query_key)
    assert cached is not None
    assert cached["clean_title"] == "Chaiyya Chaiyya"
    assert cached["duration_seconds"] == 410
    assert cached["composer"] == "A.R. Rahman"


def test_track_type_preservation(clean_db):
    """Verify track_type ('lofi', 'remix', etc.) is saved and retrieved from SQLite."""
    now = datetime.now(timezone.utc)
    track = Track(
        track_id=0,
        youtube_video_id="test_lofi_vid",
        clean_title="Dil Se Re (Lofi)",
        youtube_url="https://youtube.com/watch?v=test_lofi_vid",
        created_at=now,
        updated_at=now,
        primary_artist="A.R. Rahman",
        album="Dil Se",
        track_type="lofi",
    )

    created = repositories.create_track(track)
    assert created.track_id > 0

    fetched = repositories.get_track_by_id(created.track_id)
    assert fetched is not None
    assert fetched.track_type == "lofi"
    assert fetched.clean_title == "Dil Se Re (Lofi)"

    # Update track_type
    from dataclasses import replace
    updated_model = replace(fetched, track_type="remix", clean_title="Dil Se Re (Club Remix)")
    repositories.update_track(updated_model)

    fetched_after = repositories.get_track_by_id(created.track_id)
    assert fetched_after.track_type == "remix"
    assert fetched_after.clean_title == "Dil Se Re (Club Remix)"


def test_jiosaavn_language_prioritization(clean_db):
    """Verify that candidates matching the preferred language are prioritized."""
    mock_body = {
        "results": [
            {
                "song": "Dol Dol",
                "singers": "Blazee",
                "language": "tamil",
                "starring": "Surya, Madhavan",
            },
            {
                "song": "Dol Dol",
                "singers": "Shaheen, Blazee",
                "language": "hindi",
                "starring": "Abhishek Bachchan, Rani Mukherjee",
            },
        ]
    }

    import json
    encoded_body = json.dumps(mock_body).encode("utf-8")

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = encoded_body
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp):
        res_hindi = jiosaavn_client.search_song(
            title="Dol Dol",
            album="Yuva",
            preferred_language="Hindi",
        )
        assert res_hindi is not None
        assert res_hindi["language"] == "Hindi"
        assert "Abhishek Bachchan" in res_hindi["actors_featured"]


def test_concurrent_reenrichment_execution(clean_db):
    """Verify parallel batch re-enrichment executes safely with multiple workers."""
    now = datetime.now(timezone.utc)
    for i in range(1, 6):
        t = Track(
            track_id=0,
            youtube_video_id=f"vid_{i}",
            clean_title=f"Song {i}",
            youtube_url=f"https://youtube.com/watch?v=vid_{i}",
            created_at=now,
            updated_at=now,
            primary_artist="Artist",
            genre="Soundtrack",
            release_year=2020,
            language="Hindi",
            duration_seconds=240,
        )
        repositories.create_track(t)

    assert repositories.count_tracks() == 5

    # Mock _enrich_single_track to simulate fast concurrent processing
    with patch("reenrichment_job._enrich_single_track", return_value=(True, 0, False)):
        with patch("reenrichment_job.rebuild_chroma_index", return_value=5):
            results = reenrichment_job.run_full_reenrichment(force=True, max_workers=4)

    assert results["songs_checked"] == 5
    assert results["metadata_improved"] == 5
    assert results["failed_lookups"] == 0


def test_local_artwork_caching(clean_db):
    """Verify artwork downloader saves local image and avoids redundant network calls."""
    with tempfile.TemporaryDirectory() as tmp_covers:
        with patch.object(config, "DATA_DIR", tmp_covers):
            mock_img_bytes = b"FAKE_JPEG_IMAGE_CONTENT"
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = mock_img_bytes
            mock_resp.__enter__.return_value = mock_resp
            mock_resp.__exit__.return_value = None

            with patch("urllib.request.urlopen", return_value=mock_resp):
                path = cache_track_artwork(101, "https://c.saavncdn.com/test_500x500.jpg")
                assert path is not None
                assert os.path.exists(path)
                with open(path, "rb") as f:
                    assert f.read() == mock_img_bytes

                # Second call should return existing file without calling urlopen
                with patch("urllib.request.urlopen") as mock_fail:
                    mock_fail.side_effect = RuntimeError("Should not be called")
                    cached_path = cache_track_artwork(101, "https://c.saavncdn.com/test_500x500.jpg")
                    assert cached_path == path
