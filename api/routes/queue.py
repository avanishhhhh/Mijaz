"""
api/routes/queue.py

Smart Queue API endpoints for generating, optimizing, and managing active playback queues.
"""

from dataclasses import asdict
from typing import Any, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database.repositories as repositories
import intelligence.recommender as recommender
import intelligence.smart_queue as smart_queue_engine
from logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/queue", tags=["Smart Queue"])

# Active in-memory queue state
_active_queue: list[dict[str, Any]] = []


class GenerateQueueRequest(BaseModel):
    vibe: Optional[str] = None
    target_count: Optional[int] = 15
    seed_track_id: Optional[int] = None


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


@router.get("")
def get_current_queue():
    """Retrieve current playback queue."""
    global _active_queue
    if not _active_queue:
        # Fallback to first 10 tracks in vault if queue is empty
        tracks = repositories.list_tracks()
        _active_queue = [_track_to_dict(t) for t in tracks[:10]]
    return {"queue": _active_queue}


@router.post("/generate")
def generate_smart_queue(req: GenerateQueueRequest):
    """Generate a dynamic smart queue based on taste context and vibe parameters."""
    global _active_queue
    try:
        all_tracks = repositories.list_tracks()
        if not all_tracks:
            return {"queue": []}
            
        candidates = []
        if req.vibe and req.vibe.lower() != "all":
            v_lower = req.vibe.lower()
            for t in all_tracks:
                if (t.genre and v_lower in t.genre.lower()) or (t.moods and any(v_lower in m.lower() for m in t.moods)):
                    candidates.append(t)
        if not candidates:
            candidates = all_tracks
            
        queue_tracks = candidates[: (req.target_count or 15)]
        _active_queue = [_track_to_dict(t) for t in queue_tracks]
        return {"queue": _active_queue}
    except Exception as exc:
        logger.exception("Failed to generate smart queue: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
