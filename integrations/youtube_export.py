"""
integrations/youtube_export.py

PMIS → YouTube Playlist Export Service for Personal Music Intelligence System (PMIS 2.0).

Handles:
    - Building read-only ExportPreview for PMIS playlists (verifying canonical video IDs with batched YouTube API calls)
    - Executing YouTube playlist export with real progress reporting and duplicate protection
    - Persisting PMIS ↔ YouTube playlist mapping
    - Handling partial failure and safe, duplicate-free retries by inspecting actual YouTube playlist state
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from google.auth.exceptions import GoogleAuthError, RefreshError
from googleapiclient.errors import HttpError

import database.repositories as repositories
from database.models import Playlist, Track
import integrations.youtube_client as youtube_client
from integrations.youtube_exporter import _is_per_video_error
from logger import get_logger

logger = get_logger(__name__)


def _utcnow_iso() -> str:
    """Return current ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExportTrackItem:
    """Read-only representation of a single track's exportability status."""

    position: int
    track_id: int
    clean_title: str
    primary_artist: str | None
    youtube_video_id: str
    availability: str  # "AVAILABLE" or "UNAVAILABLE"
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "position": self.position,
            "track_id": self.track_id,
            "clean_title": self.clean_title,
            "primary_artist": self.primary_artist,
            "youtube_video_id": self.youtube_video_id,
            "availability": self.availability,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ExportPreview:
    """Read-only preview representation of a PMIS playlist export."""

    pmis_playlist_id: int
    playlist_name: str
    description: str | None
    total_tracks: int
    exportable_tracks: int
    unavailable_tracks: int
    duplicate_tracks: int
    already_mapped_youtube_playlist_id: str | None
    track_items: list[ExportTrackItem]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pmis_playlist_id": self.pmis_playlist_id,
            "playlist_name": self.playlist_name,
            "description": self.description,
            "total_tracks": self.total_tracks,
            "exportable_tracks": self.exportable_tracks,
            "unavailable_tracks": self.unavailable_tracks,
            "duplicate_tracks": self.duplicate_tracks,
            "already_mapped_youtube_playlist_id": self.already_mapped_youtube_playlist_id,
            "track_items": [item.to_dict() for item in self.track_items],
        }


@dataclass(frozen=True)
class ExportResult:
    """Structured result of a YouTube playlist export operation."""

    status: str  # "SUCCESS", "SUCCESS_WITH_SKIPS", "PARTIAL", "FAILED", "ALREADY_MAPPED", "CANCELLED"
    pmis_playlist_id: int
    youtube_playlist_id: str | None
    youtube_playlist_url: str | None
    requested_tracks: int
    exported_tracks: int
    skipped_count: int
    failed_tracks: list[ExportTrackItem]
    warnings: list[str]
    started_at: str
    completed_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "pmis_playlist_id": self.pmis_playlist_id,
            "youtube_playlist_id": self.youtube_playlist_id,
            "youtube_playlist_url": self.youtube_playlist_url,
            "requested_tracks": self.requested_tracks,
            "exported_tracks": self.exported_tracks,
            "skipped_count": self.skipped_count,
            "failed_tracks": [t.to_dict() for t in self.failed_tracks],
            "warnings": list(self.warnings),
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


# ---------------------------------------------------------------------------
# Export Preview (Read-Only)
# ---------------------------------------------------------------------------


