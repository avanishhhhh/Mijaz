"""
api/main.py

FastAPI Application Entry Point for Personal Music Intelligence System (PMIS 2.0 / Mijaz).
"""

import sys
import os

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import asyncio
from contextlib import asynccontextmanager

from database.database import initialize_database
from logger import get_logger

from api.routes.library import router as library_router
from api.routes.analytics import router as analytics_router
from api.routes.intelligence import router as intelligence_router
from api.routes.ingestion import router as ingestion_router
from api.routes.queue import router as queue_router
from api.routes.admin import router as admin_router

logger = get_logger(__name__)

# Initialize database tables & schema
initialize_database()

async def _startup_sync():
    """One-time startup task to sync YouTube playlist changes and analyze pending audio signals."""
    # Brief initial delay to let server finish binding and warming up
    await asyncio.sleep(10)
    try:
        import database.repositories as repositories
        mappings = repositories.get_all_youtube_playlist_mappings()
        if mappings:
            logger.info("[Startup-Sync] Running one-time startup YouTube playlist sync check...")
            import integrations.youtube_sync as youtube_sync
            await asyncio.to_thread(youtube_sync.run_sync, strategy="KEEP_YOUTUBE")
        
        # Automatically analyze any pending audio features (BPM, Camelot Keys, LUFS Loudness)
        analyzed = await asyncio.to_thread(repositories.auto_analyze_pending_audio_signals)
        if analyzed > 0:
            logger.info("[Startup-Analysis] Analyzed audio signals for %d pending tracks on startup.", analyzed)
    except Exception as exc:
        logger.warning("[Startup-Sync] Startup sync warning: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_task = asyncio.create_task(_startup_sync())
    yield
    startup_task.cancel()


app = FastAPI(
    title="Mizaaj • PMIS 2.0 API Gateway",
    description="REST & SSE API layer wrapping PMIS 2.0 Python Core Engine",
    version="2.0.0",
    lifespan=lifespan,
)

# Enable CORS for Next.js dev server & local frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all route routers
app.include_router(library_router)
app.include_router(analytics_router)
app.include_router(intelligence_router)
app.include_router(ingestion_router)
app.include_router(queue_router)
app.include_router(admin_router)


@app.get("/")
def root():
    return {
        "brand": "Mizaaj • Personal Music Intelligence",
        "system": "PMIS 2.0",
        "api_docs": "/docs",
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.main:app", host="0.0.0.0", port=8000, reload=True)
