"""
integrations/web_fallback_client.py

Structured external web fallback integration for the Personal Music Intelligence System (PMIS).
Serves as a narrow, structured last-resort web fallback (confidence 0.40) using public structured APIs
(iTunes Search API) to avoid brittle search-engine HTML web scraping.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from logger import get_logger

logger = get_logger(__name__)

ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
USER_AGENT = "PMIS/2.0 (Structured Web Fallback)"


def search_web_fallback(title: str, artist: str | None = None, album: str | None = None) -> dict[str, Any] | None:
    """Perform a narrow, structured external API search for track metadata.

    Uses official structured search endpoint (iTunes Search API) to retrieve clean track title,
    artist name, release year, album, and genre without HTML web scraping.

    Args:
        title: Normalized track title string.
        artist: Optional artist name string.
        album: Optional album or movie name string.

    Returns:
        Structured metadata dictionary with fields:
            clean_title, primary_artist, release_year, album, genre, source ('web'), confidence (0.40)
        or None if no result is found or search fails.
    """
    if not title or not title.strip():
        return None

    query_parts = []
    if artist and artist.strip():
        query_parts.append(artist.strip())
    if album and album.strip():
        query_parts.append(album.strip())
    query_parts.append(title.strip())

    term = " ".join(query_parts)
    params = {
        "term": term,
        "entity": "song",
        "limit": 1,
    }

    url = f"{ITUNES_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status != 200:
                logger.warning("Web fallback search returned HTTP %d", response.status)
                return None
            data = json.loads(response.read().decode("utf-8"))

        results = data.get("results", [])
        if not results:
            # If search with album failed, retry with just artist and title
            if album:
                return search_web_fallback(title=title, artist=artist, album=None)
            logger.debug("Web fallback yielded no results for term=%r", term)
            return None

        first = results[0]
        track_name = first.get("trackName")
        artist_name = first.get("artistName")
        genre_name = first.get("primaryGenreName")
        album_name = first.get("collectionName")

        release_date = first.get("releaseDate")
        release_year: int | None = None
        if release_date and len(release_date) >= 4:
            try:
                release_year = int(release_date[:4])
            except ValueError:
                pass

        if not track_name:
            return None

        track_millis = first.get("trackTimeMillis")
        duration_sec = int(track_millis / 1000) if track_millis else None

        return {
            "clean_title": track_name.strip(),
            "primary_artist": artist_name.strip() if artist_name else None,
            "release_year": release_year,
            "album": album_name.strip() if album_name else album,
            "genre": genre_name.strip() if genre_name else None,
            "duration_seconds": duration_sec,
            "source": "web",
            "confidence": 0.40,
        }
    except Exception as exc:
        logger.debug("Web fallback search failed for title=%r artist=%r: %s", title, artist, exc)
        return None
