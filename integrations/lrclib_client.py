"""
integrations/lrclib_client.py

LRCLIB API integration for the Personal Music Intelligence System (PMIS).
Fetches plain and synced lyrics for a track using title, artist, and optional duration.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from logger import get_logger

logger = get_logger(__name__)

LRCLIB_BASE_URL = "https://lrclib.net/api/get"
USER_AGENT = "PMIS/2.0 ( https://github.com/pmis-music-intelligence )"


def fetch_lyrics(title: str, artist: str, duration_seconds: int | None = None) -> dict[str, Any]:
    """Fetch lyrics from LRCLIB.

    Returns dict with:
        plain_lyrics: str | None
        synced_lyrics: str | None
        source: 'lrclib'
        status: 'found' | 'checked_not_found' | 'instrumental'
    """
    params: dict[str, str] = {
        "track_name": title,
        "artist_name": artist,
    }
    if duration_seconds is not None and duration_seconds > 0:
        params["duration"] = str(duration_seconds)

    url = f"{LRCLIB_BASE_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                data = json.loads(response.read().decode("utf-8"))
                if data.get("instrumental", False):
                    return {
                        "plain_lyrics": None,
                        "synced_lyrics": None,
                        "source": "lrclib",
                        "status": "instrumental",
                    }

                plain = data.get("plainLyrics")
                synced = data.get("syncedLyrics")

                if plain or synced:
                    return {
                        "plain_lyrics": plain,
                        "synced_lyrics": synced,
                        "source": "lrclib",
                        "status": "found",
                    }
                else:
                    return {
                        "plain_lyrics": None,
                        "synced_lyrics": None,
                        "source": "lrclib",
                        "status": "checked_not_found",
                    }
    except urllib.error.HTTPError as http_err:
        if http_err.code == 404:
            logger.debug("Lyrics not found on LRCLIB (404) for title=%r artist=%r", title, artist)
            return {
                "plain_lyrics": None,
                "synced_lyrics": None,
                "source": "lrclib",
                "status": "checked_not_found",
            }
        logger.warning("LRCLIB HTTPError %d for title=%r artist=%r", http_err.code, title, artist)
    except Exception as exc:
        logger.debug("LRCLIB request failed for title=%r artist=%r: %s", title, artist, exc)

    return {
        "plain_lyrics": None,
        "synced_lyrics": None,
        "source": "lrclib",
        "status": "checked_not_found",
    }
