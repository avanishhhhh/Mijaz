"""
tests/test_ai_dj_phase2.py

Unit tests for AI DJ Phase 2:
- Track acoustic energy score computation
- Auto-Flow Energy Progression sorting (Warmup -> Peak -> Cooldown)
- Multi-turn conversational playlist refinement ("Talk to the DJ")
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from database.models import Track
import intelligence.ai_dj as ai_dj
from intelligence.ai_dj import (
    DJTrackItem,
    DJCurationResult,
    calculate_track_energy,
    auto_flow_sort,
    refine_studio_playlist,
)
from intelligence.query_parser import ParsedQuery


def _make_track(vid: str, title: str, moods: list[str], t_type: str = "original", duration: int = 240) -> Track:
    now = datetime.now(timezone.utc)
    return Track(
        track_id=1,
        youtube_video_id=vid,
        clean_title=title,
        youtube_url=f"https://youtube.com/watch?v={vid}",
        created_at=now,
        updated_at=now,
        moods=moods,
        track_type=t_type,
        duration_seconds=duration,
        primary_artist="Artist",
        composer="Composer",
    )


def test_calculate_track_energy():
    """Verify energy calculation matches mood intensity and track type."""
    dance_track = _make_track("v1", "Party Hit", ["Dance", "High Energy"], t_type="remix")
    energy_dance = calculate_track_energy(dance_track)
    assert energy_dance >= 85, f"Expected high energy >= 85, got {energy_dance}"

    soulful_track = _make_track("v2", "Soul Ballad", ["Soulful", "Romantic"], t_type="original")
    energy_soulful = calculate_track_energy(soulful_track)
    assert 40 <= energy_soulful <= 65, f"Expected mid energy, got {energy_soulful}"

    lofi_track = _make_track("v3", "Lofi Chill", ["Acoustic", "Lofi"], t_type="lofi")
    energy_lofi = calculate_track_energy(lofi_track)
    assert energy_lofi <= 35, f"Expected low energy <= 35, got {energy_lofi}"


def test_auto_flow_sort_energy_arc():
    """Verify auto_flow_sort sequences tracks into Warmup -> Peak -> Cooldown."""
    items = [
        DJTrackItem(track=_make_track("v1", "Peak Anthem", ["Dance"]), score=0.9, rank=1, match_reason="Dual", anecdote="", energy=95),
        DJTrackItem(track=_make_track("v2", "Chill Outro", ["Lofi"]), score=0.8, rank=2, match_reason="Dual", anecdote="", energy=25),
        DJTrackItem(track=_make_track("v3", "Warmup Groove", ["Upbeat"]), score=0.85, rank=3, match_reason="Dual", anecdote="", energy=70),
        DJTrackItem(track=_make_track("v4", "Peak Adrenaline", ["High Energy"]), score=0.92, rank=4, match_reason="Dual", anecdote="", energy=92),
    ]

    sorted_flow = auto_flow_sort(items)
    assert len(sorted_flow) == 4

    # Cooldown should be at the end (lowest energy)
    assert sorted_flow[-1].energy == 25
    assert sorted_flow[-1].track.clean_title == "Chill Outro"

    # Peak tracks should be in the middle
    middle_energies = [it.energy for it in sorted_flow[1:3]]
    assert all(e >= 70 for e in middle_energies)


def test_refine_studio_playlist():
    """Verify multi-turn refinement combines previous query with user tweak."""
    t1 = _make_track("v1", "Zinda", ["Inspirational"])
    initial_res = DJCurationResult(
        query="workout tracks",
        parsed_query=ParsedQuery(original_query="workout tracks", semantic_query="workout tracks"),
        dj_intro="High energy mix.",
        suggested_title="Workout Mix",
        tracks=[DJTrackItem(track=t1, score=0.9, rank=1, match_reason="Dual", anecdote="", energy=82)],
        total_duration_seconds=240,
        target_duration_minutes=30,
        dominant_mood="Inspirational",
    )

    with patch("intelligence.ai_dj.curate_studio_playlist") as mock_curate:
        mock_curate.return_value = DJCurationResult(
            query="workout tracks, but add Shah Rukh Khan songs",
            parsed_query=ParsedQuery(original_query="...", semantic_query="..."),
            dj_intro="Updated with SRK classics.",
            suggested_title="SRK Workout Mix",
            tracks=[DJTrackItem(track=t1, score=0.95, rank=1, match_reason="Dual", anecdote="", energy=85)],
            total_duration_seconds=240,
            target_duration_minutes=30,
            dominant_mood="Inspirational",
        )

        refined = refine_studio_playlist(
            current_result=initial_res,
            tweak_prompt="add Shah Rukh Khan songs",
        )

        mock_curate.assert_called_once()
        call_args = mock_curate.call_args[1]
        assert "add Shah Rukh Khan songs" in call_args["user_prompt"]
        assert "Adjusted to 'add Shah Rukh Khan songs'" in refined.dj_intro
