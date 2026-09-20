"""
integrations/lastfm_client.py

Last.fm API client for PMIS 2.0.

Harvests community listener tags and frequency weights for tracks and artists.
Uses free Last.fm AudioScrobbler REST API.
"""

from __future__ import annotations

import json
import urllib.request
import urllib.parse
from typing import Any

from logger import get_logger

logger = get_logger(__name__)

LASTFM_API_KEY = "b25b959554ed76058ac220b7b2e0a026"  # Public Last.fm API key for PMIS metadata enrichment
LASTFM_ENDPOINT = "https://ws.audioscrobbler.com/2.0/"


def fetch_track_tags(artist: str, track_title: str) -> dict[str, float]:
    """Fetch community listener tags and normalized weights [0.0, 1.0] for a track from Last.fm.

    Returns:
        Dict mapping tag name (lowercase) to normalized float weight [0.0, 1.0].
    """
    if not artist or not track_title:
        return {}

    params = {
        "method": "track.getTopTags",
        "artist": artist.strip(),
        "track": track_title.strip(),
        "api_key": LASTFM_API_KEY,
        "format": "json",
        "autocorrect": "1",
    }

    url = f"{LASTFM_ENDPOINT}?{urllib.parse.urlencode(params)}"
    tags_dict: dict[str, float] = {}

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PMIS-MusicIntelligence/2.0"})
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            tag_list = data.get("toptags", {}).get("tag", [])

            if isinstance(tag_list, list) and tag_list:
                max_count = 0.0
                raw_tags: list[tuple[str, float]] = []

                for item in tag_list[:15]:
                    name = str(item.get("name", "")).strip().lower()
                    count = float(item.get("count", 0))
                    if name and count > 0:
                        raw_tags.append((name, count))
                        if count > max_count:
                            max_count = count

                if max_count > 0:
                    for name, count in raw_tags:
                        norm_weight = round(count / max_count, 2)
                        if norm_weight >= 0.05:
                            tags_dict[name] = norm_weight

    except Exception as err:
        logger.warning("Last.fm tag lookup failed for %s - %s: %s", artist, track_title, err)

    return tags_dict


def fetch_artist_tags(artist: str) -> dict[str, float]:
    """Fetch top community listener tags for an artist from Last.fm as fallback."""
    if not artist:
        return {}

    params = {
        "method": "artist.getTopTags",
        "artist": artist.strip(),
        "api_key": LASTFM_API_KEY,
        "format": "json",
        "autocorrect": "1",
    }

    url = f"{LASTFM_ENDPOINT}?{urllib.parse.urlencode(params)}"
    tags_dict: dict[str, float] = {}

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PMIS-MusicIntelligence/2.0"})
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            tag_list = data.get("toptags", {}).get("tag", [])

            if isinstance(tag_list, list) and tag_list:
                max_count = 0.0
                raw_tags: list[tuple[str, float]] = []

                for item in tag_list[:10]:
                    name = str(item.get("name", "")).strip().lower()
                    count = float(item.get("count", 0))
                    if name and count > 0:
                        raw_tags.append((name, count))
                        if count > max_count:
                            max_count = count

                if max_count > 0:
                    for name, count in raw_tags:
                        norm_weight = round(count / max_count, 2)
                        if norm_weight >= 0.1:
                            tags_dict[name] = norm_weight

    except Exception as err:
        logger.warning("Last.fm artist tag lookup failed for %s: %s", artist, err)

    return tags_dict


def get_track_tags(track_title: str, artist: str) -> dict[str, Any] | None:
    """Fetch structured genre, sub_genres, and tags for a track from Last.fm."""
    tags_dict = fetch_track_tags(artist=artist, track_title=track_title)
    if not tags_dict and artist:
        tags_dict = fetch_artist_tags(artist=artist)

    if not tags_dict:
        return None

    all_tags = list(tags_dict.keys())
    top_tag = all_tags[0].title() if all_tags else None
    sub_genres = [t.title() for t in all_tags[1:5]] if len(all_tags) > 1 else []

    return {
        "genre": top_tag,
        "sub_genres": sub_genres,
        "moods": [],
        "tags": all_tags,
    }

