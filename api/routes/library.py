"""
api/routes/library.py

Library API endpoints wrapping database.repositories for Tracks, Playlists, Artists, and Genres.
"""

import time
import urllib.request
from typing import Any, Optional
from dataclasses import asdict
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import database.repositories as repositories
from logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/library", tags=["Library"])

_AUDIO_STREAM_CACHE: dict[str, tuple[str, float]] = {}
_STREAM_CACHE_TTL: float = 14400.0  # 4 hours


def _get_direct_audio_stream_url(video_id: str) -> str:
    """Extract direct audio-only stream URL using yt-dlp with in-memory caching."""
    now = time.time()
    if video_id in _AUDIO_STREAM_CACHE:
        cached_url, ts = _AUDIO_STREAM_CACHE[video_id]
        if now - ts < _STREAM_CACHE_TTL:
            return cached_url

    import yt_dlp
    ydl_opts = {
        "format": "bestaudio/best",
        "quiet": True,
        "skip_download": True,
        "noplaylist": True,
        "nocheckcertificate": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        direct_url = info.get("url")
        if not direct_url:
            raise ValueError(f"No direct audio stream found for video {video_id}")
        _AUDIO_STREAM_CACHE[video_id] = (direct_url, now)
        return direct_url


def _track_to_dict(track: Any) -> dict[str, Any]:
    """Convert Track dataclass to dict with ISO formatted timestamps and helper artwork URLs."""
    if not track:
        return {}
    data = asdict(track)
    # Support frontend album_movie field access
    data["album_movie"] = data.get("album_movie") or data.get("album")
    # Format datetime objects
    if data.get("created_at"):
        data["created_at"] = data["created_at"].isoformat()
    if data.get("updated_at"):
        data["updated_at"] = data["updated_at"].isoformat()
    
    # Add thumbnail / cover art URL
    video_id = data.get("youtube_video_id")
    if video_id:
        data["cover_url"] = f"https://img.youtube.com/vi/{video_id}/mqdefault.jpg"
    else:
        data["cover_url"] = None
    return data


def _playlist_to_dict(playlist: Any, tracks_count: Optional[int] = None) -> dict[str, Any]:
    """Convert Playlist dataclass to dict with canonical name and origin_type."""
    if not playlist:
        return {}
    data = asdict(playlist)
    if data.get("created_at"):
        data["created_at"] = data["created_at"].isoformat()
    if data.get("updated_at"):
        data["updated_at"] = data["updated_at"].isoformat()
    if tracks_count is not None:
        data["track_count"] = tracks_count

    data["name"] = data.get("playlist_name") or data.get("name") or "Untitled Playlist"

    yt_id = data.get("youtube_playlist_id", "") or ""
    if yt_id.startswith("PL"):
        data["origin_type"] = "youtube_import"
    else:
        data["origin_type"] = "custom"

    return data


class CreatePlaylistRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    origin_type: Optional[str] = "custom"
    track_ids: Optional[list[int]] = []


class UpdatePlaylistRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class ReorderTracksRequest(BaseModel):
    track_ids: list[int]


class AddTracksRequest(BaseModel):
    track_ids: list[int]


@router.get("/tracks")
def get_all_tracks(
    search: Optional[str] = None,
    genre: Optional[str] = None,
    mood: Optional[str] = None,
    era: Optional[str] = None,
    limit: Optional[int] = Query(None, ge=1, le=50000),
    offset: int = Query(0, ge=0),
):
    """Retrieve tracks with optional search and filter parameters."""
    try:
        all_tracks = repositories.list_tracks()
        filtered = []

        for t in all_tracks:
            # Search text matching
            if search:
                query = search.lower().strip()
                album_val = getattr(t, "album_movie", getattr(t, "album", None)) or ""
                match = (
                    (t.clean_title and query in t.clean_title.lower())
                    or (t.primary_artist and query in t.primary_artist.lower())
                    or (album_val and query in album_val.lower())
                    or (t.composer and query in t.composer.lower())
                    or (t.genre and query in t.genre.lower())
                    or (t.moods and any(query in m.lower() for m in t.moods))
                )
                if not match:
                    continue

            # Genre filter
            if genre and genre.lower() != "all":
                if not (t.genre and genre.lower() in t.genre.lower()):
                    continue

            # Mood filter
            if mood and mood.lower() != "all":
                if not (t.moods and any(mood.lower() in m.lower() for m in t.moods)):
                    continue

            # Era filter
            if era and era.lower() != "all":
                year = t.release_year
                if not year:
                    continue
                if era == "90s" and not (1990 <= year <= 1999):
                    continue
                elif era == "2000s" and not (2000 <= year <= 2009):
                    continue
                elif era == "2010s" and not (2010 <= year <= 2019):
                    continue
                elif era == "2020s" and not (year >= 2020):
                    continue
                elif era == "Retro (<1990)" and not (year < 1990):
                    continue

            filtered.append(t)

        offset_val = int(offset) if isinstance(offset, int) else (int(offset.default) if hasattr(offset, "default") else 0)
        total_count = len(filtered)
        
        if limit is not None:
            limit_val = int(limit) if isinstance(limit, int) else (int(limit.default) if hasattr(limit, "default") else None)
            if limit_val is not None:
                paginated = filtered[offset_val : offset_val + limit_val]
            else:
                paginated = filtered[offset_val:]
                limit_val = total_count
        else:
            limit_val = total_count
            paginated = filtered[offset_val:]

        return {
            "total": total_count,
            "limit": limit_val,
            "offset": offset_val,
            "tracks": [_track_to_dict(t) for t in paginated],
        }
    except Exception as exc:
        logger.exception("Failed to fetch tracks: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/tracks/{track_id}")
def get_track_by_id(track_id: int):
    """Retrieve a single track by its ID."""
    try:
        track = repositories.get_track_by_id(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")
        return _track_to_dict(track)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to fetch track %d: %s", track_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


class UpdateTrackRequest(BaseModel):
    clean_title: Optional[str] = None
    primary_artist: Optional[str] = None
    composer: Optional[str] = None
    lyricist: Optional[str] = None
    album_movie: Optional[str] = None
    language: Optional[str] = None
    genre: Optional[str] = None
    release_year: Optional[int] = None
    actors_featured: Optional[list[str]] = None
    moods: Optional[list[str]] = None


@router.put("/tracks/{track_id}")
def update_track_endpoint(track_id: int, req: UpdateTrackRequest):
    """Update metadata for an existing track in SQLite."""
    try:
        existing = repositories.get_track_by_id(track_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Track not found")

        from dataclasses import replace
        updated = replace(
            existing,
            clean_title=req.clean_title if req.clean_title is not None else existing.clean_title,
            primary_artist=req.primary_artist if req.primary_artist is not None else existing.primary_artist,
            composer=req.composer if req.composer is not None else existing.composer,
            lyricist=req.lyricist if req.lyricist is not None else existing.lyricist,
            album=req.album_movie if req.album_movie is not None else existing.album,
            language=req.language if req.language is not None else existing.language,
            genre=req.genre if req.genre is not None else existing.genre,
            release_year=req.release_year if req.release_year is not None else existing.release_year,
            actors_featured=req.actors_featured if req.actors_featured is not None else existing.actors_featured,
            moods=req.moods if req.moods is not None else existing.moods,
        )

        repositories.update_track(updated)
        refreshed = repositories.get_track_by_id(track_id)
        return _track_to_dict(refreshed)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to update track %d: %s", track_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/tracks/{track_id}")
def delete_track_endpoint(track_id: int):
    """Delete a track from library and all associated playlists."""
    try:
        success = repositories.delete_single_track(track_id)
        if not success:
            raise HTTPException(status_code=404, detail="Track not found")
        return {"success": True, "deleted_track_id": track_id}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete track %d: %s", track_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/tracks/{track_id}/research")
def research_track_metadata(track_id: int):
    """Perform AI & MusicBrainz metadata research for a single track."""
    try:
        track = repositories.get_track_by_id(track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found")

        import integrations.musicbrainz_client as mb_client
        import integrations.lastfm_client as lfm_client
        from pipeline.fetcher import RawTrack
        from pipeline.enricher import enrich_track

        # 1. MusicBrainz lookup
        mb_data = mb_client.fetch_musicbrainz_metadata(track.clean_title, track.primary_artist) or {}
        # 2. Last.fm lookup
        lfm_tags = lfm_client.get_track_tags(track.clean_title, track.primary_artist) or {}

        # 3. Multi-source enrichment attempt
        raw_source = repositories.get_track_source(track.track_id)
        raw_title = (raw_source.raw_title if raw_source and raw_source.raw_title else None) or f"{track.clean_title} {track.primary_artist or ''}".strip()
        raw_channel = (raw_source.raw_channel if raw_source and raw_source.raw_channel else None) or track.primary_artist or "Unknown Channel"
        raw_desc = raw_source.raw_description if raw_source else None
        yt_id = track.youtube_video_id or (raw_source.youtube_video_id if raw_source else "research")
        yt_url = track.youtube_url or (raw_source.source_url if raw_source else f"https://www.youtube.com/watch?v={yt_id}")

        raw = RawTrack(
            youtube_video_id=yt_id,
            position=1,
            raw_title=raw_title,
            source_url=yt_url,
            raw_description=raw_desc,
            raw_channel=raw_channel,
            raw_duration=track.duration_seconds,
        )
        try:
            enriched = enrich_track(raw)
        except Exception:
            logger.exception("Metadata enrichment failed during research for track %d", track_id)
            enriched = None

        researched = {
            "clean_title": mb_data.get("title") or (enriched.clean_title if enriched else track.clean_title),
            "primary_artist": mb_data.get("artist") or (enriched.primary_artist if enriched else track.primary_artist),
            "composer": mb_data.get("composer") or (enriched.composer if enriched else track.composer),
            "lyricist": mb_data.get("lyricist") or (enriched.lyricist if enriched else track.lyricist),
            "album_movie": mb_data.get("release") or (enriched.album_movie if enriched else getattr(track, "album_movie", track.album)),
            "language": (enriched.language if enriched else track.language),
            "genre": mb_data.get("genre") or lfm_tags.get("genre") or (enriched.genre if enriched else track.genre),
            "release_year": mb_data.get("release_year") or (enriched.release_year if enriched else track.release_year),
            "actors_featured": (enriched.actors_featured if enriched and enriched.actors_featured else (track.actors_featured or [])),
            "moods": list(set((lfm_tags.get("moods") or []) + (enriched.moods if enriched else []) + (track.moods or []))),
        }

        return {"track_id": track_id, "researched": researched}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to research track metadata for %d: %s", track_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/playlists")
def get_playlists():
    """Retrieve all playlists with track counts, durations, and metadata highlights."""
    try:
        playlists = repositories.list_playlists()
        results = []
        for pl in playlists:
            tracks = repositories.get_playlist_tracks(pl.playlist_id)
            pl_dict = _playlist_to_dict(pl, len(tracks))
            # Include top 4 cover URLs for artwork mosaic
            covers = []
            total_duration = 0
            composers_map: dict[str, int] = {}
            moods_map: dict[str, int] = {}

            for t in tracks:
                if t.duration_seconds:
                    total_duration += t.duration_seconds
                if t.composer and t.composer.strip():
                    comp = t.composer.strip()
                    composers_map[comp] = composers_map.get(comp, 0) + 1
                if t.moods:
                    for m in t.moods:
                        if m and m.strip():
                            moods_map[m.strip()] = moods_map.get(m.strip(), 0) + 1

                if len(covers) < 4 and t.youtube_video_id:
                    covers.append(f"https://img.youtube.com/vi/{t.youtube_video_id}/mqdefault.jpg")

            top_composer = max(composers_map.items(), key=lambda x: x[1])[0] if composers_map else None
            top_mood = max(moods_map.items(), key=lambda x: x[1])[0] if moods_map else None

            pl_dict["covers"] = covers
            pl_dict["total_duration_seconds"] = total_duration
            pl_dict["top_composer"] = top_composer
            pl_dict["top_mood"] = top_mood
            results.append(pl_dict)
        return {"playlists": results}
    except Exception as exc:
        logger.exception("Failed to fetch playlists: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/playlists/{playlist_id}")
def get_playlist_details(playlist_id: int):
    """Retrieve playlist details and its ordered tracks."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        tracks = repositories.get_playlist_tracks(playlist_id)
        pl_dict = _playlist_to_dict(pl, len(tracks))
        
        covers = []
        total_duration = 0
        composers_map: dict[str, int] = {}
        moods_map: dict[str, int] = {}

        for t in tracks:
            if t.duration_seconds:
                total_duration += t.duration_seconds
            if t.composer and t.composer.strip():
                comp = t.composer.strip()
                composers_map[comp] = composers_map.get(comp, 0) + 1
            if t.moods:
                for m in t.moods:
                    if m and m.strip():
                        moods_map[m.strip()] = moods_map.get(m.strip(), 0) + 1

            if len(covers) < 4 and t.youtube_video_id:
                covers.append(f"https://img.youtube.com/vi/{t.youtube_video_id}/mqdefault.jpg")

        top_composer = max(composers_map.items(), key=lambda x: x[1])[0] if composers_map else None
        top_mood = max(moods_map.items(), key=lambda x: x[1])[0] if moods_map else None

        pl_dict["covers"] = covers
        pl_dict["total_duration_seconds"] = total_duration
        pl_dict["top_composer"] = top_composer
        pl_dict["top_mood"] = top_mood
        pl_dict["tracks"] = [_track_to_dict(t) for t in tracks]
        return pl_dict
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to fetch playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/playlists")
def create_new_playlist(req: CreatePlaylistRequest):
    """Create a new playlist and optionally attach tracks."""
    try:
        import uuid
        from datetime import datetime, timezone
        from database.models import Playlist, PlaylistTrack

        now = datetime.now(timezone.utc)
        custom_yt_id = f"PMIS_CUSTOM_{uuid.uuid4().hex[:10].upper()}"

        pl_to_create = Playlist(
            playlist_id=0,
            youtube_playlist_id=custom_yt_id,
            playlist_name=req.name,
            description=req.description or "",
            imported_at=now,
            updated_at=now,
        )
        created_pl = repositories.create_playlist(pl_to_create)

        if req.track_ids:
            for idx, tid in enumerate(req.track_ids):
                repositories.upsert_playlist_track(
                    PlaylistTrack(
                        playlist_id=created_pl.playlist_id,
                        track_id=tid,
                        position=idx + 1,
                        added_at=now,
                    )
                )

        created = repositories.get_playlist_by_id(created_pl.playlist_id)
        return _playlist_to_dict(created, len(req.track_ids or []))
    except Exception as exc:
        logger.exception("Failed to create playlist: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.put("/playlists/{playlist_id}")
def update_playlist_metadata(playlist_id: int, req: UpdatePlaylistRequest):
    """Update playlist title or description."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        
        name = req.name if req.name is not None else pl.name
        description = req.description if req.description is not None else pl.description
        
        repositories.update_playlist(playlist_id, name=name, description=description)
        updated = repositories.get_playlist_by_id(playlist_id)
        return _playlist_to_dict(updated)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to update playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/playlists/{playlist_id}/sync")
def sync_single_playlist(playlist_id: int):
    """Check YouTube for newly added or modified songs and sync this specific playlist."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")

        yt_pid = pl.youtube_playlist_id
        if not yt_pid:
            yt_pid = repositories.get_youtube_playlist_mapping(playlist_id)

        if not yt_pid or not yt_pid.startswith("PL"):
            return {
                "success": False,
                "message": "This playlist is not linked to a YouTube playlist (ID must start with 'PL').",
                "applied_changes": 0,
            }

        repositories.save_youtube_playlist_mapping(playlist_id, yt_pid)

        import integrations.youtube_sync as youtube_sync
        plan = youtube_sync.compute_sync_plan(playlist_id)

        if plan.status in (youtube_sync.SyncStatus.CHANGES_DETECTED, youtube_sync.SyncStatus.CONFLICT):
            res = youtube_sync.execute_sync_plan(plan, resolutions="KEEP_YOUTUBE")
            try:
                repositories.auto_analyze_pending_audio_signals()
            except Exception:
                pass
            removed_details = [d for d in res.details if "Removed track" in d]
            imported_details = [d for d in res.details if "Imported video" in d]

            msg_parts = []
            if imported_details:
                msg_parts.append(f"added {len(imported_details)} new song(s)")
            if removed_details:
                msg_parts.append(f"removed {len(removed_details)} song(s) no longer available on YouTube")

            if msg_parts:
                summary_msg = "Sync finished: " + ", ".join(msg_parts) + "."
            else:
                summary_msg = f"Sync finished! {res.applied_changes} change(s) synced from YouTube."

            return {
                "success": True,
                "status": res.status.value,
                "applied_changes": res.applied_changes,
                "failed_changes": res.failed_changes,
                "message": summary_msg,
                "details": res.details,
            }
        else:
            return {
                "success": True,
                "status": plan.status.value,
                "applied_changes": 0,
                "failed_changes": 0,
                "message": "Playlist is already up to date with YouTube.",
                "details": ["No changes detected."],
            }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to sync playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/playlists/{playlist_id}")
def delete_playlist(playlist_id: int):
    """Delete a playlist."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        repositories.delete_playlist(playlist_id)
        return {"success": True, "deleted_id": playlist_id}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to delete playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/playlists/{playlist_id}/reorder")
def reorder_playlist_tracks(playlist_id: int, req: ReorderTracksRequest):
    """Reorder track positions in a playlist (for drag-and-drop UI)."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        repositories.reorder_playlist_tracks(playlist_id, req.track_ids)
        return {"success": True, "playlist_id": playlist_id}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to reorder playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/playlists/{playlist_id}/tracks")
def add_tracks_to_playlist(playlist_id: int, req: AddTracksRequest):
    """Add one or more tracks to a playlist."""
    try:
        from datetime import datetime, timezone
        from database.models import PlaylistTrack

        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        
        now = datetime.now(timezone.utc)
        current_tracks = repositories.get_playlist_tracks(playlist_id)
        start_pos = len(current_tracks) + 1

        for idx, tid in enumerate(req.track_ids):
            repositories.upsert_playlist_track(
                PlaylistTrack(
                    playlist_id=playlist_id,
                    track_id=tid,
                    position=start_pos + idx,
                    added_at=now,
                )
            )
        return {"success": True, "playlist_id": playlist_id, "added": len(req.track_ids)}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to add tracks to playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/playlists/{playlist_id}/tracks/{track_id}")
def remove_track_from_playlist(playlist_id: int, track_id: int):
    """Remove a track from a playlist."""
    try:
        repositories.remove_track_from_playlist(playlist_id, track_id)
        return {"success": True, "playlist_id": playlist_id, "removed_track_id": track_id}
    except Exception as exc:
        logger.exception("Failed to remove track %d from playlist %d: %s", track_id, playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


class ApplyPlaylistMetadataRequest(BaseModel):
    updates: list[dict[str, Any]]


@router.post("/playlists/{playlist_id}/check-metadata")
def check_playlist_metadata(playlist_id: int):
    """Scan all tracks in a playlist, identify metadata gaps or enhancements, and return ONLY tracks requiring changes."""
    try:
        playlist = repositories.get_playlist_by_id(playlist_id)
        if not playlist:
            raise HTTPException(status_code=404, detail="Playlist not found")

        tracks = repositories.get_playlist_tracks(playlist_id)
        if not tracks:
            return {
                "total_scanned": 0,
                "requires_update_count": 0,
                "proposed_updates": [],
            }

        import re
        from pipeline.enricher import split_artists

        proposed_updates = []

        for track in tracks:
            current_clean_title = (track.clean_title or "").strip()
            current_artist = (track.primary_artist or "").strip()
            current_composer = (track.composer or "").strip()
            current_lyricist = (track.lyricist or "").strip()
            current_album = (getattr(track, "album_movie", track.album) or "").strip()
            current_year = track.release_year
            current_genre = (track.genre or "").strip()
            current_language = (track.language or "").strip()
            current_actors = track.actors_featured or []
            current_moods = track.moods or []

            raw_source = repositories.get_track_source(track.track_id)
            raw_title = (raw_source.raw_title if raw_source and raw_source.raw_title else None) or current_clean_title

            # Propose enhanced values based on raw title & pattern extraction
            proposed_title = current_clean_title
            proposed_artist = current_artist
            proposed_composer = current_composer
            proposed_lyricist = current_lyricist
            proposed_album = current_album
            proposed_year = current_year
            proposed_genre = current_genre
            proposed_language = current_language or "Hindi"
            proposed_actors = list(current_actors)
            proposed_moods = list(current_moods)

            # Heuristic pattern parsing from raw YouTube title if present
            if raw_title:
                # E.g. "Song Name | Artist Name | Album Name | Official Video"
                cleaned_raw = re.sub(r"(?i)\s*[\(\[]?(official\s*(video|audio|music\s*video|lyric\s*video|hd|4k)|full\s*song|video\s*song)[\)\]]?", "", raw_title).strip()
                
                # If artist is missing or unknown, attempt extraction
                if not proposed_artist or proposed_artist.lower() in ["unknown", "music", "various"]:
                    if "|" in cleaned_raw:
                        parts = [p.strip() for p in cleaned_raw.split("|") if p.strip()]
                        if len(parts) >= 2:
                            proposed_artist = parts[1]
                    elif "-" in cleaned_raw:
                        parts = [p.strip() for p in cleaned_raw.split("-") if p.strip()]
                        if len(parts) >= 2:
                            proposed_artist = parts[1]

                # If album/movie is missing or placeholder
                if not proposed_album or proposed_album.lower() in ["single", "unknown", "classic hits"]:
                    if "|" in cleaned_raw:
                        parts = [p.strip() for p in cleaned_raw.split("|") if p.strip()]
                        if len(parts) >= 3:
                            proposed_album = parts[2]
                    elif "from" in cleaned_raw.lower():
                        match = re.search(r"(?i)from\s+[\"']?([^\"'\|\(\)]+)[\"']?", cleaned_raw)
                        if match:
                            proposed_album = match.group(1).strip()

                # If composer is missing or generic, do not falsely overwrite unless explicitly discovered
                pass

                # If release year is missing or default 1977 on modern tracks
                if not proposed_year or proposed_year == 1977:
                    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", cleaned_raw)
                    if year_match:
                        proposed_year = int(year_match.group(1))
                    elif raw_source and getattr(raw_source, "source_timestamp", None):
                        try:
                            proposed_year = raw_source.source_timestamp.year
                        except Exception:
                            pass

                # If genre is missing or generic
                if not proposed_genre or proposed_genre.lower() in ["music", "unknown", "bollywood"]:
                    if any(k in cleaned_raw.lower() for k in ["hip hop", "rap", "hustle"]):
                        proposed_genre = "Hip-Hop"
                    elif any(k in cleaned_raw.lower() for k in ["acoustic", "unplugged"]):
                        proposed_genre = "Acoustic"
                    elif any(k in cleaned_raw.lower() for k in ["sufi", "qawwali"]):
                        proposed_genre = "Sufi"
                    elif any(k in cleaned_raw.lower() for k in ["pop", "dance", "remix"]):
                        proposed_genre = "Pop"
                    elif any(k in cleaned_raw.lower() for k in ["soundtrack", "ost"]):
                        proposed_genre = "Soundtrack"

                # If moods are empty, infer only from high-confidence keywords
                if not proposed_moods:
                    if any(k in cleaned_raw.lower() for k in ["hustle", "workout", "energy", "beat", "rap", "fire"]):
                        proposed_moods = ["Energetic", "Upbeat"]
                    elif any(k in cleaned_raw.lower() for k in ["romantic", "love", "dil", "pyar", "ishq"]):
                        proposed_moods = ["Romantic", "Soulful"]
                    elif any(k in cleaned_raw.lower() for k in ["sad", "alone", "dard", "cry"]):
                        proposed_moods = ["Melancholic", "Emotional"]

            # Detect differences / changes
            changes = []
            if proposed_title and proposed_title.strip() != current_clean_title:
                changes.append("clean_title")
            if proposed_artist and proposed_artist.strip().lower() != current_artist.lower() and proposed_artist.lower() not in ["unknown"]:
                changes.append("primary_artist")
            if proposed_composer and proposed_composer.strip().lower() != current_composer.lower() and proposed_composer.lower() not in ["unknown", "maestro"]:
                changes.append("composer")
            if proposed_lyricist and proposed_lyricist.strip().lower() != current_lyricist.lower() and proposed_lyricist.lower() not in ["unknown"]:
                changes.append("lyricist")
            if proposed_album and proposed_album.strip().lower() != current_album.lower() and proposed_album.lower() not in ["single", "unknown"]:
                changes.append("album_movie")
            if proposed_year and proposed_year != current_year:
                changes.append("release_year")
            if proposed_genre and proposed_genre.strip().lower() != current_genre.lower() and proposed_genre.lower() not in ["music", "unknown"]:
                changes.append("genre")
            if proposed_language and proposed_language.strip().lower() != current_language.lower():
                changes.append("language")
            if set(proposed_actors) != set(current_actors) and len(proposed_actors) > len(current_actors):
                changes.append("actors_featured")
            if set(proposed_moods) != set(current_moods) and len(proposed_moods) > len(current_moods):
                changes.append("moods")

            if changes:
                proposed_updates.append({
                    "track_id": track.track_id,
                    "title": track.clean_title,
                    "clean_title": track.clean_title,
                    "cover_url": f"https://img.youtube.com/vi/{track.youtube_video_id}/mqdefault.jpg" if track.youtube_video_id else None,
                    "current": {
                        "clean_title": current_clean_title,
                        "primary_artist": current_artist,
                        "composer": current_composer,
                        "lyricist": current_lyricist,
                        "album_movie": current_album,
                        "release_year": current_year,
                        "genre": current_genre,
                        "language": current_language,
                        "actors_featured": current_actors,
                        "moods": current_moods,
                    },
                    "proposed": {
                        "clean_title": proposed_title or current_clean_title,
                        "primary_artist": proposed_artist or current_artist,
                        "composer": proposed_composer or current_composer,
                        "lyricist": proposed_lyricist or current_lyricist,
                        "album_movie": proposed_album or current_album,
                        "release_year": proposed_year or current_year,
                        "genre": proposed_genre or current_genre,
                        "language": proposed_language or current_language,
                        "actors_featured": proposed_actors or current_actors,
                        "moods": proposed_moods or current_moods,
                    },
                    "changes": changes,
                })

        return {
            "total_scanned": len(tracks),
            "requires_update_count": len(proposed_updates),
            "proposed_updates": proposed_updates,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to check playlist metadata for %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/playlists/{playlist_id}/apply-metadata-updates")
def apply_playlist_metadata_updates(playlist_id: int, req: ApplyPlaylistMetadataRequest):
    """Batch apply reviewed metadata updates to tracks in a playlist."""
    try:
        from dataclasses import replace
        updated_count = 0
        for item in req.updates:
            tid = item.get("track_id")
            meta = item.get("metadata", {})
            if not tid or not meta:
                continue

            existing = repositories.get_track_by_id(tid)
            if not existing:
                continue

            updated = replace(
                existing,
                clean_title=meta.get("clean_title", existing.clean_title),
                primary_artist=meta.get("primary_artist", existing.primary_artist),
                composer=meta.get("composer", existing.composer),
                lyricist=meta.get("lyricist", existing.lyricist),
                album=meta.get("album_movie", existing.album),
                language=meta.get("language", existing.language),
                genre=meta.get("genre", existing.genre),
                release_year=int(meta["release_year"]) if meta.get("release_year") else existing.release_year,
                actors_featured=meta.get("actors_featured", existing.actors_featured),
                moods=meta.get("moods", existing.moods),
            )
            repositories.update_track(updated)
            updated_count += 1

        return {"success": True, "playlist_id": playlist_id, "updated_count": updated_count}
    except Exception as exc:
        logger.exception("Failed to apply metadata updates for playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


def _extract_individual_artists(raw_artist_str: str) -> list[str]:
    """Split concatenated artist strings (e.g. 'Abhijeet, Alka Yagnik') into clean individual artist names."""
    import re
    if not raw_artist_str or not raw_artist_str.strip():
        return ["Unknown"]
    
    pattern = r"\s*(?:,|&|;|\bfeat\.?|\bft\.?|\bfeaturing\b|\band\b|/)\s*"
    parts = re.split(pattern, raw_artist_str, flags=re.IGNORECASE)
    
    artists = []
    seen = set()
    for p in parts:
        cleaned = p.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            artists.append(cleaned)
            
    return artists if artists else ["Unknown"]


@router.get("/artists")
def get_artists():
    """Get all individual artists and their aggregated track counts."""
    try:
        tracks = repositories.list_tracks()
        artists_map: dict[str, dict[str, Any]] = {}
        for t in tracks:
            raw_artists = t.primary_artist or t.composer or "Unknown"
            individual_artists = _extract_individual_artists(raw_artists)

            for artist in individual_artists:
                if artist not in artists_map:
                    artists_map[artist] = {
                        "name": artist,
                        "track_count": 0,
                        "genres": set(),
                        "sample_tracks": [],
                    }
                artists_map[artist]["track_count"] += 1
                if t.genre:
                    artists_map[artist]["genres"].add(t.genre)
                if len(artists_map[artist]["sample_tracks"]) < 3:
                    artists_map[artist]["sample_tracks"].append(_track_to_dict(t))

        result = []
        for name, data in sorted(artists_map.items(), key=lambda x: x[1]["track_count"], reverse=True):
            sample_tracks = data["sample_tracks"]
            image_url = None
            if sample_tracks and sample_tracks[0].get("cover_url"):
                image_url = sample_tracks[0]["cover_url"].replace("mqdefault.jpg", "hqdefault.jpg")

            result.append({
                "name": name,
                "track_count": data["track_count"],
                "genres": list(data["genres"]),
                "sample_tracks": sample_tracks,
                "image_url": image_url,
            })
        return {"artists": result}
    except Exception as exc:
        logger.exception("Failed to fetch artists: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/genres")
def get_genres():
    """Get all genres with track counts and top artists."""
    try:
        tracks = repositories.list_tracks()
        genre_map: dict[str, dict[str, Any]] = {}
        for t in tracks:
            genre = (t.genre or "Uncategorized").strip()
            if genre not in genre_map:
                genre_map[genre] = {
                    "name": genre,
                    "track_count": 0,
                    "artists": set(),
                }
            genre_map[genre]["track_count"] += 1
            if t.primary_artist:
                genre_map[genre]["artists"].add(t.primary_artist)

        result = []
        for name, data in sorted(genre_map.items(), key=lambda x: x[1]["track_count"], reverse=True):
            result.append({
                "name": name,
                "track_count": data["track_count"],
                "artists": list(data["artists"])[:5],
            })
        return {"genres": result}
    except Exception as exc:
        logger.exception("Failed to fetch genres: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/stream-url/{video_id}")
def get_track_audio_url(video_id: str):
    """Retrieve direct audio stream URL with caching for high performance client-side audio playback."""
    try:
        url = _get_direct_audio_stream_url(video_id)
        return {"video_id": video_id, "audio_url": url}
    except Exception as exc:
        logger.warning("Failed to extract audio stream for %s: %s", video_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/stream/{video_id}")
def stream_audio(video_id: str, request: Request):
    """Stream audio-only track content with HTTP 206 partial range support."""
    try:
        direct_url = _get_direct_audio_stream_url(video_id)
        range_header = request.headers.get("range")

        req_headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }
        if range_header:
            req_headers["Range"] = range_header

        req = urllib.request.Request(direct_url, headers=req_headers)
        upstream = urllib.request.urlopen(req, timeout=12)

        status_code = upstream.status
        content_type = upstream.headers.get("Content-Type", "audio/webm")
        content_length = upstream.headers.get("Content-Length")
        content_range = upstream.headers.get("Content-Range")
        accept_ranges = upstream.headers.get("Accept-Ranges", "bytes")

        def iter_chunks():
            try:
                while True:
                    chunk = upstream.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                upstream.close()

        response_headers = {
            "Accept-Ranges": accept_ranges,
            "Content-Type": content_type,
            "Cache-Control": "public, max-age=14400",
        }
        if content_length:
            response_headers["Content-Length"] = content_length
        if content_range:
            response_headers["Content-Range"] = content_range

        return StreamingResponse(
            iter_chunks(),
            status_code=status_code,
            headers=response_headers,
            media_type=content_type,
        )
    except Exception as exc:
        logger.exception("Failed to stream audio for %s: %s", video_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))

