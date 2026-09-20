"""
tests/test_dynamic_mixes.py

Unit tests for /api/intelligence/dynamic-mixes API endpoint.
"""

import os
import tempfile
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

import config
from database.database import initialize_database
from api.main import app
import database.repositories as repositories
from database.models import Track

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_test_database():
    """Fixture providing isolated temporary SQLite database."""
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_dynamic_mixes.db")
        config.SQLITE_DB_PATH = test_db
        initialize_database()
        yield
        config.SQLITE_DB_PATH = orig_path


def test_dynamic_mixes_endpoint():
    """Verify that /api/intelligence/dynamic-mixes returns 3 dynamic mixes with tracks."""
    now = datetime.now(timezone.utc)
    t1 = Track(
        track_id=0,
        youtube_video_id="vid_101",
        clean_title="Tum Hi Ho",
        youtube_url="https://www.youtube.com/watch?v=vid_101",
        primary_artist="Arijit Singh",
        composer="Mithoon",
        release_year=2013,
        era_decade="2010s",
        language="Hindi",
        genre="Romantic",
        moods=["Emotional", "Chill"],
        duration_seconds=260,
        bpm=80,
        spectral_centroid=1200.0,
        created_at=now,
        updated_at=now,
    )
    t2 = Track(
        track_id=0,
        youtube_video_id="vid_102",
        clean_title="Channa Mereya",
        youtube_url="https://www.youtube.com/watch?v=vid_102",
        primary_artist="Arijit Singh",
        composer="Pritam",
        release_year=2016,
        era_decade="2010s",
        language="Hindi",
        genre="Romantic",
        moods=["Melancholic", "Soulful"],
        duration_seconds=290,
        bpm=85,
        spectral_centroid=1400.0,
        created_at=now,
        updated_at=now,
    )
    t3 = Track(
        track_id=0,
        youtube_video_id="vid_103",
        clean_title="Jai Ho",
        youtube_url="https://www.youtube.com/watch?v=vid_103",
        primary_artist="A.R. Rahman",
        composer="A.R. Rahman",
        release_year=2008,
        era_decade="2000s",
        language="Hindi",
        genre="Dance",
        moods=["Energetic", "Pumping"],
        duration_seconds=230,
        bpm=135,
        spectral_centroid=2800.0,
        created_at=now,
        updated_at=now,
    )

    repositories.create_track(t1)
    repositories.create_track(t2)
    repositories.create_track(t3)

    res = client.get("/api/intelligence/dynamic-mixes")
    assert res.status_code == 200
    data = res.json()
    assert "mixes" in data
    mixes = data["mixes"]
    assert len(mixes) == 3

    # Check Mix 1 (Artist Spotlight)
    assert mixes[0]["id"] == "artist_spotlight"
    assert "Arijit Singh" in mixes[0]["title"]
    assert len(mixes[0]["tracks"]) >= 1

    # Check Mix 2 (Signature Vibe)
    assert mixes[1]["id"] == "signature_vibe"
    assert len(mixes[1]["tracks"]) >= 1

    # Check Mix 3 (Nostalgia Era or Energy)
    assert mixes[2]["id"] in ["nostalgia_era", "high_energy", "chill_sanctuary", "vault_discoveries"]
    assert len(mixes[2]["tracks"]) >= 1