def build_export_preview(pmis_playlist_id: int) -> ExportPreview:
    """Build a read-only preview for exporting a PMIS playlist to YouTube.

    Does NOT create a YouTube playlist, add videos, or modify the database.
    Verifies track video availability using batched API calls.
    """
    playlist: Playlist | None = repositories.get_playlist_by_id(pmis_playlist_id)
    if playlist is None:
        raise LookupError(f"PMIS playlist_id={pmis_playlist_id} not found.")

    tracks: list[Track] = repositories.get_playlist_tracks(pmis_playlist_id)
    existing_mapping: str | None = repositories.get_youtube_playlist_mapping(pmis_playlist_id)

    if not tracks:
        return ExportPreview(
            pmis_playlist_id=pmis_playlist_id,
            playlist_name=playlist.playlist_name,
            description=playlist.description,
            total_tracks=0,
            exportable_tracks=0,
            unavailable_tracks=0,
            duplicate_tracks=0,
            already_mapped_youtube_playlist_id=existing_mapping,
            track_items=[],
        )

    # Extract non-empty video IDs for batched YouTube details check
    raw_vids = [t.youtube_video_id.strip() for t in tracks if t.youtube_video_id and t.youtube_video_id.strip()]
    unique_vids = list(dict.fromkeys(raw_vids))

    # Batched API verification
    details_map: dict[str, Any] = {}
    if unique_vids:
        try:
            conn_status = youtube_client.get_connection_status()
            if conn_status.state == youtube_client.YouTubeConnectionState.CONNECTED:
                details_map = youtube_client.get_video_details(unique_vids)
        except Exception as err:
            logger.warning("Could not batch check video details on YouTube: %s", err)

    track_items: list[ExportTrackItem] = []
    seen_video_ids: set[str] = set()

    exportable_count = 0
    unavailable_count = 0
    duplicate_count = 0

    for idx, track in enumerate(tracks, start=1):
        vid = track.youtube_video_id.strip() if track.youtube_video_id else ""

        if not vid:
            track_items.append(
                ExportTrackItem(
                    position=idx,
                    track_id=track.track_id,
                    clean_title=track.clean_title,
                    primary_artist=track.primary_artist,
                    youtube_video_id="",
                    availability="UNAVAILABLE",
                    reason="Missing YouTube video ID",
                )
            )
            unavailable_count += 1
            continue

        if vid in seen_video_ids:
            track_items.append(
                ExportTrackItem(
                    position=idx,
                    track_id=track.track_id,
                    clean_title=track.clean_title,
                    primary_artist=track.primary_artist,
                    youtube_video_id=vid,
                    availability="UNAVAILABLE",
                    reason="Duplicate video ID in PMIS playlist",
                )
            )
            duplicate_count += 1
            unavailable_count += 1
            continue

        # Check API batch response if available
        if details_map and vid not in details_map:
            track_items.append(
                ExportTrackItem(
                    position=idx,
                    track_id=track.track_id,
                    clean_title=track.clean_title,
                    primary_artist=track.primary_artist,
                    youtube_video_id=vid,
                    availability="UNAVAILABLE",
                    reason="Video unavailable or deleted on YouTube",
                )
            )
            unavailable_count += 1
            continue

        seen_video_ids.add(vid)
        exportable_count += 1
        track_items.append(
            ExportTrackItem(
                position=idx,
                track_id=track.track_id,
                clean_title=track.clean_title,
                primary_artist=track.primary_artist,
                youtube_video_id=vid,
                availability="AVAILABLE",
                reason=None,
            )
        )

    return ExportPreview(
        pmis_playlist_id=pmis_playlist_id,
        playlist_name=playlist.playlist_name,
        description=playlist.description,
        total_tracks=len(tracks),
        exportable_tracks=exportable_count,
        unavailable_tracks=unavailable_count,
        duplicate_tracks=duplicate_count,
        already_mapped_youtube_playlist_id=existing_mapping,
        track_items=track_items,
    )


# ---------------------------------------------------------------------------
# Export Execution
# ---------------------------------------------------------------------------


