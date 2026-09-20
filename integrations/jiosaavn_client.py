"""
integrations/jiosaavn_client.py

Dedicated client for querying JioSaavn's public music catalog endpoint.
Provides authoritative, studio-grade metadata for Indian (Hindi, Punjabi, Tamil, Telugu, etc.) music:
- Real playback vocalists (singers) cleanly separated from screen actors (starring)
- Music directors / composers
- Movie / album names
- Original release year
- Studio duration
- Official record label and copyright
- High-resolution album artwork URL (500x500)
"""

import json
import logging
import re
import urllib.parse
import urllib.request
import time
from typing import Any

from database.repositories import get_cached_api_response, set_cached_api_response
from logger import get_logger

logger = get_logger(__name__)

JIOSAAVN_SEARCH_URL = "https://www.jiosaavn.com/api.php"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def _clean_html_entities(text: str | None) -> str | None:
    """Unescape HTML entities and strip extra whitespace."""
    if not text:
        return None
    cleaned = (
        text.replace("&quot;", '"')
        .replace("&amp;", "&")
        .replace("&#039;", "'")
        .replace("&apos;", "'")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def _split_csv_names(text: str | None) -> list[str]:
    """Split comma-separated person names into clean list."""
    if not text:
        return []
    cleaned = _clean_html_entities(text)
    if not cleaned:
        return []
    names = []
    for part in cleaned.split(","):
        p = part.strip()
        # Strip common prefixes like 'Rap By '
        p = re.sub(r"^rap\s+by\s+", "", p, flags=re.IGNORECASE).strip()
        if p and p not in names:
            names.append(p)
    return names


def search_song(
    title: str,
    album: str | None = None,
    artist: str | None = None,
    preferred_language: str | None = "Hindi",
) -> dict[str, Any] | None:
    """Search JioSaavn for an exact or best-matching track with caching and language ranking.

    Args:
        title: Normalized song title.
        album: Optional movie/album name.
        artist: Optional artist/composer name.
        preferred_language: Target language (e.g. 'Hindi', 'Punjabi') to prioritize for bilingual films.

    Returns:
        Structured dictionary containing rich metadata, or None if not found.
    """
    if not title or not title.strip():
        return None

    cache_key = f"{title.strip().lower()}|{album.strip().lower() if album else ''}|{artist.strip().lower() if artist else ''}|{preferred_language or ''}"
    cached_result = get_cached_api_response("jiosaavn", cache_key)
    if cached_result is not None:
        logger.debug("JioSaavn cache HIT for key=%r", cache_key)
        return cached_result

    # Construct targeted search query: prioritize title + album
    query_parts = [title.strip()]
    if album and album.strip():
        query_parts.append(album.strip())
    elif artist and artist.strip():
        query_parts.append(artist.strip())

    query_str = " ".join(query_parts)

    params = {
        "__call": "search.getResults",
        "_format": "json",
        "n": "5",
        "p": "1",
        "q": query_str,
    }

    url = f"{JIOSAAVN_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    body = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                if response.status == 200:
                    body = response.read().decode("utf-8").strip()
                    break
                logger.warning("JioSaavn search returned HTTP %d on attempt %d", response.status, attempt + 1)
        except Exception as exc:
            logger.debug("JioSaavn search attempt %d failed: %s", attempt + 1, exc)
            time.sleep(0.3 * (2 ** attempt))

    if not body:
        return None

    try:
        data = json.loads(body)
        results = data.get("results", [])
        if not results:
            # If search with album failed, retry once with just song title
            if album:
                res = search_song(title=title, album=None, artist=artist, preferred_language=preferred_language)
                if res:
                    set_cached_api_response("jiosaavn", cache_key, res)
                return res
            return None

        clean_target = re.sub(r"[^\w\s]", "", title.lower()).strip()
        target_words = set(clean_target.split())
        matched_cands = []

        for cand in results:
            cand_title = _clean_html_entities(cand.get("song")) or ""
            cand_title_clean = re.sub(r"[^\w\s]", "", cand_title.lower()).strip()
            cand_words = set(cand_title_clean.split())

            # Verify title relevance
            if target_words and (
                clean_target in cand_title_clean
                or cand_title_clean in clean_target
                or len(target_words.intersection(cand_words)) >= max(1, len(target_words) // 2)
            ):
                cand_artist = (cand.get("singers") or cand.get("primary_artists") or "").lower()
                # Reject tribute, karaoke, or third-party re-recordings for original queries
                if any(w in cand_artist for w in ["tribute", "karaoke", "instrumental", "hello i'm", "originally performed"]):
                    continue
                matched_cands.append(cand)

        if not matched_cands:
            if album:
                res = search_song(title=title, album=None, artist=artist, preferred_language=preferred_language)
                if res:
                    set_cached_api_response("jiosaavn", cache_key, res)
                return res
            return None

        # Regional Language Disambiguation: prioritize candidate matching preferred language
        first = matched_cands[0]
        if preferred_language:
            pref_lower = preferred_language.strip().lower()
            for c in matched_cands:
                c_lang = (c.get("language") or "").strip().lower()
                if c_lang == pref_lower:
                    first = c
                    break

        # Extract and sanitize clean title
        song_title = _clean_html_entities(first.get("song")) or title.strip()

        # Extract album / movie name
        album_name = _clean_html_entities(first.get("album")) or album

        # Extract singers (playback vocalists)
        singers_raw = first.get("singers") or first.get("primary_artists")
        singers_list = _split_csv_names(singers_raw)
        primary_artist = ", ".join(singers_list) if singers_list else None

        # Extract music director / composer
        composer = _clean_html_entities(first.get("music"))

        # Extract starring cast / actors
        actors_featured = _split_csv_names(first.get("starring"))

        # Extract release year
        release_year: int | None = None
        raw_year = first.get("year")
        if raw_year:
            try:
                yr = int(str(raw_year).strip()[:4])
                if 1900 <= yr <= 2030:
                    release_year = yr
            except ValueError:
                pass

        # Extract language
        raw_lang = first.get("language")
        language = raw_lang.title() if raw_lang else None

        # Extract record label
        record_label = _clean_html_entities(first.get("label"))

        # Extract high-res image (replace 150x150 with 500x500)
        image_url = first.get("image")
        if image_url and isinstance(image_url, str):
            image_url = image_url.replace("150x150.jpg", "500x500.jpg")

        # Extract duration
        duration_seconds: int | None = None
        raw_dur = first.get("duration")
        if raw_dur:
            try:
                duration_seconds = int(raw_dur)
            except ValueError:
                pass

        out = {
            "clean_title": song_title,
            "album": album_name,
            "primary_artist": primary_artist,
            "composer": composer,
            "actors_featured": actors_featured,
            "release_year": release_year,
            "language": language,
            "record_label": record_label,
            "image_url": image_url,
            "duration_seconds": duration_seconds,
            "source": "jiosaavn",
            "confidence": 0.95,
        }
        set_cached_api_response("jiosaavn", cache_key, out)
        return out

    except Exception as exc:
        logger.debug("JioSaavn search failed for query=%r: %s", query_str, exc)
        return None
