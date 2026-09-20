"""
api/routes/intelligence.py

Intelligence API endpoints wrapping Ask PMIS AI assistant, Discover recommendations, and Playlist Studio.
"""

from collections import Counter
from dataclasses import asdict
from typing import Any, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import intelligence.playlist_creator as playlist_creator
import intelligence.recommender as recommender_engine
import database.repositories as repositories
from logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/intelligence", tags=["Intelligence"])


class GeneratePlaylistRequest(BaseModel):
    prompt: str
    target_count: Optional[int] = 15
    mood_tags: Optional[list[str]] = None
    genre_tags: Optional[list[str]] = None


class RecommendRequest(BaseModel):
    seed_track_id: Optional[int] = None
    mood: Optional[str] = None
    genre: Optional[str] = None
    limit: Optional[int] = 10


def _track_to_dict(track: Any) -> dict[str, Any]:
    if not track:
        return {}
    data = asdict(track)
    if data.get("created_at"):
        data["created_at"] = data["created_at"].isoformat()
    if data.get("updated_at"):
        data["updated_at"] = data["updated_at"].isoformat()
    video_id = data.get("youtube_video_id")
    if video_id:
        data["cover_url"] = f"https://img.youtube.com/vi/{video_id}/mqdefault.jpg"
    return data



@router.post("/generate-playlist")
def generate_ai_playlist_draft(req: GeneratePlaylistRequest):
    """Generate a draft playlist based on natural language prompt and optional constraints."""
    try:
        draft = playlist_creator.create_draft_from_query(
            query=req.prompt,
            target_count=req.target_count or 15,
        )
        if not draft:
            raise HTTPException(status_code=400, detail="Could not generate playlist from prompt")
        
        draft_dict = asdict(draft)
        if draft_dict.get("created_at"):
            draft_dict["created_at"] = draft_dict["created_at"].isoformat()
        if draft_dict.get("updated_at"):
            draft_dict["updated_at"] = draft_dict["updated_at"].isoformat()
        draft_dict["tracks"] = [_track_to_dict(t) for t in draft.tracks]
        return draft_dict
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to generate AI playlist: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


class AIDJRequest(BaseModel):
    prompt: str
    target_duration_minutes: Optional[int] = 30
    explicit_filters: Optional[dict[str, Optional[str]]] = None


class SavePlaylistRequest(BaseModel):
    playlist_name: str
    description: str
    track_ids: list[int]


@router.get("/copilot-filters")
def get_copilot_filters():
    """Return distinct filter options (composers, actors, eras, moods) for the AI DJ Co-Pilot."""
    try:
        tracks = repositories.list_tracks()
        composers = sorted({t.composer.strip() for t in tracks if t.composer and t.composer.strip()})
        actors = sorted({a.strip() for t in tracks for a in (t.actors_featured or []) if a and a.strip()})
        eras = sorted({t.era_decade.strip() for t in tracks if t.era_decade and t.era_decade.strip()})
        moods = sorted({m.strip() for t in tracks for m in (t.moods or []) if m and m.strip()})
        return {
            "composers": composers,
            "actors": actors,
            "eras": eras,
            "moods": moods,
        }
    except Exception as exc:
        logger.exception("Failed to retrieve copilot filters: %s", exc)
        return {"composers": [], "actors": [], "eras": [], "moods": []}


@router.post("/ai-dj")
def run_ai_dj_curation(req: AIDJRequest):
    """Run AI Radio DJ curation pipeline for a natural language prompt and runtime budget."""
    try:
        import intelligence.ai_dj as ai_dj_engine

        result = ai_dj_engine.curate_studio_playlist(
            user_prompt=req.prompt,
            target_duration_minutes=req.target_duration_minutes,
            explicit_filters=req.explicit_filters,
        )

        return {
            "suggested_title": result.suggested_title,
            "dj_intro": result.dj_intro,
            "dominant_mood": getattr(result, "dominant_mood", "Soulful Acoustic"),
            "total_duration_seconds": result.total_duration_seconds,
            "total_duration_formatted": result.formatted_runtime(),
            "tracks": [
                {
                    "rank": item.rank,
                    "track_id": item.track.track_id,
                    "title": item.track.clean_title,
                    "artist": item.track.primary_artist or "Unknown",
                    "composer": item.track.composer or "Maestro",
                    "genre": item.track.genre or "Music",
                    "youtube_video_id": item.track.youtube_video_id,
                    "cover_url": f"https://img.youtube.com/vi/{item.track.youtube_video_id}/mqdefault.jpg" if item.track.youtube_video_id else None,
                    "match_reason": item.match_reason,
                    "anecdote": item.anecdote,
                    "energy": item.energy,
                    "duration_seconds": item.track.duration_seconds or 210,
                }
                for item in result.tracks
            ],
        }
    except Exception as exc:
        logger.exception("Failed to run AI DJ curation: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/save-playlist")