def execute_export(
    pmis_playlist_id: int,
    custom_playlist_name: str | None = None,
    custom_description: str | None = None,
    privacy_status: str = "unlisted",
    force_create_new: bool = False,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> ExportResult:
    """Execute PMIS → YouTube playlist export after explicit user confirmation.

    Creates YouTube playlist, adds eligible tracks in PMIS position order,
    and persists PMIS ↔ YouTube playlist mapping.
    """
    started_at = _utcnow_iso()

    # 1. Validate PMIS playlist
    playlist: Playlist | None = repositories.get_playlist_by_id(pmis_playlist_id)
    if playlist is None:
        raise LookupError(f"PMIS playlist_id={pmis_playlist_id} not found.")

    # 2. Check connection status (Export requires OAuth 2.0 user credentials)
    conn_status = youtube_client.get_connection_status(require_oauth=True)
    if conn_status.state != youtube_client.YouTubeConnectionState.CONNECTED:
        return ExportResult(
            status="FAILED",
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=None,
            youtube_playlist_url=None,
            requested_tracks=0,
            exported_tracks=0,
            skipped_count=0,
            failed_tracks=[],
            warnings=["🔐 YouTube authorization required. PMIS needs permission to export this playlist to your YouTube account."],
            started_at=started_at,
            completed_at=_utcnow_iso(),
        )

    target_name = (custom_playlist_name or playlist.playlist_name).strip()
    target_desc = (custom_description if custom_description is not None else (playlist.description or "Created with PMIS")).strip()

    # 3. Check existing mapping
    existing_mapping = repositories.get_youtube_playlist_mapping(pmis_playlist_id) if not force_create_new else None

    youtube_playlist_id: str | None = None
    created_new_playlist = False

    if existing_mapping:
        # Check if mapped YouTube playlist is still valid on YouTube
        try:
            youtube_client.get_playlist(existing_mapping)
            youtube_playlist_id = existing_mapping
            logger.info("PMIS playlist_id=%d already mapped to youtube_playlist_id=%s", pmis_playlist_id, youtube_playlist_id)
        except Exception:
            logger.warning("Existing mapped playlist_id=%s not found on YouTube, will create new.", existing_mapping)
            youtube_playlist_id = None

    youtube = youtube_client.get_youtube_client(require_oauth=True)

    # 4. Create or Update YouTube playlist
    if youtube_playlist_id is None:
        if progress_callback:
            progress_callback("CREATING_PLAYLIST", 0, 1)

        body = {
            "snippet": {
                "title": target_name,
                "description": target_desc,
            },
            "status": {
                "privacyStatus": privacy_status,
            },
        }

        try:
            res = youtube.playlists().insert(part="snippet,status", body=body).execute()
            youtube_playlist_id = res["id"]
            created_new_playlist = True
            logger.info("Created YouTube playlist '%s' with ID: %s (privacy=%s)", target_name, youtube_playlist_id, privacy_status)

            # PERSIST MAPPING IMMEDIATELY upon receiving valid youtube_playlist_id
            repositories.save_youtube_playlist_mapping(pmis_playlist_id, youtube_playlist_id)
        except Exception as err:
            logger.error("Failed to create YouTube playlist '%s': %s", target_name, err)
            err_msg = str(err)
            if "youtubeSignupRequired" in err_msg:
                err_msg = (
                    "Your Google account does not have a YouTube Channel created yet. "
                    "Please visit https://www.youtube.com/create_channel to create your channel, then try again."
                )
            return ExportResult(
                status="FAILED",
                pmis_playlist_id=pmis_playlist_id,
                youtube_playlist_id=None,
                youtube_playlist_url=None,
                requested_tracks=0,
                exported_tracks=0,
                skipped_count=0,
                failed_tracks=[],
                warnings=[f"Failed to create YouTube playlist: {err_msg}"],
                started_at=started_at,
                completed_at=_utcnow_iso(),
            )
    else:
        # Update existing playlist title, description, and privacy on YouTube
        try:
            youtube.playlists().update(
                part="snippet,status",
                body={
                    "id": youtube_playlist_id,
                    "snippet": {
                        "title": target_name,
                        "description": target_desc,
                    },
                    "status": {
                        "privacyStatus": privacy_status,
                    },
                },
            ).execute()
            logger.info("Updated existing YouTube playlist '%s' metadata (title=%s, privacy=%s)", youtube_playlist_id, target_name, privacy_status)
        except Exception as upd_err:
            logger.warning("Could not update metadata for YouTube playlist '%s': %s", youtube_playlist_id, upd_err)

    playlist_url = f"https://www.youtube.com/playlist?list={youtube_playlist_id}"

    # 5. Build preview to identify tracks
    preview = build_export_preview(pmis_playlist_id)
    total_requested = len(preview.track_items)
    eligible_items = [t for t in preview.track_items if t.availability == "AVAILABLE"]

    # If already mapped and no missing tracks, return ALREADY_MAPPED status
    if not created_new_playlist and existing_mapping:
        # Check current items in YouTube playlist to avoid duplicate insertion
        existing_yt_items = youtube_client.get_playlist_items(youtube_playlist_id)
        existing_yt_vids = {item.youtube_video_id for item in existing_yt_items if item.youtube_video_id}

        eligible_items = [t for t in eligible_items if t.youtube_video_id not in existing_yt_vids]

        if not eligible_items:
            return ExportResult(
                status="ALREADY_MAPPED",
                pmis_playlist_id=pmis_playlist_id,
                youtube_playlist_id=youtube_playlist_id,
                youtube_playlist_url=playlist_url,
                requested_tracks=total_requested,
                exported_tracks=len(existing_yt_vids),
                skipped_count=preview.unavailable_tracks,
                failed_tracks=[],
                warnings=["Playlist is already connected to YouTube and all eligible tracks are present."],
                started_at=started_at,
                completed_at=_utcnow_iso(),
            )

    # 6. Add eligible tracks in PMIS position order
    exported_count = 0
    failed_tracks: list[ExportTrackItem] = []
    seen_vids: set[str] = set()

    # If reusing existing playlist, pre-fetch existing items to prevent duplicates
    if not created_new_playlist:
        try:
            yt_items = youtube_client.get_playlist_items(youtube_playlist_id)
            seen_vids = {item.youtube_video_id for item in yt_items if item.youtube_video_id}
        except Exception:
            pass

    for idx, item in enumerate(eligible_items, start=1):
        if progress_callback:
            progress_callback("ADDING_TRACKS", idx, len(eligible_items))

        vid = item.youtube_video_id.strip()

        if vid in seen_vids:
            logger.info("Video %s already exists in YouTube playlist %s, skipping.", vid, youtube_playlist_id)
            exported_count += 1
            continue

        item_body = {
            "snippet": {
                "playlistId": youtube_playlist_id,
                "resourceId": {
                    "kind": "youtube#video",
                    "videoId": vid,
                },
            }
        }

        try:
            youtube.playlistItems().insert(part="snippet", body=item_body).execute()
            exported_count += 1
            seen_vids.add(vid)
            logger.debug("Added track '%s' (%s) to YouTube playlist %s", item.clean_title, vid, youtube_playlist_id)
        except Exception as err:
            if _is_per_video_error(err):
                logger.warning("Per-video error adding track %s (%s): %s", item.clean_title, vid, err)
                failed_tracks.append(
                    ExportTrackItem(
                        position=item.position,
                        track_id=item.track_id,
                        clean_title=item.clean_title,
                        primary_artist=item.primary_artist,
                        youtube_video_id=vid,
                        availability="UNAVAILABLE",
                        reason=f"YouTube insertion failed: {err}",
                    )
                )
            else:
                logger.error("Systemic API error adding track %s (%s): %s", item.clean_title, vid, err)
                failed_tracks.append(
                    ExportTrackItem(
                        position=item.position,
                        track_id=item.track_id,
                        clean_title=item.clean_title,
                        primary_artist=item.primary_artist,
                        youtube_video_id=vid,
                        availability="UNAVAILABLE",
                        reason=f"Systemic API error: {err}",
                    )
                )

    # 7. Determine status
    total_skipped = preview.unavailable_tracks + len(failed_tracks)
    warnings: list[str] = []

    if failed_tracks:
        if exported_count > 0:
            status = "PARTIAL"
            warnings.append(f"{len(failed_tracks)} track(s) failed to be added to YouTube.")
        else:
            status = "FAILED"
            warnings.append("All requested tracks failed to export to YouTube.")
    else:
        if preview.unavailable_tracks > 0:
            status = "SUCCESS_WITH_SKIPS"
            warnings.append(f"{preview.unavailable_tracks} unavailable track(s) were skipped.")
        else:
            status = "SUCCESS"

    return ExportResult(
        status=status,
        pmis_playlist_id=pmis_playlist_id,
        youtube_playlist_id=youtube_playlist_id,
        youtube_playlist_url=playlist_url,
        requested_tracks=total_requested,
        exported_tracks=exported_count,
        skipped_count=total_skipped,
        failed_tracks=failed_tracks,
        warnings=warnings,
        started_at=started_at,
        completed_at=_utcnow_iso(),
    )


# ---------------------------------------------------------------------------
# Retry Safety
# ---------------------------------------------------------------------------


def retry_failed_tracks(
    pmis_playlist_id: int,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> ExportResult:
    """Safely retry exporting missing tracks without creating duplicate YouTube playlists or items.

    Inspects actual YouTube playlist state to exclude videos already present.
    """
    return execute_export(
        pmis_playlist_id=pmis_playlist_id,
        progress_callback=progress_callback,
    )


def export_playlist(
    playlist_id: int,
    custom_title: str | None = None,
    custom_description: str | None = None,
    privacy_status: str = "unlisted",
) -> dict[str, Any]:
    """Convenience entry point for API endpoints to export a PMIS playlist to YouTube."""
    res = execute_export(
        pmis_playlist_id=playlist_id,
        custom_playlist_name=custom_title,
        custom_description=custom_description,
        privacy_status=privacy_status,
    )
    return res.to_dict()
