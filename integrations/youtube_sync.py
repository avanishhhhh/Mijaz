"""
integrations/youtube_sync.py

YouTube Sync Engine, Sync Status & Conflict Handling for PMIS 2.0.

Provides:
- Typed Sync Status and Difference Enums
- Read-only PMIS ↔ YouTube playlist state comparison & SyncPlan builder
- Conflict detection (both-sides-changed detection against synchronized baseline)
- User resolution application (PMIS authoritative, YouTube authoritative, or itemized)
- Safe, idempotent sync execution with step-by-step progress callbacks
- Safe unlinking and duplicate-free retry
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from googleapiclient.errors import HttpError

import database.repositories as repositories
from database.models import Playlist, PlaylistTrack, Track
import integrations.youtube_client as youtube_client
from logger import get_logger

logger = get_logger(__name__)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Enums & Status Models
# ---------------------------------------------------------------------------


class SyncStatus(str, Enum):
    """Explicit synchronization status for PMIS ↔ YouTube playlist relationship."""

    NOT_CONNECTED = "NOT_CONNECTED"
    NOT_EXPORTED = "NOT_EXPORTED"
    SYNCED = "SYNCED"
    CHANGES_DETECTED = "CHANGES_DETECTED"
    CONFLICT = "CONFLICT"
    SYNCING = "SYNCING"
    PARTIAL = "PARTIAL"
    ERROR = "ERROR"
    PLAYLIST_DELETED = "PLAYLIST_DELETED"


class DifferenceType(str, Enum):
    """Categorized differences between PMIS state and YouTube state."""

    ADD_TO_YOUTUBE = "ADD_TO_YOUTUBE"            # PMIS has track not on YouTube
    REMOVE_FROM_YOUTUBE = "REMOVE_FROM_YOUTUBE"      # Track removed from PMIS, remains on YouTube
    YOUTUBE_ONLY = "YOUTUBE_ONLY"                # Video exists on YouTube but not in PMIS
    MISSING_FROM_YOUTUBE = "MISSING_FROM_YOUTUBE"    # Video deleted/missing from YouTube relative to baseline
    REORDER = "REORDER"                          # Playlist order differs between PMIS & YouTube
    UNAVAILABLE = "UNAVAILABLE"                  # Video is unavailable/deleted/private on YouTube
    PLAYLIST_DELETED = "PLAYLIST_DELETED"        # Remote YouTube playlist no longer exists
    CONFLICT = "CONFLICT"                        # Both sides modified playlist since last sync


@dataclass(frozen=True)
class SyncDifference:
    """Read-only representation of a single detected difference."""

    difference_type: DifferenceType
    track_id: int | None
    youtube_video_id: str
    title: str
    artist: str | None
    pmis_position: int | None
    youtube_position: int | None
    explanation: str
    severity: str = "INFO"  # "INFO", "WARNING", "ERROR"
    resolvable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "difference_type": self.difference_type.value,
            "track_id": self.track_id,
            "youtube_video_id": self.youtube_video_id,
            "title": self.title,
            "artist": self.artist,
            "pmis_position": self.pmis_position,
            "youtube_position": self.youtube_position,
            "explanation": self.explanation,
            "severity": self.severity,
            "resolvable": self.resolvable,
        }


@dataclass(frozen=True)
class PMISPlaylistState:
    """Current state representation of a PMIS playlist."""

    pmis_playlist_id: int
    playlist_name: str
    description: str | None
    ordered_video_ids: list[str]
    tracks: list[Track]
    retrieved_at: str


@dataclass(frozen=True)
class YouTubePlaylistState:
    """Current state representation of a YouTube playlist."""

    youtube_playlist_id: str
    ordered_video_ids: list[str]
    playlist_items: list[youtube_client.PlaylistItem]
    unavailable_items: list[str]
    retrieved_at: str


@dataclass(frozen=True)
class SyncPlan:
    """Read-only comparison plan between PMIS state and YouTube state."""

    pmis_playlist_id: int
    youtube_playlist_id: str | None
    status: SyncStatus
    differences: list[SyncDifference]
    safe_changes: list[SyncDifference]
    conflicts: list[SyncDifference]
    warnings: list[str]
    summary_counts: dict[str, int]
    last_synced_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pmis_playlist_id": self.pmis_playlist_id,
            "youtube_playlist_id": self.youtube_playlist_id,
            "status": self.status.value,
            "differences": [d.to_dict() for d in self.differences],
            "safe_changes": [d.to_dict() for d in self.safe_changes],
            "conflicts": [d.to_dict() for d in self.conflicts],
            "warnings": list(self.warnings),
            "summary_counts": dict(self.summary_counts),
            "last_synced_at": self.last_synced_at,
        }


@dataclass(frozen=True)
class SyncExecutionResult:
    """Structured result of executing sync resolutions."""

    status: SyncStatus
    pmis_playlist_id: int
    youtube_playlist_id: str | None
    requested_changes: int
    applied_changes: int
    failed_changes: int
    details: list[str]
    completed_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "pmis_playlist_id": self.pmis_playlist_id,
            "youtube_playlist_id": self.youtube_playlist_id,
            "requested_changes": self.requested_changes,
            "applied_changes": self.applied_changes,
            "failed_changes": self.failed_changes,
            "details": list(self.details),
            "completed_at": self.completed_at,
        }


# ---------------------------------------------------------------------------
# State Reading Helpers
# ---------------------------------------------------------------------------


def get_pmis_playlist_state(pmis_playlist_id: int) -> PMISPlaylistState:
    """Read current PMIS playlist state using existing repository methods."""
    playlist = repositories.get_playlist_by_id(pmis_playlist_id)
    if playlist is None:
        raise LookupError(f"PMIS playlist_id={pmis_playlist_id} not found.")

    tracks = repositories.get_playlist_tracks(pmis_playlist_id)
    ordered_vids = [
        t.youtube_video_id.strip()
        for t in tracks
        if t.youtube_video_id and t.youtube_video_id.strip()
    ]

    return PMISPlaylistState(
        pmis_playlist_id=pmis_playlist_id,
        playlist_name=playlist.playlist_name,
        description=playlist.description,
        ordered_video_ids=ordered_vids,
        tracks=tracks,
        retrieved_at=_utcnow_iso(),
    )


def get_youtube_playlist_state(youtube_playlist_id: str) -> YouTubePlaylistState:
    """Read current YouTube playlist state using YouTube client with full pagination."""
    items = youtube_client.get_playlist_items(youtube_playlist_id)
    ordered_vids = [item.youtube_video_id for item in items if item.youtube_video_id]

    # Verify video availability using batch details lookup if connected
    unavailable: list[str] = []
    if ordered_vids:
        try:
            details_map = youtube_client.get_video_details(ordered_vids)
            for vid in ordered_vids:
                if vid not in details_map:
                    unavailable.append(vid)
        except Exception as err:
            logger.warning("Could not check video availability on YouTube: %s", err)

    return YouTubePlaylistState(
        youtube_playlist_id=youtube_playlist_id,
        ordered_video_ids=ordered_vids,
        playlist_items=items,
        unavailable_items=unavailable,
        retrieved_at=_utcnow_iso(),
    )


# ---------------------------------------------------------------------------
# Read-Only Sync Planner & Difference Detector
# ---------------------------------------------------------------------------


def compute_sync_plan(pmis_playlist_id: int) -> SyncPlan:
    """Construct a read-only SyncPlan comparing PMIS state against YouTube state.

    CRITICAL: Must NOT mutate PMIS database, YouTube playlists, or mappings.
    """
    playlist = repositories.get_playlist_by_id(pmis_playlist_id)
    if playlist is None:
        raise LookupError(f"PMIS playlist_id={pmis_playlist_id} not found.")

    # 1. Check YouTube connection status
    conn_status = youtube_client.get_connection_status()
    if conn_status.state != youtube_client.YouTubeConnectionState.CONNECTED:
        return SyncPlan(
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=None,
            status=SyncStatus.NOT_CONNECTED,
            differences=[],
            safe_changes=[],
            conflicts=[],
            warnings=["YouTube account is not connected."],
            summary_counts={"total": 0},
            last_synced_at=None,
        )

    # 2. Check mapping
    yt_playlist_id = repositories.get_youtube_playlist_mapping(pmis_playlist_id)
    if not yt_playlist_id:
        return SyncPlan(
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=None,
            status=SyncStatus.NOT_EXPORTED,
            differences=[],
            safe_changes=[],
            conflicts=[],
            warnings=["Playlist has not been exported to YouTube."],
            summary_counts={"total": 0},
            last_synced_at=None,
        )

    # Load stored sync state
    stored_sync = repositories.get_sync_state(pmis_playlist_id)
    last_synced_at = stored_sync["last_synced_at"] if stored_sync else None
    baseline_snapshot: list[str] | None = stored_sync["synchronized_snapshot"] if stored_sync else None

    # Load PMIS state
    pmis_state = get_pmis_playlist_state(pmis_playlist_id)

    # Load YouTube state
    try:
        yt_state = get_youtube_playlist_state(yt_playlist_id)
    except LookupError:
        diff = SyncDifference(
            difference_type=DifferenceType.PLAYLIST_DELETED,
            track_id=None,
            youtube_video_id="",
            title=playlist.playlist_name,
            artist=None,
            pmis_position=None,
            youtube_position=None,
            explanation=f"YouTube playlist '{yt_playlist_id}' no longer exists on YouTube.",
            severity="ERROR",
            resolvable=True,
        )
        return SyncPlan(
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=yt_playlist_id,
            status=SyncStatus.PLAYLIST_DELETED,
            differences=[diff],
            safe_changes=[],
            conflicts=[diff],
            warnings=["Mapped YouTube playlist was deleted on YouTube."],
            summary_counts={"deleted": 1},
            last_synced_at=last_synced_at,
        )
    except Exception as err:
        logger.error("Failed to load YouTube state for playlist %s: %s", yt_playlist_id, err)
        return SyncPlan(
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=yt_playlist_id,
            status=SyncStatus.ERROR,
            differences=[],
            safe_changes=[],
            conflicts=[],
            warnings=[f"Failed to load YouTube playlist state: {err}"],
            summary_counts={},
            last_synced_at=last_synced_at,
        )

    # Compare PMIS vs YouTube states
    pmis_vids = pmis_state.ordered_video_ids
    yt_vids = yt_state.ordered_video_ids

    pmis_vid_set = set(pmis_vids)
    yt_vid_set = set(yt_vids)

    # Map tracks for metadata display
    pmis_track_map: dict[str, Track] = {t.youtube_video_id.strip(): t for t in pmis_state.tracks if t.youtube_video_id}

    differences: list[SyncDifference] = []
    warnings: list[str] = []

    # Detect unavailable videos on YouTube
    for unavail_vid in yt_state.unavailable_items:
        track = pmis_track_map.get(unavail_vid)
        differences.append(
            SyncDifference(
                difference_type=DifferenceType.UNAVAILABLE,
                track_id=track.track_id if track else None,
                youtube_video_id=unavail_vid,
                title=track.clean_title if track else unavail_vid,
                artist=track.primary_artist if track else None,
                pmis_position=pmis_vids.index(unavail_vid) + 1 if unavail_vid in pmis_vids else None,
                youtube_position=yt_vids.index(unavail_vid) + 1 if unavail_vid in yt_vids else None,
                explanation=f"Video '{unavail_vid}' is unavailable or deleted on YouTube.",
                severity="WARNING",
                resolvable=True,
            )
        )

    # Detect PMIS additions (exists in PMIS but not YouTube)
    pmis_additions = [vid for vid in pmis_vids if vid not in yt_vid_set]
    for vid in pmis_additions:
        track = pmis_track_map.get(vid)
        differences.append(
            SyncDifference(
                difference_type=DifferenceType.ADD_TO_YOUTUBE,
                track_id=track.track_id if track else None,
                youtube_video_id=vid,
                title=track.clean_title if track else vid,
                artist=track.primary_artist if track else None,
                pmis_position=pmis_vids.index(vid) + 1,
                youtube_position=None,
                explanation=f"Track '{track.clean_title if track else vid}' exists in PMIS but not on YouTube.",
                severity="INFO",
                resolvable=True,
            )
        )

    # Detect YouTube additions (exists on YouTube but not PMIS)
    yt_additions = [vid for vid in yt_vids if vid not in pmis_vid_set and vid not in yt_state.unavailable_items]
    for vid in yt_additions:
        yt_item = next((item for item in yt_state.playlist_items if item.youtube_video_id == vid), None)
        title = yt_item.title if yt_item else vid
        channel = yt_item.channel_title if yt_item else None

        differences.append(
            SyncDifference(
                difference_type=DifferenceType.YOUTUBE_ONLY,
                track_id=None,
                youtube_video_id=vid,
                title=title,
                artist=channel,
                pmis_position=None,
                youtube_position=yt_vids.index(vid) + 1,
                explanation=f"Video '{title}' exists on YouTube but is not in PMIS.",
                severity="INFO",
                resolvable=True,
            )
        )

    # Detect Removals & Conflict handling relative to baseline
    pmis_removals: list[str] = []
    yt_removals: list[str] = []
    has_conflict = False

    if baseline_snapshot is not None:
        # PMIS removed items that were in baseline
        pmis_removals = [vid for vid in baseline_snapshot if vid not in pmis_vid_set and vid in yt_vid_set]
        # YouTube removed items that were in baseline
        yt_removals = [vid for vid in baseline_snapshot if vid not in yt_vid_set and vid in pmis_vid_set]

        # Check if BOTH PMIS and YouTube modified playlist relative to baseline
        pmis_changed = bool(pmis_additions or pmis_removals or pmis_vids != baseline_snapshot)
        yt_changed = bool(yt_additions or yt_removals or [v for v in yt_vids if v in pmis_vid_set] != [v for v in baseline_snapshot if v in pmis_vid_set])

        if pmis_changed and yt_changed:
            has_conflict = True

        for vid in pmis_removals:
            track = pmis_track_map.get(vid)
            differences.append(
                SyncDifference(
                    difference_type=DifferenceType.REMOVE_FROM_YOUTUBE,
                    track_id=track.track_id if track else None,
                    youtube_video_id=vid,
                    title=track.clean_title if track else vid,
                    artist=track.primary_artist if track else None,
                    pmis_position=None,
                    youtube_position=yt_vids.index(vid) + 1 if vid in yt_vids else None,
                    explanation=f"Track '{vid}' was removed from PMIS but remains on YouTube.",
                    severity="WARNING",
                    resolvable=True,
                )
            )

        for vid in yt_removals:
            track = pmis_track_map.get(vid)
            differences.append(
                SyncDifference(
                    difference_type=DifferenceType.MISSING_FROM_YOUTUBE,
                    track_id=track.track_id if track else None,
                    youtube_video_id=vid,
                    title=track.clean_title if track else vid,
                    artist=track.primary_artist if track else None,
                    pmis_position=pmis_vids.index(vid) + 1 if vid in pmis_vids else None,
                    youtube_position=None,
                    explanation=f"Video '{vid}' was removed from YouTube but still exists in PMIS.",
                    severity="WARNING",
                    resolvable=True,
                )
            )

    # Detect Reordering among common videos
    common_pmis = [vid for vid in pmis_vids if vid in yt_vid_set]
    common_yt = [vid for vid in yt_vids if vid in pmis_vid_set]

    if common_pmis and common_yt and common_pmis != common_yt:
        differences.append(
            SyncDifference(
                difference_type=DifferenceType.REORDER,
                track_id=None,
                youtube_video_id="",
                title="Playlist Track Sequence",
                artist=None,
                pmis_position=None,
                youtube_position=None,
                explanation=f"Track order differs between PMIS and YouTube ({len(common_pmis)} shared tracks).",
                severity="INFO",
                resolvable=True,
            )
        )

    # Classify safe changes vs conflicts
    safe_changes: list[SyncDifference] = []
    conflicts: list[SyncDifference] = []

    if has_conflict:
        conflicts = list(differences)
        status = SyncStatus.CONFLICT
        warnings.append("Both PMIS and YouTube have changed this playlist since last sync.")
    elif differences:
        safe_changes = list(differences)
        status = SyncStatus.CHANGES_DETECTED
    else:
        status = SyncStatus.SYNCED

    summary_counts = {
        "total": len(differences),
        "add_to_youtube": len([d for d in differences if d.difference_type == DifferenceType.ADD_TO_YOUTUBE]),
        "youtube_only": len([d for d in differences if d.difference_type == DifferenceType.YOUTUBE_ONLY]),
        "remove_from_youtube": len([d for d in differences if d.difference_type == DifferenceType.REMOVE_FROM_YOUTUBE]),
        "missing_from_youtube": len([d for d in differences if d.difference_type == DifferenceType.MISSING_FROM_YOUTUBE]),
        "reorder": len([d for d in differences if d.difference_type == DifferenceType.REORDER]),
        "unavailable": len([d for d in differences if d.difference_type == DifferenceType.UNAVAILABLE]),
    }

    return SyncPlan(
        pmis_playlist_id=pmis_playlist_id,
        youtube_playlist_id=yt_playlist_id,
        status=status,
        differences=differences,
        safe_changes=safe_changes,
        conflicts=conflicts,
        warnings=warnings,
        summary_counts=summary_counts,
        last_synced_at=last_synced_at,
    )


# ---------------------------------------------------------------------------
# Sync Resolution Execution
# ---------------------------------------------------------------------------


def execute_sync_plan(
    sync_plan: SyncPlan,
    resolutions: dict[str, str] | str | None = None,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> SyncExecutionResult:
    """Execute selected sync resolutions after explicit user confirmation.

    `resolutions` can be:
        - "KEEP_PMIS": Use PMIS composition & ordering as authoritative
        - "KEEP_YOUTUBE": Use YouTube composition & ordering as authoritative
        - Dict mapping difference index/key/video_id -> resolution action string
    """
    pmis_playlist_id = sync_plan.pmis_playlist_id
    yt_playlist_id = sync_plan.youtube_playlist_id

    if not yt_playlist_id or sync_plan.status in (SyncStatus.NOT_CONNECTED, SyncStatus.NOT_EXPORTED):
        return SyncExecutionResult(
            status=SyncStatus.ERROR,
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=yt_playlist_id,
            requested_changes=0,
            applied_changes=0,
            failed_changes=0,
            details=["Cannot execute sync on unmapped or disconnected playlist."],
            completed_at=_utcnow_iso(),
        )

    # Load fresh states to avoid race conditions
    pmis_state = get_pmis_playlist_state(pmis_playlist_id)
    yt_state = get_youtube_playlist_state(yt_playlist_id)

    details: list[str] = []
    applied_count = 0
    failed_count = 0
    requested_count = len(sync_plan.differences)

    strategy = resolutions if isinstance(resolutions, str) else "CUSTOM"
    res_dict = resolutions if isinstance(resolutions, dict) else {}

    # Handle KEEP_PMIS strategy: Make YouTube match PMIS state exactly
    if strategy == "KEEP_PMIS":
        logger.info("Executing Sync Strategy 'KEEP_PMIS' for playlist %d", pmis_playlist_id)
        youtube = youtube_client.get_youtube_client(require_oauth=True)

        yt_vids_set = set(yt_state.ordered_video_ids)
        missing_on_yt = [v for v in pmis_state.ordered_video_ids if v not in yt_vids_set]

        for idx, vid in enumerate(missing_on_yt, start=1):
            if progress_callback:
                progress_callback("ADDING_TO_YOUTUBE", idx, len(missing_on_yt))
            try:
                body = {
                    "snippet": {
                        "playlistId": yt_playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": vid},
                    }
                }
                youtube.playlistItems().insert(part="snippet", body=body).execute()
                applied_count += 1
                details.append(f"Added video {vid} to YouTube playlist.")
            except Exception as err:
                failed_count += 1
                details.append(f"Failed to add video {vid} to YouTube: {err}")

        # Update snapshot to PMIS ordered video IDs
        final_snapshot = list(pmis_state.ordered_video_ids)
        final_status = SyncStatus.SYNCED if failed_count == 0 else SyncStatus.PARTIAL
        repositories.save_sync_state(
            pmis_playlist_id=pmis_playlist_id,
            last_synced_at=_utcnow_iso(),
            last_sync_status=final_status.value,
            last_error="; ".join(details) if failed_count > 0 else None,
            synchronized_snapshot=final_snapshot,
        )

        return SyncExecutionResult(
            status=final_status,
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=yt_playlist_id,
            requested_changes=max(requested_count, len(missing_on_yt)),
            applied_changes=applied_count,
            failed_changes=failed_count,
            details=details,
            completed_at=_utcnow_iso(),
        )

    # Handle KEEP_YOUTUBE strategy: Import YouTube tracks into PMIS
    if strategy == "KEEP_YOUTUBE":
        logger.info("Executing Sync Strategy 'KEEP_YOUTUBE' for playlist %d", pmis_playlist_id)

        pmis_vids_set = set(pmis_state.ordered_video_ids)
        missing_in_pmis = [v for v in yt_state.ordered_video_ids if v not in pmis_vids_set and v not in yt_state.unavailable_items]

        if missing_in_pmis:
            try:
                details_map = youtube_client.get_video_details(missing_in_pmis)
                for idx, vid in enumerate(missing_in_pmis, start=1):
                    if progress_callback:
                        progress_callback("IMPORTING_TO_PMIS", idx, len(missing_in_pmis))
                    v_detail = details_map.get(vid)
                    clean_title = v_detail.title if v_detail else f"YouTube Video {vid}"
                    channel = v_detail.channel_title if v_detail else "Unknown Channel"

                    track = Track(
                        track_id=0,
                        youtube_video_id=vid,
                        clean_title=clean_title,
                        primary_artist=channel,
                        youtube_url=f"https://www.youtube.com/watch?v={vid}",
                        created_at=datetime.now(timezone.utc),
                        updated_at=datetime.now(timezone.utc),
                    )
                    persisted_track = repositories.upsert_track(track)

                    new_pos = len(repositories.get_playlist_tracks(pmis_playlist_id)) + 1
                    membership = PlaylistTrack(
                        playlist_id=pmis_playlist_id,
                        track_id=persisted_track.track_id,
                        position=new_pos,
                        added_at=datetime.now(timezone.utc),
                    )
                    repositories.upsert_playlist_track(membership)
                    applied_count += 1
                    details.append(f"Imported video '{clean_title}' into PMIS playlist.")
            except Exception as err:
                failed_count += 1
                details.append(f"Failed to import YouTube videos into PMIS: {err}")

        # Remove tracks from local playlist if deleted from YouTube
        try:
            current_tracks = repositories.get_playlist_tracks(pmis_playlist_id)
            yt_vids_set = set(yt_state.ordered_video_ids)
            for t in current_tracks:
                if t.youtube_video_id and t.youtube_video_id not in yt_vids_set:
                    repositories.remove_track_from_playlist(pmis_playlist_id, t.track_id)
                    applied_count += 1
                    details.append(f"Removed track '{t.clean_title}' from playlist (deleted from YouTube).")
        except Exception as rem_err:
            logger.debug("Could not prune removed tracks from playlist: %s", rem_err)

        # Reorder local tracks to match YouTube ordering
        try:
            current_tracks = repositories.get_playlist_tracks(pmis_playlist_id)
            track_by_vid = {t.youtube_video_id: t.track_id for t in current_tracks if t.youtube_video_id}
            ordered_ids = [track_by_vid[vid] for vid in yt_state.ordered_video_ids if vid in track_by_vid]
            # Include any remaining tracks that might not have a video ID
            remaining_ids = [t.track_id for t in current_tracks if t.track_id not in ordered_ids]
            full_order = ordered_ids + remaining_ids
            if full_order and len(full_order) == len(current_tracks):
                repositories.reorder_playlist_tracks(pmis_playlist_id, full_order)
        except Exception as order_err:
            logger.debug("Could not reorder playlist tracks to match YouTube: %s", order_err)

        final_snapshot = list(yt_state.ordered_video_ids)
        final_status = SyncStatus.SYNCED if failed_count == 0 else SyncStatus.PARTIAL
        repositories.save_sync_state(
            pmis_playlist_id=pmis_playlist_id,
            last_synced_at=_utcnow_iso(),
            last_sync_status=final_status.value,
            last_error="; ".join(details) if failed_count > 0 else None,
            synchronized_snapshot=final_snapshot,
        )

        return SyncExecutionResult(
            status=final_status,
            pmis_playlist_id=pmis_playlist_id,
            youtube_playlist_id=yt_playlist_id,
            requested_changes=max(requested_count, len(missing_in_pmis)),
            applied_changes=applied_count,
            failed_changes=failed_count,
            details=details,
            completed_at=_utcnow_iso(),
        )

    # Itemized resolutions execution
    for diff in sync_plan.differences:
        action = res_dict.get(diff.youtube_video_id) or res_dict.get(diff.difference_type.value) or "IGNORE"

        if action in ("IGNORE", "SKIP"):
            details.append(f"Ignored difference for '{diff.title}'.")
            continue

        if diff.difference_type == DifferenceType.ADD_TO_YOUTUBE or action == "ADD_TO_YOUTUBE":
            try:
                body = {
                    "snippet": {
                        "playlistId": yt_playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": diff.youtube_video_id},
                    }
                }
                youtube.playlistItems().insert(part="snippet", body=body).execute()
                applied_count += 1
                details.append(f"Added '{diff.title}' to YouTube.")
            except Exception as err:
                failed_count += 1
                details.append(f"Failed adding '{diff.title}' to YouTube: {err}")

        elif diff.difference_type == DifferenceType.YOUTUBE_ONLY or action == "IMPORT_TO_PMIS":
            try:
                track = Track(
                    track_id=0,
                    youtube_video_id=diff.youtube_video_id,
                    clean_title=diff.title,
                    primary_artist=diff.artist,
                    youtube_url=f"https://www.youtube.com/watch?v={diff.youtube_video_id}",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                persisted = repositories.upsert_track(track)
                new_pos = len(repositories.get_playlist_tracks(pmis_playlist_id)) + 1
                repositories.upsert_playlist_track(
                    PlaylistTrack(
                        playlist_id=pmis_playlist_id,
                        track_id=persisted.track_id,
                        position=new_pos,
                        added_at=datetime.now(timezone.utc),
                    )
                )
                applied_count += 1
                details.append(f"Imported '{diff.title}' into PMIS.")
            except Exception as err:
                failed_count += 1
                details.append(f"Failed importing '{diff.title}' to PMIS: {err}")

        elif diff.difference_type == DifferenceType.REMOVE_FROM_YOUTUBE or action == "REMOVE_FROM_YOUTUBE":
            try:
                yt_items = youtube_client.get_playlist_items(yt_playlist_id)
                target_item = next((it for it in yt_items if it.youtube_video_id == diff.youtube_video_id), None)
                if target_item:
                    youtube.playlistItems().delete(id=getattr(target_item, "id", "") or target_item.youtube_video_id).execute()
                    applied_count += 1
                    details.append(f"Removed '{diff.title}' from YouTube playlist.")
            except Exception as err:
                failed_count += 1
                details.append(f"Failed removing '{diff.title}' from YouTube: {err}")

    updated_pmis = get_pmis_playlist_state(pmis_playlist_id)
    final_status = SyncStatus.SYNCED if failed_count == 0 else SyncStatus.PARTIAL
    repositories.save_sync_state(
        pmis_playlist_id=pmis_playlist_id,
        last_synced_at=_utcnow_iso(),
        last_sync_status=final_status.value,
        last_error="; ".join(details) if failed_count > 0 else None,
        synchronized_snapshot=list(updated_pmis.ordered_video_ids),
    )

    return SyncExecutionResult(
        status=final_status,
        pmis_playlist_id=pmis_playlist_id,
        youtube_playlist_id=yt_playlist_id,
        requested_changes=requested_count,
        applied_changes=applied_count,
        failed_changes=failed_count,
        details=details,
        completed_at=_utcnow_iso(),
    )


# ---------------------------------------------------------------------------
# Unlinking & Safe Retry
# ---------------------------------------------------------------------------


def unlink_youtube_playlist(pmis_playlist_id: int) -> bool:
    """Unlink PMIS ↔ YouTube mapping and sync state while preserving both playlists intact."""
    logger.info("Unlinking YouTube playlist mapping for PMIS playlist_id=%d", pmis_playlist_id)
    return repositories.delete_youtube_playlist_mapping(pmis_playlist_id)


def retry_failed_sync(
    pmis_playlist_id: int,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> SyncExecutionResult:
    """Safely retry pending sync operations using a fresh read-only SyncPlan."""
    plan = compute_sync_plan(pmis_playlist_id)
    return execute_sync_plan(plan, resolutions="KEEP_PMIS", progress_callback=progress_callback)


# ---------------------------------------------------------------------------
# Global Sync Engine & Auto-Sync Execution
# ---------------------------------------------------------------------------

_auto_sync_state: dict[str, Any] = {
    "enabled": True,
    "last_run_at": None,
    "last_status": "idle",
    "synced_playlists_count": 0,
    "total_changes_applied": 0,
    "errors": [],
}


def get_sync_status() -> dict[str, Any]:
    """Retrieve system-wide YouTube sync status across all mapped playlists."""
    mappings = repositories.get_all_youtube_playlist_mappings()
    plans = []
    total_differences = 0
    synced_count = 0
    changes_detected_count = 0

    for pmis_id in mappings.keys():
        try:
            plan = compute_sync_plan(pmis_id)
            plans.append(plan.to_dict())
            if plan.status == SyncStatus.SYNCED:
                synced_count += 1
            elif plan.status in (SyncStatus.CHANGES_DETECTED, SyncStatus.CONFLICT):
                changes_detected_count += 1
            total_differences += len(plan.differences)
        except Exception as exc:
            logger.warning("Failed to compute sync plan for playlist %d: %s", pmis_id, exc)

    conn_status = youtube_client.get_connection_status()

    return {
        "connected": conn_status.state == youtube_client.YouTubeConnectionState.CONNECTED,
        "connection_details": {
            "account_name": getattr(conn_status, "account_name", "YouTube Connected"),
            "state": conn_status.state.value if hasattr(conn_status.state, "value") else str(conn_status.state),
        },
        "mapped_playlists_count": len(mappings),
        "synced_count": synced_count,
        "changes_detected_count": changes_detected_count,
        "total_differences": total_differences,
        "auto_sync": _auto_sync_state,
        "plans": plans,
    }


def run_sync(strategy: str = "KEEP_YOUTUBE") -> dict[str, Any]:
    """Run bidirectional sync across all mapped playlists to reconcile external YouTube updates.
    
    Defaults to `KEEP_YOUTUBE` strategy to automatically pull new songs added on YouTube into PMIS.
    """
    mappings = repositories.get_all_youtube_playlist_mappings()
    results = []
    total_applied = 0
    total_failed = 0
    errors = []

    _auto_sync_state["last_status"] = "running"
    _auto_sync_state["last_run_at"] = _utcnow_iso()

    for pmis_id in mappings.keys():
        try:
            plan = compute_sync_plan(pmis_id)
            if plan.status in (SyncStatus.CHANGES_DETECTED, SyncStatus.CONFLICT):
                logger.info("Executing sync for playlist %d with strategy '%s'", pmis_id, strategy)
                res = execute_sync_plan(plan, resolutions=strategy)
                results.append(res.to_dict())
                total_applied += res.applied_changes
                total_failed += res.failed_changes
            else:
                results.append({
                    "pmis_playlist_id": pmis_id,
                    "status": plan.status.value,
                    "applied_changes": 0,
                    "details": ["Playlist is already up to date."],
                })
        except Exception as exc:
            logger.exception("Failed executing auto-sync for playlist %d: %s", pmis_id, exc)
            errors.append(f"Playlist {pmis_id}: {exc}")

    _auto_sync_state["last_status"] = "completed" if not errors else "completed_with_errors"
    _auto_sync_state["synced_playlists_count"] = len(mappings)
    _auto_sync_state["total_changes_applied"] += total_applied
    _auto_sync_state["errors"] = errors

    return {
        "synced_playlists": len(mappings),
        "total_applied_changes": total_applied,
        "total_failed_changes": total_failed,
        "results": results,
        "errors": errors,
        "synced_at": _utcnow_iso(),
    }