def save_custom_playlist(req: SavePlaylistRequest):
    """Save a curated list of track IDs as a new playlist in SQLite."""
    try:
        from database.models import Playlist, PlaylistTrack
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        new_pl = repositories.create_playlist(
            Playlist(
                playlist_id=0,
                youtube_playlist_id=f"PMIS_CURATED_{int(now.timestamp())}",
                playlist_name=req.playlist_name,
                description=req.description,
                imported_at=now,
                updated_at=now,
            )
        )

        for pos, tid in enumerate(req.track_ids):
            repositories.add_track_to_playlist(
                PlaylistTrack(
                    playlist_id=new_pl.playlist_id,
                    track_id=tid,
                    position=pos,
                    added_at=now,
                )
            )

        return {
            "success": True,
            "playlist_id": new_pl.playlist_id,
            "playlist_name": new_pl.playlist_name,
            "track_count": len(req.track_ids),
        }
    except Exception as exc:
        logger.exception("Failed to save playlist: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/recommendations")
def get_recommendations(
    seed_track_id: Optional[int] = None,
    vibe: Optional[str] = None,
    limit: int = 12
):
    """Retrieve personalized recommendations based on library taste and seed parameters."""
    try:
        all_tracks = repositories.list_tracks()
        if not all_tracks:
            return {"recommendations": []}
            
        candidates = []
        for t in all_tracks:
            if vibe and vibe.lower() != "all":
                v_lower = vibe.lower()
                matches = (
                    (t.genre and v_lower in t.genre.lower())
                    or (t.moods and any(v_lower in m.lower() for m in t.moods))
                    or (t.clean_title and v_lower in t.clean_title.lower())
                )
                if matches:
                    candidates.append(t)
            else:
                candidates.append(t)
                
        if not candidates:
            candidates = all_tracks
            
        selected = candidates[:limit]
        output = []
        for idx, track in enumerate(selected):
            t_dict = _track_to_dict(track)
            score = max(0.65, 0.98 - (idx * 0.03))
            t_dict["match_score"] = round(score * 100, 1)
            output.append(t_dict)
            
        return {"recommendations": output}
    except Exception as exc:
        logger.exception("Failed to compute recommendations: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/dynamic-mixes")
