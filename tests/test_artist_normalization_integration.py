"""
tests/test_artist_normalization_integration.py

Comprehensive automated tests for PMIS 2.0 Complete Artist Entity Normalization Integration.
"""

import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import sqlite3
import pytest
from datetime import datetime, timezone

from database import repositories, database

from database.models import Track, Artist
from pipeline.enricher import split_artists
from analytics.library_analytics import analyze_library


import tempfile
import config

@pytest.fixture(autouse=True)
def clean_db():
    """Ensure an isolated temporary DB schema for each unit test."""
    orig_path = config.SQLITE_DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = os.path.join(tmp_dir, "test_artist_norm.db")
        config.SQLITE_DB_PATH = test_db
        database.initialize_database()
        yield
        config.SQLITE_DB_PATH = orig_path


def _make_track(track_id: int, video_id: str, title: str, artist_str: str) -> Track:
    now = datetime.now(timezone.utc)
    return Track(
        track_id=track_id,
        youtube_video_id=video_id,
        clean_title=title,
        primary_artist=artist_str,
        composer=None,
        release_year=2022,
        era_decade="2020s",
        language="Hindi",
        genre="Bollywood",
        moods=["Romantic"],
        actors_featured=[],
        duration_seconds=240,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        last_enrichment_attempt_at=None,
        last_enrichment_status=None,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# Test 1 — Basic collaboration (&)
# ---------------------------------------------------------------------------
def test_1_basic_collaboration():
    raw_artist = "Rahat Fateh Ali Khan & Momina Mustehsan"
    names = split_artists(raw_artist)
    assert len(names) == 2
    assert names == ["Rahat Fateh Ali Khan", "Momina Mustehsan"]

    t = _make_track(0, "vid_test1", "Afreen Afreen", raw_artist)
    created_t = repositories.create_track(t)
    artists = repositories.set_track_artists(created_t.track_id, names)

    assert len(artists) == 2
    fetched_artists = repositories.get_artists_for_track(created_t.track_id)
    assert len(fetched_artists) == 2
    assert [a.canonical_name for a in fetched_artists] == ["Rahat Fateh Ali Khan", "Momina Mustehsan"]


# ---------------------------------------------------------------------------
# Test 2 — Comma collaboration
# ---------------------------------------------------------------------------
def test_2_comma_collaboration():
    raw_artist = "Sukhwinder Singh, Shreya Ghoshal"
    names = split_artists(raw_artist)
    assert len(names) == 2
    assert names == ["Sukhwinder Singh", "Shreya Ghoshal"]

    t = _make_track(0, "vid_test2", "Haule Haule", raw_artist)
    created_t = repositories.create_track(t)
    artists = repositories.set_track_artists(created_t.track_id, names)
    assert len(artists) == 2


# ---------------------------------------------------------------------------
# Test 3 — Feat collaboration
# ---------------------------------------------------------------------------
def test_3_feat_collaboration():
    raw_artist = "Arijit Singh feat. Shreya Ghoshal"
    names = split_artists(raw_artist)
    assert len(names) == 2
    assert names == ["Arijit Singh", "Shreya Ghoshal"]

    t = _make_track(0, "vid_test3", "Pal", raw_artist)
    created_t = repositories.create_track(t)
    artists = repositories.set_track_artists(created_t.track_id, names)
    assert len(artists) == 2


# ---------------------------------------------------------------------------
# Test 4 — False positives protection
# ---------------------------------------------------------------------------
def test_4_false_positives():
    inputs = ["Xxxtentacion", "Raxx", "The xx"]
    for inp in inputs:
        res = split_artists(inp)
        assert len(res) == 1, f"Expected 1 artist for '{inp}', got {res}"
        assert res[0] == inp


# ---------------------------------------------------------------------------
# Test 5 — Artist aggregation
# ---------------------------------------------------------------------------
def test_5_artist_aggregation():
    t1 = _make_track(0, "vid_agg1", "Song 1", "Sonu Nigam, Alka Yagnik")
    t2 = _make_track(0, "vid_agg2", "Song 2", "Sonu Nigam")

    c1 = repositories.create_track(t1)
    repositories.set_track_artists(c1.track_id, split_artists(c1.primary_artist))

    c2 = repositories.create_track(t2)
    repositories.set_track_artists(c2.track_id, split_artists(c2.primary_artist))

    counts = repositories.get_artists_with_track_counts()
    count_dict = {a.canonical_name: cnt for a, cnt in counts}

    assert count_dict.get("Sonu Nigam") == 2
    assert count_dict.get("Alka Yagnik") == 1
    assert "Sonu Nigam, Alka Yagnik" not in count_dict


# ---------------------------------------------------------------------------
# Test 6 — Artist search
# ---------------------------------------------------------------------------
def test_6_artist_search():
    t1 = _make_track(0, "vid_search1", "Duet Song", "Sonu Nigam, Alka Yagnik")
    c1 = repositories.create_track(t1)
    repositories.set_track_artists(c1.track_id, split_artists(c1.primary_artist))

    res_alka = repositories.get_tracks_by_artist("Alka Yagnik")
    assert len(res_alka) == 1
    assert res_alka[0].track_id == c1.track_id

    res_sonu = repositories.get_tracks_by_artist("Sonu Nigam")
    assert len(res_sonu) == 1
    assert res_sonu[0].track_id == c1.track_id


# ---------------------------------------------------------------------------
# Test 7 — Artist detail
# ---------------------------------------------------------------------------
def test_7_artist_detail():
    t1 = _make_track(0, "vid_dt1", "Collab Track", "Udit Narayan, Alka Yagnik, Jolly Mukherjee")
    c1 = repositories.create_track(t1)
    repositories.set_track_artists(c1.track_id, split_artists(c1.primary_artist))

    tracks_jolly = repositories.get_tracks_by_artist("Jolly Mukherjee")
    assert len(tracks_jolly) == 1
    assert tracks_jolly[0].clean_title == "Collab Track"


# ---------------------------------------------------------------------------
# Test 8 — Analytics
# ---------------------------------------------------------------------------
def test_8_analytics():
    t1 = _make_track(0, "vid_an1", "Song 1", "Sonu Nigam, Alka Yagnik")
    t2 = _make_track(0, "vid_an2", "Song 2", "Sonu Nigam")

    c1 = repositories.create_track(t1)
    repositories.set_track_artists(c1.track_id, split_artists(c1.primary_artist))

    c2 = repositories.create_track(t2)
    repositories.set_track_artists(c2.track_id, split_artists(c2.primary_artist))

    analytics = analyze_library([c1, c2])
    assert analytics.unique_artists == 2
    assert analytics.artist_track_counts["Sonu Nigam"] == 2
    assert analytics.artist_track_counts["Alka Yagnik"] == 1
    assert "Sonu Nigam, Alka Yagnik" not in analytics.artist_track_counts


# ---------------------------------------------------------------------------
# Test 9 — Existing library repair routine
# ---------------------------------------------------------------------------
def test_9_library_repair():
    collaborations = [
        "Ustad Sultan Khan, K.S. Chithra",
        "Sonu Nigam, Alka Yagnik",
        "Kumar Sanu, Kavita Krishnamurthy",
        "Anuradha Paudwal, Mangal Singh",
        "Udit Narayan, Alka Yagnik, Jolly Mukherjee",
        "Kumar Sanu, Lata Mangeshkar",
        "Vinod Rathod, Alka Yagnik",
        "Arijit Singh & Shreya Ghoshal",
        "Vishal Dadlani feat. Sunidhi Chauhan",
        "Badshah x Yo Yo Honey Singh",
    ]

    for idx, collab in enumerate(collaborations, start=1):
        t = _make_track(0, f"vid_repair_{idx}", f"Track {idx}", collab)
        repositories.create_track(t)

    result = repositories.repair_all_track_artists()
    assert result["repaired_tracks"] == 10
    assert result["total_relationships"] > 20

    all_artists = repositories.get_all_artists()
    names = [a.canonical_name for a in all_artists]

    assert "Sonu Nigam" in names
    assert "Alka Yagnik" in names
    assert "Kumar Sanu" in names
    assert "Kavita Krishnamurthy" in names
    assert "Jolly Mukherjee" in names
    assert "Sonu Nigam, Alka Yagnik" not in names


# ---------------------------------------------------------------------------
# Test 10 — UI verification
# ---------------------------------------------------------------------------
def test_10_ui_artist_aggregation():
    t1 = _make_track(0, "vid_ui1", "Collab 1", "Sonu Nigam, Alka Yagnik")
    c1 = repositories.create_track(t1)
    repositories.set_track_artists(c1.track_id, split_artists(c1.primary_artist))

    mapping = repositories.get_artists_for_tracks([c1.track_id])
    assert len(mapping[c1.track_id]) == 2
    artist_names = [a.canonical_name for a in mapping[c1.track_id]]
    assert "Sonu Nigam" in artist_names
    assert "Alka Yagnik" in artist_names
    assert "Sonu Nigam, Alka Yagnik" not in artist_names

