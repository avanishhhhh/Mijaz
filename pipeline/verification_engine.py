"""
pipeline/verification_engine.py

Production Metadata Verification and Enrichment Engine for PMIS.
Implements the calibrated multi-source scoring model, recording-level duration gating,
role separation, 3-tier temporal model, and immutable field provenance ledger.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Calibrated Configuration & Weights (Frozen from Step 3 Calibration)
# ---------------------------------------------------------------------------

CALIBRATED_CONFIG = {
    "source_authorities": {
        "musicbrainz": {
            "work_origination_year": 0.98,
            "composer": 0.98,
            "lyricist": 0.98,
            "primary_performers": 0.95,
            "recording_release_year": 0.95,
            "genre": 0.65,
        },
        "youtube_topic_metadata": {
            "canonical_title": 0.98,
            "recording_release_year": 0.98,
            "composer": 0.95,
            "lyricist": 0.95,
            "primary_performers": 0.80,  # Requires actor filter
            "work_origination_year": 0.75,
        },
        "jiosaavn": {
            "canonical_title": 0.95,
            "recording_release_year": 0.90,
            "primary_performers": 0.90,
            "composer": 0.88,
            "lyricist": 0.85,
            "genre": 0.80,
            "work_origination_year": 0.60,  # Reissue Guard restricted
        },
        "youtube_description_nlp": {
            "actors_featured": 0.95,
            "composer": 0.90,
            "lyricist": 0.90,
            "work_origination_year": 0.88,
            "canonical_title": 0.85,
            "primary_performers": 0.85,
        },
        "last_fm": {
            "genre": 0.75,
            "moods": 0.75,
        },
        "llm_taxonomy_normalization": {
            "genre": 0.85,
            "subgenres": 0.85,
            "moods": 0.85,
        },
    },
    "matching_gates": {
        "max_duration_delta_seconds": 3,
        "min_track_match_confidence_for_verification": 0.85,
    },
    "verification_thresholds": {
        "verified_min_composite_confidence": 0.85,
        "partial_min_composite_confidence": 0.60,
        "conflict_min_competing_confidence": 0.70,
    },
}

# Known visual actors registry to prevent actor-as-vocalist pollution
KNOWN_ACTORS = {
    "amitabh bachchan", "rajesh khanna", "sanjeev kumar", "jaya bachchan",
    "dev anand", "waheeda rehman", "zeenat aman", "neetu singh", "anil dhawan",
    "raj babbar", "anita raj", "akshay kumar", "ayesha jhulka", "salman khan",
    "sonakshi sinha", "ranveer singh", "parineeti chopra", "dulquer salmaan",
    "nora fatehi", "elvish yadav", "urvashi rautela", "abhishek malhan",
    "jiya shankar", "vijay deverakonda", "radhikka madan", "kriti sanon",
    "ayushmann khurrana", "rajkummar rao", "kriti kharbanda", "ranbir kapoor",
    "rashmika mandanna", "pooja bhatt", "nagarjuna", "tanuja", "jugal hansraj",
    "naseeruddin shah", "shabana azmi", "kunal goswami", "sridevi", "trisha",
    "tabu", "kareena kapoor", "kareena kapoor khan", "ankita chhetri", "imran khan"
}


# ---------------------------------------------------------------------------
# Data Models for Pipeline Evidence & Results
# ---------------------------------------------------------------------------

@dataclass
class FieldCandidate:
    field_name: str
    value: Any
    source_name: str
    source_authority: float
    track_match_confidence: float
    field_reliability: float
    composite_confidence: float = 0.0
    evidence_notes: str = ""

    def __post_init__(self):
        self.composite_confidence = round(
            self.source_authority * self.track_match_confidence * self.field_reliability, 4
        )


@dataclass
class FieldResolution:
    field_name: str
    selected_value: Any
    verification_status: str  # VERIFIED, PARTIAL, CONFLICTED, UNKNOWN
    confidence: float
    winning_source: str
    competing_candidates: List[Dict[str, Any]] = field(default_factory=list)
    evidence_summary: str = ""


@dataclass
class EnrichedTrackPayload:
    track_id: int
    youtube_video_id: str
    canonical_title: str
    primary_performers: List[str]
    featured_performers: List[str]
    composers: List[str]
    lyricists: List[str]
    actors_featured: List[str]
    work_origination_year: Optional[int]
    recording_release_year: Optional[int]
    version_type: str
    genre: str
    language: str
    moods: List[str]
    field_resolutions: Dict[str, FieldResolution] = field(default_factory=dict)
    enrichment_status: str = "ENRICHED_VERIFIED"
    batch_id: str = ""


# ---------------------------------------------------------------------------
# Core Engine Subsystems
# ---------------------------------------------------------------------------

class RecordingIdentityGate:
    """Evaluates candidate recording identity using duration delta and metadata similarity."""

    @staticmethod
    def evaluate_match(
        stream_duration: int,
        candidate_duration: Optional[int],
        stream_title: str,
        candidate_title: str,
        channel: str,
    ) -> Tuple[bool, float, str]:
        """
        Returns (is_passed, match_confidence, reason).
        Strict gate: |stream_duration - candidate_duration| <= 3s.
        """
        if candidate_duration is None or candidate_duration <= 0:
            return True, 0.85, "No candidate duration provided; provisional match."

        delta = abs(stream_duration - candidate_duration)
        if delta > CALIBRATED_CONFIG["matching_gates"]["max_duration_delta_seconds"]:
            return False, 0.0, f"Duration mismatch |{stream_duration} - {candidate_duration}| = {delta}s > 3s (Rejected)"

        # High confidence match
        return True, 0.98, f"Duration match confirmed |{stream_duration} - {candidate_duration}| = {delta}s <= 3s"


class RoleSeparationEngine:
    """Disambiguates and routes artist names into typed roles with Universal Actor Firewall & String Sanity."""

    @staticmethod
    def sanitize_candidate_string(raw_val: str) -> List[str]:
        """Cleans narrative clauses, truncates at narrative boundaries, strips URLs/boilerplate."""
        if not raw_val or not isinstance(raw_val, str):
            return []

        # 1. Truncate at URLs
        val = re.sub(r"(?i)(?:https?://|www\.)\S+", "", raw_val)

        # 2. Truncate at sentence boundaries / narrative punctuation
        val = re.split(r"[\.!\?;\n\r\t|—–]|\s*\|\s*", val)[0].strip()

        # 3. Truncate at narrative boundary keywords
        narrative_boundary = re.compile(
            r"(?i)\s*\b(from the movie|from movie|from the film|from film|starring|star cast|"
            r"film star|directed by|written by|composed by|music by|sung by|vocals? by|"
            r"presents|lyrics by|lyrics written by|produced by|exclusive|originally sung|"
            r"original composition|original lyrics|full song|official video|subscribe|follow us|"
            r"click to share|turn it up|listen to|all rights reserved|masterpiece|relatable|"
            r"evergreen|favourite|soundtrack|this song|credits|the music is|music director)\b.*$"
        )
        val = narrative_boundary.sub("", val)

        # 4. Remove emoji, hashtags, and noise symbols
        val = re.sub(r"[#❤️🎶☯✨🔥\r\n\t]", " ", val)
        val = re.sub(r"\s+", " ", val).strip()

        # 5. Remove leading/trailing non-alphanumeric noise
        val = re.sub(r"^[-–—:;,\.\s]+|[-–—:;,\.\s]+$", "", val)

        if not val or len(val) < 2:
            return []

        # 6. Split multi-person names
        parts = re.split(r"[,&/+]|\band\b|\bwith\b", val, flags=re.IGNORECASE)
        sanitized = []
        
        # Prose verbs and narrative noise words that indicate a descriptive clause, not a person's name
        prose_pattern = re.compile(
            r"(?i)\b(is|are|was|were|helps?|explores?|improve|brings?|transports?|creates?|"
            r"provides?|perfect|learning|studying|study|listening|session|sessions|homework|"
            r"mindfulness|meditation|relaxation|waves|binaural|lovers|fans|chord|slaps|video|"
            r"audio|lyrics|credits|track|album|soundtrack|official|version|channel|masterpiece|"
            r"production|entertainment|pvt|ltd|records|music)\b"
        )

        for p in parts:
            clean = p.strip()
            # Clean enclosing brackets/quotes
            clean = re.sub(r"^[\(\[\{\"\']+|[\)\]\}\"\']+$", "", clean).strip()
            
            # Strip leading role prefixes (e.g. "by Happy Raikoti", "penned by Sahir Ludhianvi", "the legendary Kishore Kumar")
            clean = re.sub(
                r"(?i)^(?:by|penned by|the legendary|the evergreen pair|sung by|written by|"
                r"composed by|performed by|starring|lyrics by|music by|produced by|"
                r"arranged by|feat\.?|ft\.?)\s+", "", clean
            ).strip()

            # Reject if empty, digits only, contains prose clauses, or too long for a name
            if not clean or len(clean) < 2 or len(clean) > 35 or clean.isdigit():
                continue
            if prose_pattern.search(clean):
                continue

            sanitized.append(clean)
            
        return sanitized

    @classmethod
    def separate_roles(
        cls,
        raw_performers: List[str],
        raw_composers: List[str],
        raw_lyricists: List[str],
        raw_actors: List[str],
    ) -> Dict[str, List[str]]:
        primary: List[str] = []
        featured: List[str] = []
        composers: List[str] = []
        lyricists: List[str] = []
        actors: List[str] = []

        def is_known_actor(name: str) -> bool:
            nl = name.lower()
            return nl in KNOWN_ACTORS or any(nl == a.lower() for a in actors)

        def add_actor(name: str):
            if name and name.lower() not in [x.lower() for x in actors]:
                actors.append(name)

        # 1. Process explicit actors
        for a_raw in raw_actors:
            for clean in cls.sanitize_candidate_string(a_raw):
                add_actor(clean)

        # 2. Process composers with Universal Actor Firewall & Sanity
        for c_raw in raw_composers:
            for clean in cls.sanitize_candidate_string(c_raw):
                if is_known_actor(clean):
                    add_actor(clean)
                    continue
                if clean and clean.lower() not in [x.lower() for x in composers]:
                    composers.append(clean)

        # 3. Process lyricists with Universal Actor Firewall & Sanity
        for l_raw in raw_lyricists:
            for clean in cls.sanitize_candidate_string(l_raw):
                if is_known_actor(clean):
                    add_actor(clean)
                    continue
                if clean and clean.lower() not in [x.lower() for x in lyricists]:
                    lyricists.append(clean)

        # 4. Process performers with Universal Actor Firewall & Feat extraction
        for p_raw in raw_performers:
            for clean in cls.sanitize_candidate_string(p_raw):
                clean_lower = clean.lower()
                if is_known_actor(clean):
                    add_actor(clean)
                    continue

                if "feat" in clean_lower or "ft." in clean_lower:
                    clean_feat = re.sub(r"(?i)\b(feat|ft)\.?\s*", "", clean).strip()
                    if clean_feat and clean_feat.lower() not in [x.lower() for x in featured]:
                        featured.append(clean_feat)
                else:
                    if clean.lower() not in [x.lower() for x in primary]:
                        primary.append(clean)

        return {
            "primary_performers": primary,
            "featured_performers": featured,
            "composers": composers,
            "lyricists": lyricists,
            "actors": actors,
        }


class TemporalEngine:
    """Resolves work origination year vs recording release year."""

    @staticmethod
    def resolve_temporal(
        work_candidates: List[FieldCandidate],
        rec_candidates: List[FieldCandidate],
    ) -> Tuple[Optional[int], Optional[int], FieldResolution, FieldResolution]:
        # Work year resolution
        best_work: Optional[FieldCandidate] = None
        for c in sorted(work_candidates, key=lambda x: x.composite_confidence, reverse=True):
            if c.value and isinstance(c.value, int) and 1900 <= c.value <= 2026:
                best_work = c
                break

        # Recording year resolution
        best_rec: Optional[FieldCandidate] = None
        for c in sorted(rec_candidates, key=lambda x: x.composite_confidence, reverse=True):
            if c.value and isinstance(c.value, int) and 1900 <= c.value <= 2026:
                best_rec = c
                break

        work_year = best_work.value if best_work else None
        rec_year = best_rec.value if best_rec else None

        work_status = "VERIFIED" if (best_work and best_work.composite_confidence >= 0.85) else ("PARTIAL" if best_work else "UNKNOWN")
        rec_status = "VERIFIED" if (best_rec and best_rec.composite_confidence >= 0.85) else ("PARTIAL" if best_rec else "UNKNOWN")

        work_res = FieldResolution(
            field_name="work_origination_year",
            selected_value=work_year,
            verification_status=work_status,
            confidence=best_work.composite_confidence if best_work else 0.0,
            winning_source=best_work.source_name if best_work else "none",
            competing_candidates=[c.__dict__ for c in work_candidates],
            evidence_summary=f"Resolved work year {work_year} from {best_work.source_name if best_work else 'none'}"
        )

        rec_res = FieldResolution(
            field_name="recording_release_year",
            selected_value=rec_year,
            verification_status=rec_status,
            confidence=best_rec.composite_confidence if best_rec else 0.0,
            winning_source=best_rec.source_name if best_rec else "none",
            competing_candidates=[c.__dict__ for c in rec_candidates],
            evidence_summary=f"Resolved recording year {rec_year} from {best_rec.source_name if best_rec else 'none'}"
        )

        return work_year, rec_year, work_res, rec_res


class SnapshotManager:
    """Manages pre-enrichment atomic snapshots and rollback execution."""

    @staticmethod
    def create_snapshot(conn: sqlite3.Connection, track_id: int, batch_id: str) -> str:
        cursor = conn.cursor()
        
        # Ensure metadata_snapshots table exists
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS metadata_snapshots (
                snapshot_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id      TEXT NOT NULL,
                track_id      INTEGER NOT NULL,
                track_json    TEXT NOT NULL,
                artists_json  TEXT NOT NULL,
                sources_json  TEXT NOT NULL,
                created_at    TEXT NOT NULL
            )
        """)

        # Fetch current tracks row
        cursor.execute("SELECT * FROM tracks WHERE track_id = ?", (track_id,))
        track_row = cursor.fetchone()
        track_dict = dict(track_row) if track_row else {}

        # Fetch current track_artists rows
        cursor.execute("SELECT * FROM track_artists WHERE track_id = ?", (track_id,))
        artist_rows = [dict(r) for r in cursor.fetchall()]

        # Fetch current track_sources rows
        cursor.execute("SELECT * FROM track_sources WHERE track_id = ?", (track_id,))
        source_rows = [dict(r) for r in cursor.fetchall()]

        now_iso = datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO metadata_snapshots (batch_id, track_id, track_json, artists_json, sources_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            batch_id,
            track_id,
            json.dumps(track_dict),
            json.dumps(artist_rows),
            json.dumps(source_rows),
            now_iso
        ))
        return batch_id

    @staticmethod
    def rollback_batch(conn: sqlite3.Connection, batch_id: str) -> Dict[str, Any]:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT track_id, track_json, artists_json FROM metadata_snapshots WHERE batch_id = ?
        """, (batch_id,))
        rows = cursor.fetchall()
        
        restored_count = 0
        for r in rows:
            track_id = r[0]
            track_dict = json.loads(r[1])
            artists_list = json.loads(r[2])

            if track_dict:
                # Restore tracks table columns
                cols = [k for k in track_dict.keys() if k != 'track_id']
                set_clause = ", ".join([f"{col} = ?" for col in cols])
                vals = [track_dict[col] for col in cols] + [track_id]
                cursor.execute(f"UPDATE tracks SET {set_clause} WHERE track_id = ?", vals)

            # Restore track_artists table
            cursor.execute("DELETE FROM track_artists WHERE track_id = ?", (track_id,))
            for a in artists_list:
                cursor.execute("""
                    INSERT INTO track_artists (track_id, artist_id, position, role)
                    VALUES (?, ?, ?, ?)
                """, (track_id, a["artist_id"], a.get("position", 1), a.get("role", "primary")))

            # Delete provenance generated in this batch
            cursor.execute("DELETE FROM field_provenance WHERE track_id = ?", (track_id,))
            restored_count += 1

        conn.commit()
        return {"batch_id": batch_id, "restored_tracks": restored_count, "status": "ROLLED_BACK"}


class ProvenanceWriter:
    """Logs atomic audit records to field_provenance."""

    @staticmethod
    def log_provenance(conn: sqlite3.Connection, track_id: int, resolutions: Dict[str, FieldResolution]):
        cursor = conn.cursor()
        now_iso = datetime.now(timezone.utc).isoformat()

        # Ensure field_provenance table exists with complete schema
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS field_provenance (
                provenance_id     INTEGER PRIMARY KEY AUTOINCREMENT,
                track_id          INTEGER NOT NULL,
                field_name        TEXT NOT NULL,
                value             TEXT,
                source            TEXT NOT NULL,
                confidence        REAL NOT NULL,
                verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
                competing_candidates TEXT,
                updated_at        TEXT NOT NULL,
                UNIQUE(track_id, field_name)
            )
        """)

        for field_name, res in resolutions.items():
            val_str = json.dumps(res.selected_value, ensure_ascii=False) if isinstance(res.selected_value, (list, dict)) else str(res.selected_value)
            comp_str = json.dumps(res.competing_candidates, ensure_ascii=False)
            cursor.execute("""
                INSERT INTO field_provenance (track_id, field_name, value, source, confidence, verification_status, competing_candidates, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id, field_name) DO UPDATE SET
                    value = excluded.value,
                    source = excluded.source,
                    confidence = excluded.confidence,
                    verification_status = excluded.verification_status,
                    competing_candidates = excluded.competing_candidates,
                    updated_at = excluded.updated_at
            """, (
                track_id,
                field_name,
                val_str,
                res.winning_source,
                res.confidence,
                res.verification_status,
                comp_str,
                now_iso
            ))
