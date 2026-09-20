"""
intelligence/playlist_creator.py

Backend draft representation and orchestration logic for Personal Music Intelligence System (PMIS 2.0).

This module manages in-memory `PlaylistDraft` instances for Playlist Studio.
All operations in this module (draft creation, track removal, track addition,
reordering, metadata updating) operate strictly in-memory and MUST NOT mutate
the authoritative SQLite database or ChromaDB vector indices.

Architectural boundary:
- Operates on in-memory PlaylistDraft and Track models.
- Reuses existing repository getters (get_playlist_by_id, get_playlist_tracks, list_tracks).
- Reuses existing Phase 3 playlist analytics for draft health metrics.
- Enforces strict canonical identity (youtube_video_id) deduplication.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import database.repositories as repositories
from database.models import Playlist, Track
from logger import get_logger

logger = get_logger(__name__)


def _utcnow() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


@dataclass
class PlaylistDraft:
    """Mutable working draft state for Playlist Studio.

    Attributes:
        draft_id: Unique in-memory draft identifier (UUID string).
        original_playlist_id: SQLite playlist_id if editing an existing playlist, or None if new.
        name: User-editable draft playlist name.
        description: User-editable draft playlist description.
        tracks: Ordered list of canonical Track objects in the draft.
        target_count: Target track count preference, if specified.
        target_duration_minutes: Target total duration preference in minutes, if specified.
        generation_request: Original natural language prompt used to create draft, if any.
        version: Monotonically increasing version counter incremented on every draft modification.
        created_at: UTC timestamp when draft was initialized.
        updated_at: UTC timestamp when draft was last modified.
    """

    draft_id: str
    original_playlist_id: int | None
    name: str
    description: str
    tracks: list[Track]
    target_count: int | None = None
    target_duration_minutes: int | None = None
    generation_request: str | None = None
    version: int = 1
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)

    def total_duration_seconds(self) -> int:
        """Return total duration in seconds of all tracks in the draft."""
        return sum(t.duration_seconds for t in self.tracks if t.duration_seconds is not None)

    def get_track_by_video_id(self, youtube_video_id: str) -> Track | None:
        """Find a track in the draft by canonical youtube_video_id."""
        clean_vid = youtube_video_id.strip()
        for track in self.tracks:
            if track.youtube_video_id.strip() == clean_vid:
                return track
        return None

    def video_ids(self) -> list[str]:
        """Return ordered list of youtube_video_ids for all tracks in draft."""
        return [t.youtube_video_id.strip() for t in self.tracks]

    def to_dict(self) -> dict[str, Any]:
        """Return plain dictionary representation of this draft."""
        return {
            "draft_id": self.draft_id,
            "original_playlist_id": self.original_playlist_id,
            "name": self.name,
            "description": self.description,
            "tracks_count": len(self.tracks),
            "total_duration_seconds": self.total_duration_seconds(),
            "target_count": self.target_count,
            "target_duration_minutes": self.target_duration_minutes,
            "generation_request": self.generation_request,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


def create_empty_draft(
    name: str = "New Playlist",
    description: str = "",
) -> PlaylistDraft:
    """Create a new empty in-memory playlist draft.

    Does NOT create any rows in the database.
    """
    draft = PlaylistDraft(
        draft_id=str(uuid.uuid4()),
        original_playlist_id=None,
        name=name.strip() if name else "New Playlist",
        description=description.strip() if description else "",
        tracks=[],
        version=1,
    )
    logger.info("Created new empty playlist draft id=%s", draft.draft_id)
    return draft


def create_draft_from_playlist_id(playlist_id: int) -> PlaylistDraft | None:
    """Initialize a draft from an existing database playlist.

    Fetches the playlist and its ordered tracks from SQLite database without modifying them.

    Args:
        playlist_id: Positive integer playlist ID.

    Returns:
        PlaylistDraft populated with existing playlist metadata and tracks, or None if playlist not found.
    """
    if not isinstance(playlist_id, int) or playlist_id <= 0:
        logger.warning("Invalid playlist_id=%r provided to create_draft_from_playlist_id", playlist_id)
        return None

    playlist: Playlist | None = repositories.get_playlist_by_id(playlist_id)
    if playlist is None:
        logger.warning("Playlist playlist_id=%d not found in database.", playlist_id)
        return None

    tracks: list[Track] = repositories.get_playlist_tracks(playlist_id)

    draft = PlaylistDraft(
        draft_id=str(uuid.uuid4()),
        original_playlist_id=playlist.playlist_id,
        name=playlist.playlist_name,
        description=playlist.description or "",
        tracks=list(tracks),
        version=1,
    )
    logger.info(
        "Initialized playlist draft id=%s from existing playlist_id=%d (%s, %d tracks)",
        draft.draft_id,
        playlist_id,
        playlist.playlist_name,
        len(tracks),
    )
    return draft


def remove_tracks_from_draft(
    draft: PlaylistDraft,
    video_ids_to_remove: set[str] | list[str],
) -> PlaylistDraft:
    """Remove tracks from the draft specified by canonical youtube_video_id.

    Returns a mutated draft with updated version counter and timestamp.
    Does NOT affect database.
    """
    remove_set = {vid.strip() for vid in video_ids_to_remove if vid and vid.strip()}
    if not remove_set:
        return draft

    filtered_tracks = [
        track for track in draft.tracks if track.youtube_video_id.strip() not in remove_set
    ]

    removed_count = len(draft.tracks) - len(filtered_tracks)
    if removed_count > 0:
        draft.tracks = filtered_tracks
        draft.version += 1
        draft.updated_at = _utcnow()
        logger.info(
            "Removed %d track(s) from draft id=%s (new count: %d, version: %d)",
            removed_count,
            draft.draft_id,
            len(draft.tracks),
            draft.version,
        )
    return draft


def add_tracks_to_draft(
    draft: PlaylistDraft,
    tracks_to_add: list[Track],
) -> tuple[PlaylistDraft, int]:
    """Add new canonical tracks to the end of the draft.

    Strictly enforces canonical identity (youtube_video_id) deduplication so tracks
    already present in the draft are ignored.

    Args:
        draft: PlaylistDraft instance.
        tracks_to_add: List of Track objects to append.

    Returns:
        Tuple of (updated_draft, count_of_newly_added_tracks).
    """
    if not tracks_to_add:
        return draft, 0

    existing_video_ids = set(draft.video_ids())
    new_unique_tracks: list[Track] = []

    for track in tracks_to_add:
        if not isinstance(track, Track):
            continue
        vid = track.youtube_video_id.strip()
        if vid not in existing_video_ids:
            existing_video_ids.add(vid)
            new_unique_tracks.append(track)

    if new_unique_tracks:
        draft.tracks.extend(new_unique_tracks)
        draft.version += 1
        draft.updated_at = _utcnow()
        logger.info(
            "Added %d new unique track(s) to draft id=%s (total tracks: %d, version: %d)",
            len(new_unique_tracks),
            draft.draft_id,
            len(draft.tracks),
            draft.version,
        )

    return draft, len(new_unique_tracks)


def reorder_draft_tracks(
    draft: PlaylistDraft,
    new_video_ids_order: list[str],
) -> PlaylistDraft:
    """Reorder draft tracks according to a specified list of youtube_video_ids.

    Any tracks in draft not present in new_video_ids_order are appended at the end
    in their original relative order.
    """
    if not new_video_ids_order:
        return draft

    track_map: dict[str, Track] = {t.youtube_video_id.strip(): t for t in draft.tracks}
    reordered_tracks: list[Track] = []
    seen: set[str] = set()

    for vid in new_video_ids_order:
        clean_vid = vid.strip()
        if clean_vid in track_map and clean_vid not in seen:
            seen.add(clean_vid)
            reordered_tracks.append(track_map[clean_vid])

    # Append any remaining unlisted tracks
    for t in draft.tracks:
        vid = t.youtube_video_id.strip()
        if vid not in seen:
            seen.add(vid)
            reordered_tracks.append(t)

    if reordered_tracks != draft.tracks:
        draft.tracks = reordered_tracks
        draft.version += 1
        draft.updated_at = _utcnow()
        logger.info("Reordered tracks for draft id=%s (version: %d)", draft.draft_id, draft.version)

    return draft


def move_track_in_draft(
    draft: PlaylistDraft,
    youtube_video_id: str,
    direction: str,
) -> PlaylistDraft:
    """Move a single track up or down by 1 position in the draft order.

    Args:
        draft: PlaylistDraft instance.
        youtube_video_id: Canonical ID of track to move.
        direction: 'up' or 'down'.
    """
    clean_vid = youtube_video_id.strip()
    idx = -1
    for i, t in enumerate(draft.tracks):
        if t.youtube_video_id.strip() == clean_vid:
            idx = i
            break

    if idx == -1:
        return draft

    target_idx = idx - 1 if direction == "up" else idx + 1

    if 0 <= target_idx < len(draft.tracks):
        draft.tracks[idx], draft.tracks[target_idx] = draft.tracks[target_idx], draft.tracks[idx]
        draft.version += 1
        draft.updated_at = _utcnow()
        logger.info(
            "Moved track %s %s in draft id=%s (from pos %d to %d)",
            clean_vid,
            direction,
            draft.draft_id,
            idx + 1,
            target_idx + 1,
        )

    return draft


def update_draft_metadata(
    draft: PlaylistDraft,
    name: str | None = None,
    description: str | None = None,
) -> PlaylistDraft:
    """Update draft title and/or description."""
    changed = False
    if name is not None:
        clean_name = name.strip()
        if clean_name and clean_name != draft.name:
            draft.name = clean_name
            changed = True

    if description is not None:
        clean_desc = description.strip()
        if clean_desc != draft.description:
            draft.description = clean_desc
            changed = True

    if changed:
        draft.version += 1
        draft.updated_at = _utcnow()
        logger.info("Updated metadata for draft id=%s (version: %d)", draft.draft_id, draft.version)

    return draft


def draft_has_unsaved_changes(
    draft: PlaylistDraft,
    original_snapshot: dict[str, Any] | None = None,
) -> bool:
    """Determine whether a draft contains unsaved changes relative to an original snapshot.

    Args:
        draft: Active PlaylistDraft.
        original_snapshot: Dictionary snapshot taken when draft was created/loaded.
            Keys: 'name', 'description', 'video_ids'.

    Returns:
        True if draft has unsaved changes, False otherwise.
    """
    if original_snapshot is None:
        # If new draft with tracks or modified title/description, it has unsaved changes
        return len(draft.tracks) > 0 or draft.name != "New Playlist" or bool(draft.description)

    orig_name = original_snapshot.get("name", "")
    orig_desc = original_snapshot.get("description", "")
    orig_vids = original_snapshot.get("video_ids", [])

    if draft.name != orig_name or draft.description != orig_desc:
        return True

    return draft.video_ids() != orig_vids


def create_draft_snapshot(draft: PlaylistDraft) -> dict[str, Any]:
    """Capture a lightweight snapshot of draft state for unsaved-change tracking."""
    return {
        "name": draft.name,
        "description": draft.description,
        "video_ids": draft.video_ids(),
    }
