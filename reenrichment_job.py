"""
reenrichment_job.py

Workstream 3: Existing Library Re-enrichment Job for PMIS 2.0.

Provides:
- Dry-run capability (--dry-run) to inspect proposed changes, confidence, source, conflicts, and artist normalization without mutating database rows.
- Resumable full-library re-enrichment tracking last_enrichment_attempt_at and last_enrichment_status.
- Lyrics enrichment integration via LRCLIB client.
- ChromaDB vector store index rebuild after completion.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
import concurrent.futures
import threading
from typing import Any, Callable

import database.repositories as repositories
import integrations.lrclib_client as lrclib_client
from database.database import initialize_database
from database.models import Track
from logger import get_logger
from pipeline.enricher import cache_track_artwork, canonicalize_genre, enrich_track, split_artists
from pipeline.fetcher import RawTrack
from pipeline.indexer import rebuild_chroma_index

logger = get_logger(__name__)


def _enrich_single_track(track: Track, dry_run: bool = False) -> tuple[bool, int, bool]:
    """Enrich a single track. Returns (track_improved, track_conflicts, is_failure)."""
    try:
        raw_source = repositories.get_track_source(track.track_id)
        raw_title = raw_source.raw_title if raw_source else track.clean_title
        raw_channel = raw_source.raw_channel if raw_source else track.primary_artist

        raw = RawTrack(
            youtube_video_id=track.youtube_video_id,
            position=1,
            raw_title=raw_title,
            source_url=track.youtube_url,
            raw_description=raw_source.raw_description if raw_source else None,
            raw_channel=raw_channel,
            raw_duration=track.duration_seconds,
        )

        enriched = enrich_track(raw)

        updated_fields: dict[str, Any] = {}
        track_improved = False
        track_conflicts = 0

        for f_name, cand_data in enriched.field_provenance.items():
            cand_val = cand_data.get("value")
            cand_src = cand_data.get("source", "reenrichment")
            cand_conf = float(cand_data.get("confidence", 0.30))

            if cand_val is None or cand_val == "" or cand_val == []:
                continue

            prev_prov = repositories.get_field_provenance(track.track_id, f_name)
            if prev_prov:
                existing_val = prev_prov.value
                existing_src = prev_prov.source
                existing_conf = prev_prov.confidence

                if cand_conf > existing_conf:
                    updated_fields[f_name] = cand_val
                    if not dry_run:
                        repositories.upsert_field_provenance(
                            track.track_id, f_name, str(cand_val), cand_src, cand_conf
                        )
                    track_improved = True
                elif cand_conf < existing_conf:
                    if str(cand_val).strip().lower() != str(existing_val).strip().lower():
                        if not dry_run:
                            repositories.add_to_review_queue(
                                track.track_id,
                                f_name,
                                str(existing_val),
                                str(cand_val),
                                existing_src,
                                cand_src,
                                existing_conf,
                                cand_conf,
                            )
                        track_conflicts += 1
                else:
                    if str(cand_val).strip().lower() != str(existing_val).strip().lower():
                        if not dry_run:
                            repositories.add_to_review_queue(
                                track.track_id,
                                f_name,
                                str(existing_val),
                                str(cand_val),
                                existing_src,
                                cand_src,
                                existing_conf,
                                cand_conf,
                            )
                        track_conflicts += 1
            else:
                current_model_val = getattr(track, f_name, None)
                if current_model_val is not None and str(current_model_val).strip() != "":
                    if cand_conf > 0.60:
                        updated_fields[f_name] = cand_val
                        if not dry_run:
                            repositories.upsert_field_provenance(
                                track.track_id, f_name, str(cand_val), cand_src, cand_conf
                            )
                        track_improved = True
                    elif cand_conf < 0.60 and str(cand_val).strip().lower() != str(current_model_val).strip().lower():
                        if not dry_run:
                            repositories.add_to_review_queue(
                                track.track_id,
                                f_name,
                                str(current_model_val),
                                str(cand_val),
                                "youtube",
                                cand_src,
                                0.60,
                                cand_conf,
                            )
                        track_conflicts += 1
                else:
                    updated_fields[f_name] = cand_val
                    if not dry_run:
                        repositories.upsert_field_provenance(
                            track.track_id, f_name, str(cand_val), cand_src, cand_conf
                        )
                    track_improved = True

        if dry_run:
            return (track_improved, track_conflicts, False)

        # Artist normalization
        new_artist = updated_fields.get("primary_artist") or enriched.primary_artist or track.primary_artist
        if new_artist:
            normalized_artists = split_artists(new_artist)
            if normalized_artists:
                repositories.set_track_artists(track.track_id, normalized_artists)
                updated_fields["primary_artist"] = ", ".join(normalized_artists)

        def _safe_str(val: Any) -> str | None:
            return val if isinstance(val, str) else None

        def _safe_int(val: Any) -> int | None:
            return val if isinstance(val, int) and not isinstance(val, bool) else None

        def _safe_list(val: Any) -> list[str]:
            return [x for x in val if isinstance(x, str)] if isinstance(val, list) else []

        raw_track_type = getattr(enriched, "track_type", None)
        track_type = raw_track_type if isinstance(raw_track_type, str) else getattr(track, "track_type", "original")
        if not isinstance(track_type, str):
            track_type = "original"

        updated_track = Track(
            track_id=track.track_id,
            youtube_video_id=track.youtube_video_id,
            clean_title=_safe_str(updated_fields.get("clean_title", track.clean_title)),
            youtube_url=track.youtube_url,
            created_at=track.created_at,
            updated_at=datetime.now(timezone.utc),
            primary_artist=_safe_str(updated_fields.get("primary_artist", track.primary_artist)),
            composer=_safe_str(updated_fields.get("composer", track.composer)),
            release_year=_safe_int(updated_fields.get("release_year", track.release_year)),
            era_decade=_safe_str(updated_fields.get("era_decade", track.era_decade)),
            language=_safe_str(updated_fields.get("language", track.language)),
            genre=_safe_str(updated_fields.get("genre", track.genre)),
            sub_genres=_safe_list(updated_fields.get("sub_genres", track.sub_genres)),
            moods=_safe_list(updated_fields.get("moods", track.moods)),
            actors_featured=_safe_list(updated_fields.get("actors_featured", track.actors_featured)),
            album=_safe_str(updated_fields.get("album", track.album)),
            duration_seconds=(track.duration_seconds if (track.duration_seconds and track.duration_seconds > 0) else (_safe_int(getattr(enriched, "duration_seconds", None)) or 180)),
            track_type=track_type,
            last_enrichment_attempt_at=datetime.now(timezone.utc),
            last_enrichment_status="success",
        )
        repositories.update_track(updated_track)

        # Local Artwork Caching
        if getattr(enriched, "image_url", None):
            cache_track_artwork(track.track_id, enriched.image_url)

        # Lyrics Enrichment
        try:
            artist_for_lyrics = updated_track.primary_artist or raw_channel or ""
            lyrics_res = lrclib_client.fetch_lyrics(updated_track.clean_title, artist_for_lyrics, track.duration_seconds)
            repositories.upsert_track_lyrics(
                track.track_id,
                lyrics_res.get("plain_lyrics"),
                lyrics_res.get("synced_lyrics"),
                lyrics_res.get("source", "lrclib"),
                lyrics_res.get("status", "checked_not_found"),
            )
        except Exception as lyr_err:
            logger.warning("Lyrics fetch failed for track_id=%d: %s", track.track_id, lyr_err)

        repositories.update_track_enrichment_status(track.track_id, "success")
        return (track_improved, track_conflicts, False)

    except Exception as exc:
        logger.error("Failed to re-enrich track_id=%d: %s", track.track_id, exc)
        try:
            repositories.update_track_enrichment_status(track.track_id, "failed")
        except Exception:
            pass
        return (False, 0, True)


def run_dry_run(
    sample_limit: int | None = None,
    force: bool = False,
    incomplete_only: bool = False,
    progress_callback: Callable[[int, int, str, dict[str, int]], None] | None = None,
    max_workers: int = 6,
) -> dict[str, int]:
    """Execute dry-run library re-enrichment without mutating database rows."""
    return run_full_reenrichment(
        dry_run=True,
        sample_limit=sample_limit,
        force=force,
        incomplete_only=incomplete_only,
        progress_callback=progress_callback,
        max_workers=max_workers,
    )


def run_full_reenrichment(
    dry_run: bool = False,
    sample_limit: int | None = None,
    force: bool = False,
    incomplete_only: bool = False,
    progress_callback: Callable[[int, int, str, dict[str, int]], None] | None = None,
    max_workers: int = 6,
) -> dict[str, int]:
    """Execute high-throughput parallel library re-enrichment across all tracks."""
    initialize_database()
    tracks = repositories.list_tracks(limit=sample_limit)
    if not tracks:
        logger.info("No matching tracks found for re-enrichment (incomplete_only=%s).", incomplete_only)
        return {
            "songs_checked": 0,
            "metadata_improved": 0,
            "already_correct": 0,
            "conflicts_found": 0,
            "failed_lookups": 0,
            "chroma_indexed": 0,
        }

    # Filter candidate tracks
    active_tracks = []
    for track in tracks:
        if incomplete_only:
            is_incomplete = (
                not track.primary_artist
                or not track.genre
                or track.release_year is None
                or not track.composer
                or not track.language
                or track.last_enrichment_status != "success"
            )
            if not is_incomplete:
                continue
        elif not force and track.last_enrichment_status == "success":
            continue
        active_tracks.append(track)

    total_active = len(active_tracks)
    if total_active == 0:
        logger.info("All %d tracks already re-enriched.", len(tracks))
        return {
            "songs_checked": len(tracks),
            "metadata_improved": 0,
            "already_correct": len(tracks),
            "conflicts_found": 0,
            "failed_lookups": 0,
            "chroma_indexed": 0,
        }

    songs_checked = 0
    metadata_improved = 0
    already_correct = 0
    conflicts_found = 0
    failed_lookups = 0
    processed_count = 0
    stats_lock = threading.Lock()

    def _worker(t: Track):
        nonlocal processed_count, songs_checked, metadata_improved, already_correct, conflicts_found, failed_lookups
        imp, conf, fail = _enrich_single_track(t, dry_run=dry_run)
        with stats_lock:
            processed_count += 1
            songs_checked += 1
            if fail:
                failed_lookups += 1
            elif imp:
                metadata_improved += 1
            elif conf == 0:
                already_correct += 1
            conflicts_found += conf

            current_stats = {
                "songs_checked": songs_checked,
                "metadata_improved": metadata_improved,
                "already_correct": already_correct,
                "conflicts_found": conflicts_found,
                "failed_lookups": failed_lookups,
            }
            if progress_callback:
                try:
                    progress_callback(processed_count, total_active, t.clean_title, current_stats)
                except Exception:
                    pass

    # Execute concurrent enrichment pool
    logger.info("Starting concurrent re-enrichment for %d tracks with %d workers...", total_active, max_workers)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_worker, t) for t in active_tracks]
        concurrent.futures.wait(futures)

    # Final Progress callback invocation with 100% complete
    final_stats = {
        "songs_checked": songs_checked,
        "metadata_improved": metadata_improved,
        "already_correct": already_correct,
        "conflicts_found": conflicts_found,
        "failed_lookups": failed_lookups,
    }
    if progress_callback and total_active > 0:
        try:
            progress_callback(total_active, total_active, "Complete", final_stats)
        except Exception:
            pass


    # Rebuild ChromaDB derived index post re-enrichment
    logger.info("Rebuilding ChromaDB vector index post re-enrichment...")
    indexed_count = 0
    try:
        indexed_count = rebuild_chroma_index()
        logger.info("ChromaDB index rebuilt with %d tracks.", indexed_count)
    except Exception as c_err:
        logger.warning("ChromaDB index rebuild failed post re-enrichment: %s", c_err)

    return {
        "songs_checked": songs_checked,
        "metadata_improved": metadata_improved,
        "already_correct": already_correct,
        "conflicts_found": conflicts_found,
        "failed_lookups": failed_lookups,
        "chroma_indexed": indexed_count,
    }


def main():
    parser = argparse.ArgumentParser(description="PMIS 2.0 Existing Library Re-enrichment Job")
    parser.add_argument("--dry-run", action="store_true", help="Run in dry-run mode without modifying DB rows")
    parser.add_argument("--sample", type=int, default=None, help="Sample size limit")
    parser.add_argument("--force", action="store_true", help="Force re-enrichment of already processed tracks")
    parser.add_argument("--incomplete-only", action="store_true", help="Only re-enrich tracks with missing key metadata")
    args = parser.parse_args()

    if args.dry_run:
        print("=== RUNNING DRY RUN ===")
        res = run_dry_run(sample_limit=args.sample or 5)
        print(f"Total Tracks in DB: {res['total_tracks']}")
        print(f"Sample Processed: {res['sample_size']}")
        for item in res["changes"]:
            print(f"\nTrack ID: {item['track_id']} | {item['title']}")
            print(f" Current Artist:  {item['current_metadata']['primary_artist']}")
            print(f" Proposed Artist: {item['proposed_metadata']['primary_artist']}")
            print(f" Normalized:      {item['proposed_metadata']['normalized_artists']}")
            print(f" Current Genre:   {item['current_metadata']['genre']}")
            print(f" Proposed Genre:  {item['proposed_metadata']['genre']}")
            if item["conflicts"]:
                print(f" Conflicts:       {item['conflicts']}")
    else:
        print("=== RUNNING FULL LIBRARY RE-ENRICHMENT ===")
        res = run_full_reenrichment(dry_run=False, sample_limit=args.sample, force=args.force, incomplete_only=args.incomplete_only)
        print(f"Songs checked:     {res['songs_checked']}")
        print(f"Metadata improved: {res['metadata_improved']}")
        print(f"Already correct:   {res['already_correct']}")
        print(f"Conflicts found:   {res['conflicts_found']}")
        print(f"Failed lookups:    {res['failed_lookups']}")
        print(f"ChromaDB:          {res['chroma_indexed']} tracks indexed")


if __name__ == "__main__":
    main()

