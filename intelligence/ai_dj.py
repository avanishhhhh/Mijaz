"""
intelligence/ai_dj.py

Core AI Natural Language Playlist Studio ("Ask PMIS") Engine for PMIS 2.0.

Translates freeform conversational prompts into tailored studio playlists using:
1. Dynamic anchor parsing (composers, singers, cast, eras, moods, sub-genres)
2. Hybrid ChromaDB vector + metadata candidate retrieval and ranking
3. Smart runtime budgeting matching user duration preferences (e.g. 15, 30, 45, 60 mins)
4. Multi-turn conversational refinement ("Talk to the DJ")
5. Visual energy calculation and Auto-Flow energy progression sorting
6. AI Radio DJ storytelling (creative monologue intro + track cultural anecdotes)
7. Direct persistence to authoritative PMIS SQLite playlists
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

import config
from database.models import Playlist, PlaylistTrack, Track
import database.repositories as repositories
import integrations.openai_client as openai_client
from intelligence.query_parser import ParsedQuery, parse_query
from intelligence.ranking import rank_candidates
from intelligence.recommender import Recommendation, recommend
from intelligence.retrieval import retrieve
from logger import get_logger

logger = get_logger(__name__)


from intelligence.audio_analyzer import is_camelot_compatible


def calculate_track_energy(track: Track) -> int:
    """Calculate an acoustic energy score (15 to 99) for a track based on its metadata, type, and audio signal data."""
    moods = [m.lower().strip() for m in (track.moods or [])]
    genre = (track.genre or "").lower()
    t_type = (getattr(track, "track_type", None) or "").lower()

    # If audio signal data (BPM and Spectral Centroid) is available, use it for exact physical energy calculation
    if track.bpm and track.bpm > 0:
        # Scale BPM (60 BPM -> 25 energy, 140+ BPM -> 95 energy)
        bpm_energy = max(20, min(98, int((track.bpm - 50) * 0.85 + 25)))
        if track.spectral_centroid and track.spectral_centroid > 0:
            # High spectral centroid = brighter/more energetic sound
            centroid_mod = 5 if track.spectral_centroid > 2500 else (-5 if track.spectral_centroid < 1500 else 0)
            bpm_energy += centroid_mod
        return max(15, min(99, bpm_energy))

    # Fallback to metadata-based energy estimation
    base_energy = 60
    if any(m in moods for m in ["dance", "energetic", "high energy", "workout", "party", "adrenaline", "pumping"]):
        base_energy = 92
    elif any(m in moods for m in ["inspirational", "triumphant", "rock", "motivational", "powerful"]):
        base_energy = 82
    elif any(m in moods for m in ["upbeat", "joyful", "happy"]):
        base_energy = 72
    elif any(m in moods for m in ["romantic", "sufi", "devotional"]):
        base_energy = 54
    elif any(m in moods for m in ["soulful", "melancholic", "sad", "emotional"]):
        base_energy = 44
    elif any(m in moods for m in ["acoustic", "chill", "lofi", "unplugged", "ambient"]):
        base_energy = 28

    # Genre modifiers
    if "rock" in genre or "dance" in genre or "electronic" in genre:
        base_energy += 6
    elif "acoustic" in genre or "classical" in genre or "ghazal" in genre:
        base_energy -= 8

    # Track type modifiers
    if t_type in ["remix", "mashup", "club"]:
        base_energy += 8
    elif t_type in ["lofi", "acoustic", "unplugged", "chill"]:
        base_energy -= 12

    return max(15, min(99, base_energy))


@dataclass(frozen=True)
class DJTrackItem:
    """A track included in the AI curated playlist with its score and storytelling."""

    track: Track
    score: float
    rank: int
    match_reason: str
    anecdote: str
    energy: int = 60


@dataclass
class DJCurationResult:
    """Authoritative result of an AI DJ playlist curation session."""

    query: str
    parsed_query: ParsedQuery
    dj_intro: str
    suggested_title: str
    tracks: list[DJTrackItem]
    total_duration_seconds: int
    target_duration_minutes: int | None
    dominant_mood: str

    def formatted_runtime(self) -> str:
        """Format total playlist duration in M:SS or H:MM:SS."""
        secs = self.total_duration_seconds
        mins = secs // 60
        rem_s = secs % 60
        if mins >= 60:
            hrs = mins // 60
            rem_m = mins % 60
            return f"{hrs}h {rem_m:02d}m"
        return f"{mins} mins {rem_s:02d} secs"


def auto_flow_sort(items: list[DJTrackItem]) -> list[DJTrackItem]:
    """Sort tracks into a DJ Energy Arc: Warmup -> Peak Adrenaline -> Smooth Cooldown.

    Considers Camelot Wheel key compatibility when audio keys are present.
    """
    if len(items) <= 2:
        return list(items)

    # Sort tracks by energy ascending
    sorted_by_energy = sorted(items, key=lambda x: x.energy)

    # Divide into Warmup, Peak, and Cooldown
    n = len(items)
    n_cooldown = max(1, n // 4)
    n_warmup = max(1, (n - n_cooldown) // 3)

    cooldown_tracks = sorted_by_energy[:n_cooldown]  # Lowest energy
    remaining = sorted_by_energy[n_cooldown:]

    warmup_tracks = remaining[:n_warmup]  # Mid energy
    peak_tracks = sorted(remaining[n_warmup:], key=lambda x: x.energy, reverse=True)  # Highest energy

    # Apply Camelot Key Harmonic Smoothing on Peak Tracks if available
    if any(it.track.camelot_key for it in peak_tracks):
        smoothed_peak = [peak_tracks[0]]
        unplaced = peak_tracks[1:]
        while unplaced:
            curr_key = smoothed_peak[-1].track.camelot_key
            best_next_idx = 0
            for idx, candidate in enumerate(unplaced):
                if is_camelot_compatible(curr_key, candidate.track.camelot_key):
                    best_next_idx = idx
                    break
            smoothed_peak.append(unplaced.pop(best_next_idx))
        peak_tracks = smoothed_peak

    flow = warmup_tracks + peak_tracks + cooldown_tracks

    # Re-index ranks
    reindexed: list[DJTrackItem] = []
    for idx, it in enumerate(flow, start=1):
        reindexed.append(
            DJTrackItem(
                track=it.track,
                score=it.score,
                rank=idx,
                match_reason=it.match_reason,
                anecdote=it.anecdote,
                energy=it.energy,
            )
        )
    return reindexed



# ---------------------------------------------------------------------------
# OpenAI Structured Schema for AI DJ Storytelling
# ---------------------------------------------------------------------------

DJ_STORYTELLING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "suggested_title": {
            "type": "string",
            "description": "Catchy, evocative title for this curated playlist (e.g. 'Rahman 90s High-Voltage Workout')",
        },
        "dj_intro": {
            "type": "string",
            "description": "Enthusiastic 2-3 sentence Radio DJ monologue introducing the playlist vibe, artist themes, and musical journey.",
        },
        "track_insights": {
            "type": "array",
            "description": "List of 1-sentence cultural or musical insights for each track.",
            "items": {
                "type": "object",
                "properties": {
                    "clean_title": {"type": "string"},
                    "anecdote": {
                        "type": "string",
                        "description": "A 1-sentence punchy cultural insight, trivia, or musical reason why this track belongs in this mix.",
                    },
                },
                "required": ["clean_title", "anecdote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["suggested_title", "dj_intro", "track_insights"],
    "additionalProperties": False,
}


def _generate_fallback_storytelling(
    query: str,
    parsed_query: ParsedQuery,
    selected_tracks: list[Track],
) -> tuple[str, str, dict[str, str]]:
    """Synthesize high-quality fallback DJ intro and anecdotes if OpenAI is offline."""
    composer_str = parsed_query.composer or "legendary maestros"
    mood_str = ", ".join(parsed_query.moods) if parsed_query.moods else "dynamic"

    title_words = [w.capitalize() for w in query.split() if len(w) > 2][:4]
    suggested_title = " ".join(title_words) + " Mix" if title_words else "PMIS Curated Studio Mix"

    dj_intro = (
        f"Welcome to your custom studio session curated around '{query}'. "
        f"Featuring the sonic brilliance of {composer_str} with {mood_str} vibes, "
        f"this handpicked flow is engineered for an uninterrupted musical experience."
    )

    anecdotes: dict[str, str] = {}
    for t in selected_tracks:
        comp = f"composed by {t.composer}" if t.composer else "a standout classic"
        singers = f"featuring {t.primary_artist}" if t.primary_artist else ""
        film = f"from {t.album}" if t.album else ""
        year = f"({t.release_year})" if t.release_year else ""
        anecdote = f"An iconic anthem {comp} {singers} {film} {year}.".replace("  ", " ").strip()
        anecdotes[t.clean_title.lower()] = anecdote

    return suggested_title, dj_intro, anecdotes


def curate_studio_playlist(
    user_prompt: str,
    target_duration_minutes: int | None = None,
    explicit_filters: dict[str, str | None] | None = None,
) -> DJCurationResult:
    """Translate natural language prompt into a curated studio playlist with real durations & DJ commentary."""
    clean_prompt = user_prompt.strip()
    if not clean_prompt:
        raise ValueError("User prompt cannot be empty.")

    logger.info("Starting AI DJ curation for prompt=%r (target_duration=%s mins)", clean_prompt, target_duration_minutes)

    # 1. Parse structured query intent
    parsed_query = parse_query(clean_prompt)

    # Apply any explicit Co-Pilot filters
    if explicit_filters:
        composer_val = explicit_filters.get("composer")
        artist_val = explicit_filters.get("artist")
        actor_val = explicit_filters.get("actor")
        era_val = explicit_filters.get("era")
        mood_val = explicit_filters.get("mood")

        updates: dict[str, Any] = {}
        if composer_val and composer_val.strip():
            updates["composer"] = composer_val.strip()
        if artist_val and artist_val.strip():
            updates["artist"] = artist_val.strip()
        if era_val and era_val.strip():
            updates["era_decade"] = era_val.strip()
        if actor_val and actor_val.strip():
            updates["actors_featured"] = [actor_val.strip()]
        if mood_val and mood_val.strip():
            updates["moods"] = [mood_val.strip()]

        if updates:
            parsed_query = replace(parsed_query, **updates)

    # 2. Retrieve candidates from SQLite + ChromaDB
    candidates = retrieve(parsed_query, limit=None)

    if not candidates:
        logger.warning("No candidates retrieved for query: %s", clean_prompt)
        return DJCurationResult(
            query=clean_prompt,
            parsed_query=parsed_query,
            dj_intro="We couldn't find tracks matching that exact description in your library. Try expanding your search or adjusting the Co-Pilot filters!",
            suggested_title="Custom Mix",
            tracks=[],
            total_duration_seconds=0,
            target_duration_minutes=target_duration_minutes,
            dominant_mood="General",
        )

    # 3. Rank and produce recommendations based on similarity score threshold (min_score >= 0.35)
    ranked = rank_candidates(candidates, parsed_query, limit=None)
    recommendations: list[Recommendation] = recommend(ranked, min_score=0.35, limit=None)

    # 4. Smart Runtime Budgeting
    selected_recs: list[Recommendation] = []
    accumulated_seconds = 0

    if target_duration_minutes and target_duration_minutes > 0:
        target_seconds = target_duration_minutes * 60
        for rec in recommendations:
            dur = rec.track.duration_seconds or 210  # fallback 3.5 mins
            selected_recs.append(rec)
            accumulated_seconds += dur
            if accumulated_seconds >= target_seconds:
                break
        # Ensure at least 3 tracks if available
        if len(selected_recs) < 3 and len(recommendations) >= 3:
            for rec in recommendations[len(selected_recs):3]:
                selected_recs.append(rec)
                accumulated_seconds += (rec.track.duration_seconds or 210)
    else:
        # No Limit: return all available recommendations meeting similarity threshold
        selected_recs = list(recommendations)
        accumulated_seconds = sum((r.track.duration_seconds or 210) for r in selected_recs)

    selected_tracks = [r.track for r in selected_recs]

    # Calculate dominant mood
    all_moods = [m for t in selected_tracks for m in (t.moods or [])]
    dominant_mood = "Eclectic"
    if all_moods:
        from collections import Counter
        dominant_mood = Counter(all_moods).most_common(1)[0][0]

    # 5. AI DJ Storytelling & Anecdotes
    suggested_title = "Studio Curated Mix"
    dj_intro = ""
    anecdotes: dict[str, str] = {}

    system_prompt = (
        "You are an elite, warm, and highly knowledgeable Radio DJ and Music Producer for PMIS. "
        "Your task is to review a curated playlist of tracks and provide:\n"
        "1. A catchy, creative title for the playlist.\n"
        "2. An energetic, insightful 2-3 sentence Radio DJ monologue introducing the musical vibe and journey.\n"
        "3. A single punchy, 1-sentence cultural or musical anecdote for each track explaining why it fits this mood."
    )

    spotlight_tracks = selected_tracks[:15]
    track_summaries = [
        f"- '{t.clean_title}' by {t.primary_artist or 'Unknown'} (Film: {t.album or 'Single'}, Composer: {t.composer or 'Unknown'}, Cast: {', '.join(t.actors_featured[:2])}, Moods: {', '.join(t.moods[:2])})"
        for t in spotlight_tracks
    ]

    user_input = (
        f"User Request: '{clean_prompt}'\n"
        f"Target Runtime: {target_duration_minutes or 'Flexible'} minutes\n"
        f"Total Matching Tracks: {len(selected_tracks)}\n"
        f"Key Spotlight Tracks:\n" + "\n".join(track_summaries)
    )

    try:
        model = openai_client.get_query_parsing_model()
        response_dict = openai_client.generate_structured_response(
            model=model,
            system_prompt=system_prompt,
            user_input=user_input,
            response_schema=DJ_STORYTELLING_SCHEMA,
            schema_name="dj_storytelling",
        )
        suggested_title = response_dict.get("suggested_title", "Studio Curated Mix")
        dj_intro = response_dict.get("dj_intro", "")
        for item in response_dict.get("track_insights", []):
            if "clean_title" in item and "anecdote" in item:
                anecdotes[item["clean_title"].strip().lower()] = item["anecdote"]
    except Exception as exc:
        logger.warning("OpenAI DJ storytelling failed, generating high-quality deterministic fallback: %s", exc)
        suggested_title, dj_intro, anecdotes = _generate_fallback_storytelling(
            clean_prompt, parsed_query, selected_tracks
        )

    # 6. Assemble DJTrackItems with energy ratings
    dj_items: list[DJTrackItem] = []
    for idx, rec in enumerate(selected_recs, start=1):
        t = rec.track
        anecdote = anecdotes.get(t.clean_title.strip().lower())
        if not anecdote:
            anecdote = f"Featuring {t.primary_artist or 'stellar vocals'} with {t.genre or 'soundtrack'} composition."

        reason_str = "Dual-Source Match"
        if rec.reasons:
            clean_reasons = [r.replace("_", " ").title() for r in rec.reasons[:2]]
            reason_str = " • ".join(clean_reasons)

        energy = calculate_track_energy(t)

        dj_items.append(
            DJTrackItem(
                track=t,
                score=rec.score,
                rank=idx,
                match_reason=reason_str,
                anecdote=anecdote,
                energy=energy,
            )
        )

    return DJCurationResult(
        query=clean_prompt,
        parsed_query=parsed_query,
        dj_intro=dj_intro,
        suggested_title=suggested_title,
        tracks=dj_items,
        total_duration_seconds=accumulated_seconds,
        target_duration_minutes=target_duration_minutes,
        dominant_mood=dominant_mood,
    )


def refine_studio_playlist(
    current_result: DJCurationResult,
    tweak_prompt: str,
    target_duration_minutes: int | None = None,
    explicit_filters: dict[str, str | None] | None = None,
) -> DJCurationResult:
    """Refine an existing DJ playlist using conversational follow-up instruction ("Talk to the DJ")."""
    clean_tweak = tweak_prompt.strip()
    if not clean_tweak:
        return current_result

    # Combine original query with tweak
    composite_prompt = f"{current_result.query}, but {clean_tweak}"
    duration_to_use = target_duration_minutes or current_result.target_duration_minutes

    logger.info("Refining DJ playlist with tweak: %r (original: %r)", clean_tweak, current_result.query)
    refined = curate_studio_playlist(
        user_prompt=composite_prompt,
        target_duration_minutes=duration_to_use,
        explicit_filters=explicit_filters,
    )

    # Prefix DJ intro indicating adaptation
    refined.dj_intro = f"Adjusted to '{clean_tweak}': {refined.dj_intro}"
    return refined


def save_curated_playlist(
    name: str,
    description: str,
    tracks: list[Track],
) -> Playlist:
    """Save the curated studio playlist directly into SQLite database and return Playlist entity."""
    clean_name = name.strip() if name else "AI Curated Studio Mix"
    clean_desc = description.strip() if description else "Curated by Ask PMIS"

    now = datetime.now(timezone.utc)
    yt_id = f"PMIS_AI_{uuid.uuid4().hex[:8].upper()}"

    playlist = Playlist(
        playlist_id=0,
        youtube_playlist_id=yt_id,
        playlist_name=clean_name,
        description=clean_desc,
        imported_at=now,
        updated_at=now,
    )

    created_playlist = repositories.create_playlist(playlist)

    for idx, track in enumerate(tracks):
        pt = PlaylistTrack(
            playlist_id=created_playlist.playlist_id,
            track_id=track.track_id,
            position=idx,
            added_at=now,
        )
        repositories.add_track_to_playlist(pt)

    logger.info(
        "Successfully saved AI curated playlist id=%d (%s) with %d tracks",
        created_playlist.playlist_id,
        created_playlist.playlist_name,
        len(tracks),
    )

    return created_playlist
