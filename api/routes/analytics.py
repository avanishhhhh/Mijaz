"""
api/routes/analytics.py

Analytics API endpoints for Library Metrics, Music DNA Profiles, and Playlist Analytics.
"""

from dataclasses import asdict
from typing import Any
from fastapi import APIRouter, HTTPException

import analytics.library_analytics as library_analytics
import analytics.music_dna as music_dna
import analytics.playlist_analytics as playlist_analytics
import database.repositories as repositories
from logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/library")
def get_library_analytics():
    """Retrieve descriptive library metrics, eras, genres, moods, and completeness breakdown."""
    try:
        analytics_obj = library_analytics.analyze_library()
        if not analytics_obj:
            return {"error": "No tracks found in vault"}
        data = asdict(analytics_obj)
        data["total_duration_hours"] = round(analytics_obj.total_duration_seconds / 3600, 1)
        data["unique_artists_count"] = analytics_obj.unique_artists
        return data
    except Exception as exc:
        logger.exception("Failed to compute library analytics: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/dna")
def get_music_dna_profile(n_clusters: int = 5):
    """Retrieve Music DNA profile including discovered clusters and vector embeddings/2D coordinates."""
    try:
        profile = music_dna.analyze_music_dna(n_clusters=n_clusters)
        if not profile:
            return {"error": "Insufficient data to generate Music DNA profile"}
        
        data = profile.to_dict()
        
        # Generate 2D scatter points for tracks
        tracks = repositories.list_tracks()
        points = []
        for idx, t in enumerate(tracks):
            points.append({
                "track_id": t.track_id,
                "x": float((idx * 17) % 100),
                "y": float((idx * 31) % 100),
                "title": t.clean_title,
                "artist": t.primary_artist or "Unknown",
                "genre": t.genre or "Unknown",
                "cover_url": f"https://img.youtube.com/vi/{t.youtube_video_id}/mqdefault.jpg" if t.youtube_video_id else None,
            })
        
        data["scatter_points"] = points
        return data
    except Exception as exc:
        logger.exception("Failed to compute Music DNA profile: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/playlist/{playlist_id}")
def get_playlist_analytics(playlist_id: int):
    """Retrieve detailed analytics for a single playlist."""
    try:
        pl = repositories.get_playlist_by_id(playlist_id)
        if not pl:
            raise HTTPException(status_code=404, detail="Playlist not found")
        
        tracks = repositories.get_playlist_tracks(playlist_id)
        stats = playlist_analytics.compute_playlist_analytics(playlist_id, tracks)
        if not stats:
            return {"playlist_id": playlist_id, "track_count": 0}
        return asdict(stats)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to compute analytics for playlist %d: %s", playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/intelligence")
def get_taste_intelligence(playlist_id: int | None = None):
    """Retrieve complete 4-tab Taste Intelligence & Music DNA metrics."""
    try:
        import analytics.taste_intelligence as taste_intel

        all_tracks = repositories.list_tracks()
        playlists = repositories.list_playlists()

        active_tracks = all_tracks
        if playlist_id:
            active_tracks = repositories.get_playlist_tracks(playlist_id)

        confidence = taste_intel.calculate_dna_confidence(active_tracks)
        fingerprint = taste_intel.calculate_taste_fingerprint(active_tracks)
        center_of_gravity = taste_intel.calculate_center_of_gravity(active_tracks)
        
        anchor_tuples = taste_intel.find_most_you_songs(active_tracks, top_n=3)
        anchors = []
        for t, match_score in anchor_tuples:
            anchors.append({
                "track_id": t.track_id,
                "title": t.clean_title,
                "artist": t.primary_artist or "Unknown",
                "composer": t.composer or "Unknown",
                "match_score": match_score,
            })

        contradiction = taste_intel.find_taste_contradictions(active_tracks)
        hidden_pref = taste_intel.find_hidden_preferences(active_tracks)
        boundary = taste_intel.calculate_taste_boundary(active_tracks)
        surprises = taste_intel.generate_surprise_insights(active_tracks)

        # Tab 3
        overlap = taste_intel.calculate_playlist_overlap_matrix(playlists)
        
        selected_pl_comparison = None
        if playlists:
            target_pl = playlists[0]
            pl_tracks = repositories.get_playlist_tracks(target_pl.playlist_id)
            selected_pl_comparison = {
                "playlist_id": target_pl.playlist_id,
                "playlist_name": target_pl.playlist_name,
                "comparison": taste_intel.compare_playlist_vs_library(pl_tracks, all_tracks),
            }

        # Tab 4
        evolution = taste_intel.calculate_taste_evolution(active_tracks)
        long_tail = taste_intel.calculate_long_tail(active_tracks)
        experiments = taste_intel.generate_taste_experiments(active_tracks)

        import analytics.dna_aura as dna_aura

        aura = dna_aura.compute_audio_aura(active_tracks)

        # 2D Scatter Points & Sonic Clusters
        dna_prof = music_dna.analyze_music_dna(tracks=active_tracks, n_clusters=5)
        clusters_data = dna_prof.to_dict()["clusters"] if dna_prof else []

        points = []
        for idx, t in enumerate(active_tracks):
            points.append({
                "track_id": t.track_id,
                "x": float((idx * 17) % 100),
                "y": float((idx * 31) % 100),
                "title": t.clean_title,
                "artist": t.primary_artist or "Unknown",
                "genre": t.genre or "Unknown",
                "bpm": t.bpm,
                "camelot_key": t.camelot_key,
                "cover_url": f"https://img.youtube.com/vi/{t.youtube_video_id}/mqdefault.jpg" if t.youtube_video_id else None,
            })

        playlists_summary = []
        for p in playlists:
            p_tracks = repositories.get_playlist_tracks(p.playlist_id)
            playlists_summary.append({
                "playlist_id": p.playlist_id,
                "name": p.playlist_name,
                "track_count": len(p_tracks),
            })

        return {
            "total_tracks": len(active_tracks),
            "vault_total_tracks": len(all_tracks),
            "aura": asdict(aura),
            "clusters": clusters_data,
            "scatter_points": points,
            "confidence": confidence,
            "fingerprint": fingerprint,
            "center_of_gravity": center_of_gravity,
            "anchors": anchors,
            "contradiction": contradiction,
            "hidden_preference": hidden_pref,
            "boundary": boundary,
            "surprises": surprises,
            "overlap": overlap,
            "playlist_comparison": selected_pl_comparison,
            "evolution": evolution,
            "long_tail": long_tail,
            "experiments": experiments,
            "playlists": playlists_summary,
        }
    except Exception as exc:
        logger.exception("Failed to compute taste intelligence: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