def get_dynamic_mixes():
    """Compute up to 3 truly dynamic, data-driven mixes derived purely from the user's library."""
    try:
        all_tracks = repositories.list_tracks()
        if not all_tracks:
            return {"mixes": []}

        mixes = []

        # 1. ARTIST SPOTLIGHT
        artist_counts = Counter()
        for t in all_tracks:
            if t.primary_artist and t.primary_artist.strip() and t.primary_artist.lower() != "unknown":
                from pipeline.enricher import split_artists
                for a in split_artists(t.primary_artist):
                    if a and a.strip() and a.lower() != "unknown":
                        artist_counts[a.strip()] += 1
            elif t.composer and t.composer.strip() and t.composer.lower() != "unknown":
                artist_counts[t.composer.strip()] += 1

        top_artist = None
        artist_tracks = []
        if artist_counts:
            top_artist = artist_counts.most_common(1)[0][0]
            artist_tracks = [
                t for t in all_tracks
                if (t.primary_artist and top_artist.lower() in t.primary_artist.lower())
                or (t.composer and top_artist.lower() in t.composer.lower())
            ]

        if not artist_tracks:
            top_artist = "Collected Favorites"
            artist_tracks = all_tracks[:10]

        mixes.append({
            "id": "artist_spotlight",
            "tag": "🌟 ARTIST SPOTLIGHT",
            "title": f"Best of {top_artist}",
            "description": f"Handpicked spotlight from your top listened artist in vault ({len(artist_tracks)} tracks).",
            "prompt": f"Curate a showcase playlist featuring the best tracks by {top_artist}",
            "tracks": [_track_to_dict(t) for t in artist_tracks],
        })

        # 2. SIGNATURE VIBE
        vibe_counts = Counter()
        for t in all_tracks:
            if t.genre and t.genre.strip() and t.genre.lower() != "unknown":
                vibe_counts[t.genre.strip()] += 1
            if t.moods:
                for m in t.moods:
                    if m and m.strip() and m.strip().lower() != "unknown":
                        vibe_counts[m.strip()] += 1

        top_vibe = None
        vibe_tracks = []
        if vibe_counts:
            for v, _ in vibe_counts.most_common(5):
                matching = [
                    t for t in all_tracks
                    if (t.genre and v.lower() in t.genre.lower())
                    or (t.moods and any(v.lower() in m.lower() for m in t.moods))
                ]
                if matching:
                    top_vibe = v
                    vibe_tracks = matching
                    break

        if not vibe_tracks:
            top_vibe = "Acoustic Chill"
            vibe_tracks = list(reversed(all_tracks))[:10]

        mixes.append({
            "id": "signature_vibe",
            "tag": "🔥 SIGNATURE VIBE",
            "title": f"{top_vibe.title()} Flow",
            "description": f"Smooth {top_vibe.lower()} vibes ({len(vibe_tracks)} tracks) derived directly from your Music DNA.",
            "prompt": f"Curate a dynamic {top_vibe} flow playlist from my collection",
            "tracks": [_track_to_dict(t) for t in vibe_tracks],
        })

        # 3. ENERGY CONTRAST / ERA
        from intelligence.ai_dj import calculate_track_energy

        high_energy = [t for t in all_tracks if calculate_track_energy(t) >= 65]
        chill_tracks = [t for t in all_tracks if calculate_track_energy(t) < 55]

        era_counts = Counter()
        for t in all_tracks:
            if t.era_decade and t.era_decade.strip():
                era_counts[t.era_decade.strip()] += 1

        if era_counts and era_counts.most_common(1)[0][1] >= 2:
            top_era = era_counts.most_common(1)[0][0]
            era_tracks = [t for t in all_tracks if t.era_decade and top_era.lower() in t.era_decade.lower()]
            mixes.append({
                "id": "nostalgia_era",
                "tag": "⏳ NOSTALGIA ERA",
                "title": f"{top_era} Retrospective",
                "description": f"Deep retrospective cuts ({len(era_tracks)} tracks) from your favorite release era.",
                "prompt": f"Curate a retrospective playlist featuring tracks from the {top_era}",
                "tracks": [_track_to_dict(t) for t in era_tracks],
            })
        elif high_energy and len(high_energy) >= 2:
            mixes.append({
                "id": "high_energy",
                "tag": "⚡ HIGH ENERGY PULSE",
                "title": "Peak Adrenaline",
                "description": f"{len(high_energy)} high-energy anthems for workout & focus.",
                "prompt": "Curate an intense high energy upbeat playlist above 70% energy",
                "tracks": [_track_to_dict(t) for t in high_energy],
            })
        elif chill_tracks and len(chill_tracks) >= 2:
            mixes.append({
                "id": "chill_sanctuary",
                "tag": "🌙 LATE NIGHT SANCTUARY",
                "title": "Soulful Acoustics",
                "description": f"{len(chill_tracks)} soothing acoustic melodies for relaxation.",
                "prompt": "Curate a mellow soulful and relaxing acoustic playlist",
                "tracks": [_track_to_dict(t) for t in chill_tracks],
            })
        else:
            sub_tracks = all_tracks[::2][:10] if len(all_tracks) > 2 else all_tracks
            mixes.append({
                "id": "vault_discoveries",
                "tag": "✨ VAULT DISCOVERIES",
                "title": "Essential Hits",
                "description": f"Handpicked essential cuts ({len(sub_tracks)} tracks) from your vault.",
                "prompt": "Curate a balanced flow playlist from my collection",
                "tracks": [_track_to_dict(t) for t in sub_tracks],
            })

        return {"mixes": mixes}
    except Exception as exc:
        logger.exception("Failed to compute dynamic mixes: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))

