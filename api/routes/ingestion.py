"""
api/routes/ingestion.py

Ingestion and Sync API endpoints handling YouTube Import, SSE progress streaming, and Sync status.
"""

import asyncio
import json
from typing import AsyncGenerator, Optional
from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from pipeline.orchestrator import ingest_playlist
import integrations.youtube_sync as youtube_sync
import integrations.youtube_export as youtube_export
from logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/ingestion", tags=["Ingestion"])

# In-memory storage for recent ingestion logs and progress
_ingestion_state = {
    "active": False,
    "progress": 0,
    "stage": "Idle",
    "logs": [],
}


class ImportRequest(BaseModel):
    url: str
    target_playlist_name: Optional[str] = None
    enrich_metadata: Optional[bool] = True


class ExportYouTubeRequest(BaseModel):
    playlist_id: int
    title: Optional[str] = None
    description: Optional[str] = None
    privacy_status: Optional[str] = "unlisted"


@router.post("/import")
def start_youtube_import(req: ImportRequest, background_tasks: BackgroundTasks):
    """Trigger background YouTube import pipeline."""
    if _ingestion_state["active"]:
        raise HTTPException(status_code=400, detail="Ingestion pipeline is already running")
        
    _ingestion_state["active"] = True
    _ingestion_state["progress"] = 0
    _ingestion_state["stage"] = "Fetching metadata..."
    _ingestion_state["logs"] = [f"Starting import for URL: {req.url}"]

    def _progress_cb(p):
        if hasattr(p, "progress"):
            _ingestion_state["progress"] = int(p.progress * 100)
        
        stage_name = str(getattr(p, "stage", "Processing...")).replace("_", " ").title()
        if hasattr(p, "enriched_tracks") and hasattr(p, "unique_tracks") and p.unique_tracks > 0:
            if getattr(p, "stage", "") == "enrichment":
                stage_name = f"Enriching Tracks ({p.enriched_tracks}/{p.unique_tracks})"
                if hasattr(p, "current_track") and p.current_track:
                    stage_name += f": {p.current_track[:30]}"
        
        _ingestion_state["stage"] = stage_name

        if hasattr(p, "recent_activity") and p.recent_activity:
            for act in p.recent_activity:
                if act and act not in _ingestion_state["logs"]:
                    _ingestion_state["logs"].append(act)

    def _worker():
        try:
            ingest_playlist(
                playlist_reference=req.url,
                progress_callback=_progress_cb,
            )
            _ingestion_state["logs"].append("Ingestion completed successfully!")
        except Exception as exc:
            logger.exception("Ingestion pipeline failed: %s", exc)
            _ingestion_state["logs"].append(f"Error: {exc}")
        finally:
            _ingestion_state["active"] = False
            _ingestion_state["stage"] = "Complete"

    background_tasks.add_task(_worker)
    return {"message": "Ingestion job started", "url": req.url}


@router.get("/stream")
async def stream_ingestion_progress() -> StreamingResponse:
    """Server-Sent Events (SSE) endpoint for real-time ingestion progress monitoring."""
    async def event_generator() -> AsyncGenerator[str, None]:
        last_log_idx = 0
        while True:
            new_logs = _ingestion_state["logs"][last_log_idx:]
            last_log_idx = len(_ingestion_state["logs"])
            
            payload = {
                "active": _ingestion_state["active"],
                "progress": _ingestion_state["progress"],
                "stage": _ingestion_state["stage"],
                "new_logs": new_logs,
            }
            yield f"data: {json.dumps(payload)}\n\n"
            
            if not _ingestion_state["active"] and last_log_idx == len(_ingestion_state["logs"]):
                # End stream when pipeline completes
                break
                
            await asyncio.sleep(0.5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/sync/status")
def get_sync_status():
    """Retrieve YouTube account sync status and conflict matrix."""
    try:
        status = youtube_sync.get_sync_status()
        return status
    except Exception as exc:
        logger.exception("Failed to get sync status: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/sync/run")
def run_youtube_sync():
    """Trigger YouTube bidirectional sync engine."""
    try:
        result = youtube_sync.run_sync()
        return {"success": True, "result": result}
    except Exception as exc:
        logger.exception("YouTube sync failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/export-youtube")
def export_playlist_to_youtube(req: ExportYouTubeRequest):
    """Export local PMIS playlist to YouTube."""
    try:
        res = youtube_export.export_playlist(
            playlist_id=req.playlist_id,
            custom_title=req.title,
            custom_description=req.description,
            privacy_status=req.privacy_status or "unlisted",
        )
        return {"success": True, "export_result": res}
    except Exception as exc:
        logger.exception("Failed to export playlist %d: %s", req.playlist_id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
