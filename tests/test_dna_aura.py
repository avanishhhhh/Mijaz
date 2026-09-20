"""
tests/test_dna_aura.py

Unit test suite for Music DNA & Audio Aura Engine:
- Audio Aura color mapping and title synthesis
- Anomaly track detection (outlier calculation)
- Maestro monopoly calculation
- Zero club detection
"""

import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from analytics.dna_aura import compute_audio_aura, detect_superlatives
from database.models import Track


def test_compute_audio_aura():
    """Verify Audio Aura computes correct colors and title from track moods."""
    now = datetime.now(timezone.utc)
    tracks = [
        Track(
            track_id=1,
            youtube_video_id="v1",
            clean_title="Workout Song 1",
            youtube_url="...",
            moods=["Energetic", "Workout"],
            created_at=now,
            updated_at=now,
            duration_seconds=200,
        ),
        Track(
            track_id=2,
            youtube_video_id="v2",
            clean_title="Workout Song 2",
            youtube_url="...",
            moods=["Energetic", "Workout"],
            created_at=now,
            updated_at=now,
            duration_seconds=220,
        ),
        Track(
            track_id=3,
            youtube_video_id="v3",
            clean_title="Soul Song 1",
            youtube_url="...",
            moods=["Soulful"],
            created_at=now,
            updated_at=now,
            duration_seconds=180,
        ),
    ]

    aura = compute_audio_aura(tracks)
    assert aura.primary_mood in ["Energetic", "Workout"]
    assert "radial-gradient" in aura.gradient_css
    assert aura.avg_energy > 0
    assert len(aura.vibe_title) > 0


def test_detect_superlatives_anomaly_and_monopoly():
    """Verify anomaly detection and composer monopoly calculation."""
    now = datetime.now(timezone.utc)
    # 3 High energy tracks by Rahman, 1 slow acoustic track by Mithoon
    tracks = [
        Track(
            track_id=1,
            youtube_video_id="v1",
            clean_title="Fast Rahman 1",
            youtube_url="...",
            composer="A.R. Rahman",
            moods=["Dance", "Energetic"],
            created_at=now,
            updated_at=now,
            duration_seconds=200,
        ),
        Track(
            track_id=2,
            youtube_video_id="v2",
            clean_title="Fast Rahman 2",
            youtube_url="...",
            composer="A.R. Rahman",
            moods=["Dance", "Energetic"],
            created_at=now,
            updated_at=now,
            duration_seconds=210,
        ),
        Track(
            track_id=3,
            youtube_video_id="v3",
            clean_title="Fast Rahman 3",
            youtube_url="...",
            composer="A.R. Rahman",
            moods=["Dance", "Energetic"],
            created_at=now,
            updated_at=now,
            duration_seconds=220,
        ),
        Track(
            track_id=4,
            youtube_video_id="v4",
            clean_title="Slow Mithoon Ballad",
            youtube_url="...",
            composer="Mithoon",
            moods=["Soulful", "Acoustic"],
            created_at=now,
            updated_at=now,
            duration_seconds=300,
        ),
    ]

    res = detect_superlatives(tracks)
    # Rahman has 3 out of 4 = 75%
    assert res.maestro_name == "A.R. Rahman"
    assert res.maestro_percentage == 75
    assert "A.R. Rahman took a sabbatical" in res.maestro_explanation

    # The anomaly is the slow track
    assert res.anomaly_track is not None
    assert res.anomaly_track.clean_title == "Slow Mithoon Ballad"
    assert "emotional breather" in res.anomaly_reason

    # Zero club should detect Rap or Arijit missing
    assert "Rap" in res.zero_club_items
