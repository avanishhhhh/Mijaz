"""
tests/test_indexer_json_import.py

Regression test for indexer persistence: ensures field_provenance values with
lists or dicts can be serialized with `json.dumps` during playlist indexing without
raising NameError: name 'json' is not defined.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from unittest.mock import patch

from database.database import initialize_database, connection_scope
from database.repositories import get_track_by_youtube_video_id, get_field_provenance
from pipeline.fetcher import RawPlaylist, RawTrack
from pipeline.enricher import EnrichedTrack
from pipeline.indexer import index_playlist


def test_index_playlist_with_list_and_dict_field_provenance(tmp_path: Path):
    """Verify index_playlist handles list and dict field_provenance values using json.dumps."""
    test_db = tmp_path / "test_indexer_json.db"
    
    with patch("config.SQLITE_DB_PATH", test_db):
        initialize_database()
        
        raw_track = RawTrack(
            youtube_video_id="test_json_vid_001",
            position=1,
            raw_title="Test JSON Track",
            source_url="https://youtube.com/watch?v=test_json_vid_001",
        )
        
        raw_playlist = RawPlaylist(
            youtube_playlist_id="PL_JSON_TEST",
            playlist_name="JSON Serialization Test Playlist",
            description="Testing json serialization in indexer",
            tracks=[raw_track],
        )
        
        enriched_track = EnrichedTrack(
            youtube_video_id="test_json_vid_001",
            clean_title="Test JSON Track",
            youtube_url="https://youtube.com/watch?v=test_json_vid_001",
            primary_artist="Test Artist",
            genre="Pop",
            field_provenance={
                "moods": {"value": ["Upbeat", "Energetic"], "source": "llm", "confidence": 0.85},
                "metadata_dict": {"value": {"subgenre": "Dance Pop"}, "source": "llm", "confidence": 0.75},
            },
        )
        
        persisted_playlist = index_playlist(raw_playlist, [enriched_track])
        
        assert persisted_playlist is not None
        assert persisted_playlist.youtube_playlist_id == "PL_JSON_TEST"
        
        track = get_track_by_youtube_video_id("test_json_vid_001")
        assert track is not None
        assert track.track_id > 0
        
        moods_prov = get_field_provenance(track.track_id, "moods")
        assert moods_prov is not None
        assert moods_prov.value == '["Upbeat", "Energetic"]'
        
        dict_prov = get_field_provenance(track.track_id, "metadata_dict")
        assert dict_prov is not None
        assert dict_prov.value == '{"subgenre": "Dance Pop"}'
