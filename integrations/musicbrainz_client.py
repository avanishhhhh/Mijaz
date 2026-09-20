"""
integrations/musicbrainz_client.py

MusicBrainz API client for PMIS 2.0.

Queries the official MusicBrainz REST API for verified recording metadata,
MusicBrainz IDs (MBIDs), release dates, and official tags.
"""

from __future__ import annotations

import json
import urllib.request
import urllib.parse
from typing import Any

from logger import get_logger

logger = get_logger(__name__)

MUSICBRAINZ_ENDPOINT = "https://musicbrainz.org/ws/2/recording"


def search_recording(
    title: str,
    artist: str | None = None,
    release: str | None = None,
    isrc: str | None = None,
) -> dict[str, Any] | None:
    """Search MusicBrainz for a recording given title, artist, release, or ISRC."""
    if not title:
        return None

    query_parts = []
    if isrc:
        query_parts.append(f'isrc:"{isrc.strip()}"')
    if title:
        query_parts.append(f'recording:"{title.strip()}"')
    if artist:
        query_parts.append(f'artist:"{artist.strip()}"')
    if release:
        query_parts.append(f'release:"{release.strip()}"')

    query_str = " AND ".join(query_parts)
    params = {"query": query_str, "fmt": "json", "limit": "1"}
    url = f"{MUSICBRAINZ_ENDPOINT}?{urllib.parse.urlencode(params)}"

    try:
        headers = {"User-Agent": "PMIS-MusicIntelligence/2.0 (contact: admin@mizaaj.app)"}
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            recordings = data.get("recordings", [])
            if recordings:
                rec = recordings[0]
                mbid = rec.get("id")
                official_title = rec.get("title")
                artist_credit = rec.get("artist-credit", [])
                official_artist = artist_credit[0].get("name") if artist_credit else None
                releases = rec.get("releases", [])
                album_title = releases[0].get("title") if releases else None

                first_release_date = rec.get("first-release-date", "")
                release_year = None
                if first_release_date and len(first_release_date) >= 4:
                    try:
                        release_year = int(first_release_date[:4])
                    except ValueError:
                        pass

                tags = [t.get("name", "").strip().lower() for t in rec.get("tags", []) if t.get("name")]

                return {
                    "mbid": mbid,
                    "clean_title": official_title,
                    "official_title": official_title,
                    "primary_artist": official_artist,
                    "official_artist": official_artist,
                    "album": album_title,
                    "release_year": release_year,
                    "tags": tags,
                }
    except Exception as err:
        logger.warning("MusicBrainz search failed for title=%s, artist=%s: %s", title, artist, err)

    return None


def fetch_musicbrainz_metadata(artist: str, track_title: str) -> dict[str, Any]:
    """Query MusicBrainz for official recording metadata and tags.

    Returns:
        Dict with keys: 'mbid', 'official_title', 'official_artist', 'release_year', 'tags'
    """
    res = search_recording(title=track_title, artist=artist)
    return res or {}

