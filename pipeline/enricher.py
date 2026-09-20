"""
pipeline/enricher.py

Metadata enrichment pipeline stage for the Personal Music Intelligence System (PMIS).

This module is responsible ONLY for converting raw YouTube ingestion objects
(`RawTrack`) into enriched PMIS track metadata (`EnrichedTrack`) using the
centralized OpenAI integration layer (`integrations.openai_client`).

Flow:
    YouTube
        ↓
    pipeline/fetcher.py
        ↓
    RawPlaylist / RawTrack
        ↓
    pipeline/enricher.py
        ↓
    EnrichedTrack (metadata)
        ↓
    later pipeline stage persists it

This module does NOT:
    - Access SQLite directly
    - Import database.database or database.repositories
    - Execute SQL
    - Call the OpenAI SDK directly or instantiate OpenAI client
    - Call YouTube APIs
    - Use ChromaDB or generate vector embeddings
    - Perform search, recommendations, or analytics
    - Contain Streamlit/UI code
    - Contain playlist orchestration logic
"""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Final

from openai import OpenAIError

import config
import integrations.openai_client as openai_client
from logger import get_logger
from pipeline.fetcher import RawTrack

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Structured Anchor Data & Enriched Track Data Structure
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExtractedTrackAnchors:
    """Dynamic multi-anchor extraction from raw YouTube title."""

    title: str
    album_or_film: str | None = None
    artists: list[str] = field(default_factory=list)
    composer: str | None = None
    actors: list[str] = field(default_factory=list)
    track_type: str = "original"


ANCHOR_EXTRACTION_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "title": {
            "type": "string",
            "description": "Clean, core song/track title without movie, album, or video clutter.",
        },
        "album_or_film": {
            "type": ["string", "null"],
            "description": "Name of the movie or album if discernible from title. Null if none.",
        },
        "artists": {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of performing artists / singers mentioned. Exclude record labels.",
        },
        "composer": {
            "type": ["string", "null"],
            "description": "Music director / composer if mentioned. Null if none.",
        },
        "actors": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Actors / stars featured in video or film if mentioned.",
        },
        "track_type": {
            "type": "string",
            "enum": ["original", "remix", "lofi", "cover", "live", "mashup"],
            "description": "Recording type.",
        },
    },
    "required": [
        "title",
        "album_or_film",
        "artists",
        "composer",
        "actors",
        "track_type",
    ],
    "additionalProperties": False,
}

ANCHOR_EXTRACTION_SYSTEM_PROMPT: Final[str] = """\
You are an expert music metadata analyst. Extract structured search anchors from messy YouTube video titles.

CRITICAL RULE: ACTORS ARE NOT SINGERS!
- Indian YouTube titles frequently mention famous film actors/stars (e.g. 'Shah Rukh Khan', 'Abhishek Bachchan', 'Rani Mukherjee', 'Madhuri Dixit', 'Anil Kapoor', 'Prabhu Deva', 'Akshay Kumar', 'Salman Khan', 'Aamir Khan', 'Hrithik Roshan').
- Place all actors/stars STRICTLY in the 'actors' array.
- DO NOT put actors/stars into 'artists'!
- 'artists' must contain ONLY real vocalists/playback singers (e.g. 'Sukhwinder Singh', 'Sonu Nigam', 'Alka Yagnik', 'Kavita Krishnamurthy', 'Lata Mangeshkar', 'Blaaze', 'Shaheen Badar', 'Arijit Singh').
- If the title lists actors and composers but NO singers, leave 'artists' as an empty array [].
- Never confuse music directors/composers (e.g. 'A. R. Rahman', 'Pritam', 'Mithoon') with singers or actors. Put them in 'composer'.

Extract:
1. title: Core song title (e.g. 'Chaiyya Chaiyya', 'Zinda', 'Dol Dol', 'Hello').
2. album_or_film: Movie or album name (e.g. 'Dil Se', 'Yuva', 'Pukar', 'Bhaag Milkha Bhaag'). Null if non-film single.
3. artists: List of genuine singers/vocalists mentioned in title. Empty array [] if no singers are listed.
4. composer: Music director/composer if mentioned (e.g. 'A. R. Rahman', 'Shankar Ehsaan Loy').
5. actors: Screen actors/stars mentioned (e.g. 'Abhishek Bachchan', 'Rani Mukherjee', 'Madhuri Dixit').
6. track_type: 'original', 'remix', 'lofi', 'cover', 'live', or 'mashup'.
Never invent fake facts. If not in the title, return null or empty array.
"""


@dataclass(frozen=True)
class EnrichedTrack:
    """Canonical track metadata after multi-source enrichment and prior to persistence.

    Represents the metadata produced after multi-source enrichment and before
    database persistence. Contains normalized music metadata alongside
    authoritative properties (video ID, duration, URL) preserved directly
    from YouTube ingestion.
    """

    youtube_video_id: str
    clean_title: str
    youtube_url: str
    primary_artist: str | None = None
    composer: str | None = None
    release_year: int | None = None
    era_decade: str | None = None
    language: str | None = None
    genre: str | None = None
    sub_genres: list[str] = field(default_factory=list)
    moods: list[str] = field(default_factory=list)
    actors_featured: list[str] = field(default_factory=list)
    album: str | None = None
    lyricist: str | None = None
    duration_seconds: int | None = None
    track_type: str = "original"
    tag_weights: dict[str, float] = field(default_factory=dict)
    catalog_type: str | None = None
    image_url: str | None = None
    field_provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    review_queue_items: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.youtube_video_id or not self.youtube_video_id.strip():
            raise ValueError("'youtube_video_id' cannot be empty.")
        if not self.clean_title or not self.clean_title.strip():
            raise ValueError("'clean_title' cannot be empty.")
        if not self.youtube_url or not self.youtube_url.strip():
            raise ValueError("'youtube_url' cannot be empty.")
        if self.duration_seconds is not None and self.duration_seconds < 0:
            raise ValueError("'duration_seconds' cannot be negative.")
        if self.release_year is not None and self.release_year < 0:
            raise ValueError("'release_year' cannot be negative.")

    @property
    def album_movie(self) -> str | None:
        """Property alias for album."""
        return self.album

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation of this enriched track."""
        return {
            "youtube_video_id": self.youtube_video_id,
            "clean_title": self.clean_title,
            "youtube_url": self.youtube_url,
            "primary_artist": self.primary_artist,
            "composer": self.composer,
            "release_year": self.release_year,
            "era_decade": self.era_decade,
            "language": self.language,
            "genre": self.genre,
            "sub_genres": list(self.sub_genres),
            "moods": list(self.moods),
            "actors_featured": list(self.actors_featured),
            "album": self.album,
            "lyricist": self.lyricist,
            "duration_seconds": self.duration_seconds,
            "track_type": self.track_type,
            "tag_weights": dict(self.tag_weights),
            "catalog_type": self.catalog_type,
            "image_url": self.image_url,
            "field_provenance": dict(self.field_provenance),
            "review_queue_items": list(self.review_queue_items),
        }



# ---------------------------------------------------------------------------
# Structured JSON schema for OpenAI metadata enrichment
# ---------------------------------------------------------------------------

ENRICHMENT_RESPONSE_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "properties": {
        "clean_title": {
            "type": "string",
            "description": "Normalized, clean track title with video/quality clutter removed.",
        },
        "primary_artist": {
            "type": ["string", "null"],
            "description": "Primary performing artist or group. Null if unknown.",
        },
        "composer": {
            "type": ["string", "null"],
            "description": "Music composer or music director if explicitly supported. Null if unknown.",
        },
        "release_year": {
            "type": ["integer", "null"],
            "description": "4-digit release year as an integer if supported. Null if unknown.",
        },
        "era_decade": {
            "type": ["string", "null"],
            "description": "Musical decade (e.g. '1980s', '1990s', '2000s') derived from release year. Null if unknown.",
        },
        "language": {
            "type": ["string", "null"],
            "description": "Primary song language (e.g. 'English', 'Hindi', 'Spanish', 'Instrumental'). Null if unknown.",
        },
        "genre": {
            "type": ["string", "null"],
            "description": "Primary musical genre (e.g. 'Folk-Fusion', 'Soundtrack', 'Pop', 'Rock', 'Classical', 'Hip-Hop', 'Electronic', 'Devotional'). Do NOT use 'Bollywood' if a specific genre applies. Null if unknown.",
        },
        "sub_genres": {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of specific musical styles/sub-genres (e.g. ['Sufi', 'Qawwali'], ['Lofi', 'Chillhop'], ['Party', 'Dance'], ['Acoustic'], ['Ghazal'], ['Bhangra']). Empty array if none.",
        },
        "moods": {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of 2 to 4 evocative mood keywords describing the track (e.g. ['Energetic', 'Ecstatic', 'Celebratory'], ['Romantic', 'Soothing'], ['Melancholic', 'Nostalgic']). Empty array if none.",
        },
        "actors_featured": {
            "type": "array",
            "items": {"type": "string"},
            "description": "List of actors featured in music video or soundtrack if supported by context. Empty array if none.",
        },
        "album_or_film": {
            "type": ["string", "null"],
            "description": "Name of the movie or album if applicable. Null if unknown.",
        },
        "lyricist": {
            "type": ["string", "null"],
            "description": "Lyricist / songwriter if known. Null if unknown.",
        },
        "catalog_type": {
            "type": ["string", "null"],
            "description": "Catalog origin category: 'bollywood', 'indie_pop', 'reality_show_hustle', 'live_studio', or 'international'.",
        },
    },
    "required": [
        "clean_title",
        "primary_artist",
        "composer",
        "release_year",
        "era_decade",
        "language",
        "genre",
        "sub_genres",
        "moods",
        "actors_featured",
        "album_or_film",
        "lyricist",
        "catalog_type",
    ],
    "additionalProperties": False,
}



# ---------------------------------------------------------------------------
# System prompt for metadata enrichment
# ---------------------------------------------------------------------------

ENRICHMENT_SYSTEM_PROMPT: Final[str] = """\
You are an expert musicologist and metadata curator for the Personal Music Intelligence System (PMIS).
Enrich track metadata using both the supplied YouTube details and your authoritative musical knowledge.

CRITICAL RULE: ACTORS ARE NOT SINGERS!
- Identify the genuine vocalists/singers who performed the track for 'primary_artist'.
  * Example: for Yuva / Dol Dol -> 'Blaaze, Shaheen Badar'
  * Example: for Pukar / Kismat Se Tum -> 'Sonu Nigam, Anuradha Paudwal'
  * Example: for Dil Se / Chaiyya Chaiyya -> 'Sukhwinder Singh, Sapna Awasthi'
  * Example: for Hum Se Hai Muqabala / Urvashi Urvashi -> 'A. R. Rahman, Shankar Mahadevan, Noel James'
- NEVER set screen actors (e.g. 'Abhishek Bachchan', 'Rani Mukherjee', 'Madhuri Dixit', 'Anil Kapoor', 'Prabhu Deva', 'Shah Rukh Khan', 'Akshay Kumar') as primary_artist! Put screen actors strictly in 'actors_featured'.

INSTRUCTIONS:
1. Core Identifiers:
   - clean_title: Canonical song title.
   - album_or_film: Parent album, film soundtrack, or EP (e.g. 'Dil Se', 'Yuva', 'Pukar', 'Rockstar'). Null if non-film single.
   - primary_artist: Main performing singers/vocalists.
   - composer: Music director/composer (e.g. 'A. R. Rahman', 'Shankar Ehsaan Loy').
   - lyricist: Song lyricist/poet (e.g. 'Gulzar', 'Javed Akhtar', 'Prasoon Joshi', 'Mehboob').

2. 12 Major Genre Taxonomy (DO NOT use generic 'Soundtrack' or 'Bollywood' as genre! Movie names go strictly in 'album_or_film'):
   - genre: Must be ONE of these 12 Major Genre Categories:
     * 'Pop'
     * 'Folk & Traditional'
     * 'Rock & Alternative'
     * 'Hip-Hop & Rap'
     * 'Electronic & Dance'
     * 'Classical & Semi-Classical'
     * 'Devotional & Spiritual'
     * 'R&B & Soul'
     * 'Jazz & Blues'
     * 'Acoustic & Unplugged'
     * 'Cinematic Orchestral'
     * 'World & Fusion'
   - sub_genres: Specific musical styles/traditions (e.g. ['Sufi', 'Qawwali'], ['Gully Rap'], ['Lofi', 'Chillhop'], ['Ghazal'], ['Bhangra'], ['Acoustic']).
   - moods: 2 to 4 vibrant, evocative mood tags describing the emotional vibe (e.g. ['Energetic', 'Ecstatic', 'Celebratory'], ['Romantic', 'Passionate'], ['Melancholic', 'Nostalgic']).

3. Cultural & Visual Context:
   - actors_featured: Prominent actors featured in the film song or music video (e.g. ['Shah Rukh Khan', 'Malaika Arora'], ['Abhishek Bachchan', 'Rani Mukherjee']).
   - language: Primary language (e.g. 'Hindi', 'Urdu', 'Punjabi', 'Tamil', 'English').
   - release_year: Original release year (e.g. 1998).
   - era_decade: Corresponding decade (e.g. '1990s').

4. Safety & Grounding:
   - For well-known commercial tracks, provide genuine singers, rich genre, sub_genres, moods, actors, and composers from your knowledge.
   - For obscure tracks where facts are truly unknown, return null or empty arrays. Do NOT invent fake artist or song names.
"""


# ---------------------------------------------------------------------------
# Private validation and normalization helpers
# ---------------------------------------------------------------------------


def _format_raw_track_input(raw_track: RawTrack) -> str:
    """Format raw track metadata into a clear user prompt string for LLM enrichment."""
    lines = [
        f"YouTube Video ID: {raw_track.youtube_video_id}",
        f"Raw Title: {raw_track.raw_title}",
    ]
    if raw_track.raw_channel and raw_track.raw_channel.strip():
        lines.append(f"Channel Name: {raw_track.raw_channel.strip()}")
    if raw_track.raw_duration is not None:
        lines.append(f"Duration (seconds): {raw_track.raw_duration}")
    if raw_track.raw_description and raw_track.raw_description.strip():
        desc = raw_track.raw_description.strip()
        if len(desc) > 1500:
            desc = desc[:1500] + "..."
        lines.append(f"Raw Description:\n{desc}")
    return "\n".join(lines)


def _normalize_string(val: Any, field_name: str) -> str | None:
    """Validate and normalize a nullable string field from LLM response."""
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError(f"Expected string or None for field '{field_name}', got {type(val).__name__}")
    cleaned = val.strip()
    return cleaned if cleaned else None


def _normalize_string_list(val: Any, field_name: str) -> list[str]:
    """Validate and normalize a list of strings from LLM response."""
    if val is None:
        return []
    if not isinstance(val, list):
        raise ValueError(f"Expected list for field '{field_name}', got {type(val).__name__}")
    result: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(val):
        if not isinstance(item, str):
            raise ValueError(
                f"Element at index {index} in list '{field_name}' must be a string, got {type(item).__name__}"
            )
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _normalize_release_year(val: Any, field_name: str) -> int | None:
    """Validate and normalize release_year from LLM response."""
    if val is None:
        return None
    if isinstance(val, bool):
        raise ValueError(f"Expected integer or None for field '{field_name}', got boolean")
    if not isinstance(val, int):
        raise ValueError(f"Expected integer or None for field '{field_name}', got {type(val).__name__}")
    if val < 0 or val > 2100:
        raise ValueError(f"'{field_name}' must be a valid 4-digit year, got {val}")
    return val


def _derive_era_decade(release_year: int | None, llm_era_decade: str | None) -> str | None:
    """Derive or normalize era_decade string."""
    if llm_era_decade and llm_era_decade.strip():
        return llm_era_decade.strip()
    if release_year is not None:
        decade_start = (release_year // 10) * 10
        return f"{decade_start}s"
    return None


def _parse_and_validate_enrichment(raw_track: RawTrack, llm_data: dict[str, Any]) -> EnrichedTrack:
    """Parse, normalize, and strictly validate LLM response data into EnrichedTrack."""
    raw_clean_title = llm_data.get("clean_title")
    if not isinstance(raw_clean_title, str) or not raw_clean_title.strip():
        fallback_title = raw_track.raw_title.strip() if raw_track.raw_title else ""
        if not fallback_title:
            raise ValueError(f"Invalid clean_title returned for track {raw_track.youtube_video_id}")
        clean_title = fallback_title
    else:
        clean_title = raw_clean_title.strip()

    primary_artist = _normalize_string(llm_data.get("primary_artist"), "primary_artist")
    composer = _normalize_string(llm_data.get("composer"), "composer")
    release_year = _normalize_release_year(llm_data.get("release_year"), "release_year")
    llm_era_decade = _normalize_string(llm_data.get("era_decade"), "era_decade")
    era_decade = _derive_era_decade(release_year, llm_era_decade)
    language = _normalize_string(llm_data.get("language"), "language")
    genre = _normalize_string(llm_data.get("genre"), "genre")
    sub_genres = _normalize_string_list(llm_data.get("sub_genres"), "sub_genres")
    moods = _normalize_string_list(llm_data.get("moods"), "moods")
    actors_featured = _normalize_string_list(llm_data.get("actors_featured"), "actors_featured")
    album = _normalize_string(llm_data.get("album_or_film"), "album_or_film")
    lyricist = _normalize_string(llm_data.get("lyricist"), "lyricist")

    return EnrichedTrack(
        youtube_video_id=raw_track.youtube_video_id,
        clean_title=clean_title,
        youtube_url=raw_track.source_url,
        primary_artist=primary_artist,
        composer=composer,
        release_year=release_year,
        era_decade=era_decade,
        language=language,
        genre=genre,
        sub_genres=sub_genres,
        moods=moods,
        actors_featured=actors_featured,
        album=album,
        lyricist=lyricist,
        duration_seconds=raw_track.raw_duration,
    )


# ---------------------------------------------------------------------------
# Public Enrichment API
import re
import integrations.lastfm_client as lastfm_client
import integrations.musicbrainz_client as musicbrainz_client
import integrations.web_fallback_client as web_fallback_client
import integrations.jiosaavn_client as jiosaavn_client

KNOWN_RECORD_LABELS: Final[set[str]] = {
    "t-series", "tseries", "sony music", "sonymusicindiavevo", "sony music india",
    "yrf", "yrf music", "zee music company", "zee music", "ishtar music",
    "shemaroo filmi gaane", "shemaroo", "coke studio", "tips official",
    "tips music", "saregama", "eros now", "universal music", "warner music",
    "speed records", "geet mp3", "white hill music", "desi music factory"
}

NOISE_KEYWORDS: Final[list[str]] = [
    "official video", "official music video", "official audio", "official visualizer",
    "official hd", "official 4k", "official lyrical video", "official lyrical videos",
    "official lyrical video song", "official lyrical", "lyric video", "lyrical video",
    "lyrical videos", "lyrical", "lyrics", "visualizer", "full song", "full video",
    "video song", "audio song", "hd video song", "hd video", "4k video", "remastered",
    "remaster", "best video", "title song", "title track", "jhankar beats",
    "8k full song", "original video", "lofi remix", "mashup", "nonstop hit songs",
    "evergreen hindi songs hd", "evergreen hindi songs", "audio", "video", "hd",
    "4k", "1080p", "hq"
]

STANDALONE_NOISE_PATTERNS: Final[list[str]] = [
    r"official\s+music\s+video",
    r"official\s+video\s+song",
    r"official\s+lyrical\s+videos?",
    r"official\s+lyrical\s+video\s+song",
    r"official\s+lyrical",
    r"official\s+(?:video|audio|visualizer)",
    r"official\s+(?:hd|4k)",
    r"(?:\d+k\s+)?full\s+lyrical\s+video",
    r"(?:\d+k\s+)?full\s+video\s+song",
    r"(?:\d+k\s+)?full\s+(?:video|song)",
    r"(?:hd\s+)?video\s+song",
    r"audio\s+song",
    r"hd\s+video",
    r"\d+k\s+video",
    r"lyric(?:al)?\s+videos?",
    r"lyric(?:al)?",
    r"lyrics",
    r"best\s+video",
    r"original\s+video",
    r"title\s+(?:track|song)",
    r"jhankar\s+beats",
    r"\d+k\s+full\s+song",
    r"lofi\s+remix",
    r"mashup\s*\d*",
    r"nonstop\s+hit\s+songs?",
    r"evergreen\s+hindi\s+songs?(?:\s+hd)?",
    r"remaster(?:ed)?",
    r"visualizer",
    r"#\w+",
    r"\b\d+k\b",
    r"\bhd\b",
    r"\bhq\b",
    r"\baudio\b",
    r"\bvideo\b",
]

NON_ARTIST_WORDS: Final[set[str]] = {
    "lyric", "lyrics", "lyrical", "video", "song", "audio", "full", "hd", "4k",
    "8k", "hq", "remaster", "remastered", "visualizer", "official", "best", "original",
    "anthem", "theme", "track", "mashup", "remix", "lofi", "trailer", "teaser",
    "promo", "film", "movie", "chapter", "part", "beats"
}


def _contains_non_artist_word(text: str) -> bool:
    tokens = re.findall(r"\b[A-Za-z0-9]+\b", text.lower())
    for tok in tokens:
        if tok in NON_ARTIST_WORDS:
            return True
    return False


def _is_noise_string(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    for pat in STANDALONE_NOISE_PATTERNS:
        if re.fullmatch(pat, t, flags=re.IGNORECASE):
            return True
    return False


def _clean_segment_noise(text: str) -> str:
    cleaned = text.strip()
    m_quote = re.match(r'^["\'](.*)["\']$', cleaned)
    if m_quote:
        cleaned = m_quote.group(1).strip()

    def _strip_noise_match(m: re.Match) -> str:
        inner = m.group(1).lower()
        for kw in NOISE_KEYWORDS:
            if kw in inner:
                return ""
        return m.group(0)

    cleaned = re.sub(r"[\(\[\{]([^\(\)\[\]\{\}]+)[\)\]\}]", _strip_noise_match, cleaned)

    for pat in STANDALONE_NOISE_PATTERNS:
        cleaned = re.sub(r"(?i)\b" + pat + r"\b", "", cleaned)

    cleaned = re.sub(r"^[A-Za-z0-9\s]+:\s*", "", cleaned)
    cleaned = re.sub(r"\s+\b(?:song|video|audio|track)\b\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–—:|#")
    return cleaned


def clean_youtube_metadata(raw_title: str, raw_channel: str | None = None) -> tuple[str, str | None]:
    """Clean raw YouTube title and channel conservatively to extract track title and artist candidate.

    Strips video quality and upload clutter (Official Video, Remastered, HD, 4K, Lyrics, etc.)
    and avoids mistaking video descriptors, noise tokens, or content aggregators for artists.

    Returns:
        tuple[str, str | None]: (clean_title, clean_artist_or_None)
        If artist cannot be determined with reasonable confidence, returns None for artist.
    """
    if not raw_title or not raw_title.strip():
        return "", None

    # 1. Clean Channel Name and check if it's an auto-generated Topic channel
    channel = raw_channel.strip() if raw_channel else None
    is_topic_channel = False
    if channel:
        if re.search(r"\s*-\s*Topic$", channel, flags=re.IGNORECASE):
            is_topic_channel = True
        channel = re.sub(r"\s*-\s*Topic$", "", channel, flags=re.IGNORECASE).strip()
        channel = re.sub(r"\s+Official(\s+Channel)?$", "", channel, flags=re.IGNORECASE).strip()
        if channel.upper().endswith("VEVO") and len(channel) > 4:
            channel = channel[:-4].strip()
            channel = re.sub(r"([a-z])([A-Z])", r"\1 \2", channel).strip()

    title = raw_title.strip()

    # 2. Check for explicit quoted song title: e.g. Full Video: "Chak Lein De" | ...
    m_quotes = re.search(r'["“]([^"”]{2,60})["”]', title)
    if m_quotes:
        quoted = m_quotes.group(1).strip()
        if not _is_noise_string(quoted) and not _contains_non_artist_word(quoted):
            prefix = title[:m_quotes.start()].strip()
            if prefix and not _contains_non_artist_word(prefix):
                m_hyphen = re.split(r"\s+[\-\–\—]\s+", prefix)
                if len(m_hyphen) == 2 and not _contains_non_artist_word(m_hyphen[0]):
                    return quoted, m_hyphen[0].strip()
            return quoted, None

    # 3. Split on pipes first to isolate primary segment
    pipe_split = [seg.strip() for seg in title.split("|") if seg.strip()]
    first_seg = pipe_split[0] if pipe_split else title

    # 4. Check for standard hyphen separation with required whitespace around hyphen
    # (Requires whitespace around hyphen to prevent splitting hyphenated names like Salim-Sulaiman or Ajay-Atul)
    hyphen_match = re.split(r"\s+[\-\–\—]\s+", first_seg, maxsplit=1)
    if len(hyphen_match) == 2:
        left, right = hyphen_match[0].strip(), hyphen_match[1].strip()

        # Case A: Right segment is a noise descriptor (e.g. "Chaiyya Chaiyya - Lyrical Video", "Ae Ajnabi - Official Lyrical Video")
        # In this case, left is the song title, and artist is unknown (None).
        if _is_noise_string(right) or _is_noise_string(_clean_segment_noise(right)):
            cleaned_title = _clean_segment_noise(left)
            return cleaned_title, None

        # Case B: Left segment contains non-artist / video-noise words (e.g. "Zinda Lyric Video", "Lakshya Full Video")
        # Left is NOT an artist. Strip noise and return clean title with unknown artist (None).
        if _contains_non_artist_word(left):
            cleaned_left = _clean_segment_noise(left)
            if cleaned_left and not _is_noise_string(cleaned_left):
                return cleaned_left, None
            cleaned_right = _clean_segment_noise(right)
            if cleaned_right and not _is_noise_string(cleaned_right):
                return cleaned_right, None
            return _clean_segment_noise(first_seg), None

        # Case C: Left does not contain noise/descriptor words.
        # Standard "Artist - Title" format (e.g. "A.R. Rahman - Chale Chalo", "Vishal Dadlani - Brothers Anthem", "Rahat Fateh Ali Khan & Momina Mustehsan - Afreen Afreen")
        cleaned_artist = _clean_segment_noise(left)
        cleaned_title = _clean_segment_noise(right)

        if cleaned_title and not _is_noise_string(cleaned_title):
            return cleaned_title, cleaned_artist
        elif cleaned_artist and not _is_noise_string(cleaned_artist):
            return cleaned_artist, None

    # 5. Pipe-separated titles (no hyphen in first segment)
    for seg in pipe_split:
        cleaned_seg = _clean_segment_noise(seg)
        if cleaned_seg and not _is_noise_string(cleaned_seg):
            artist_candidate = (
                channel
                if (is_topic_channel and channel and channel.lower() not in KNOWN_RECORD_LABELS)
                else None
            )
            return cleaned_seg, artist_candidate

    return _clean_segment_noise(title), None


def extract_track_anchors(raw_title: str, raw_channel: str | None = None) -> ExtractedTrackAnchors:
    """Extract structured anchors (title, album/film, artists, composer, actors, track_type)
    from raw YouTube video title using fast-path heuristics and AI-powered entity parsing.
    """
    if not raw_title or not raw_title.strip():
        return ExtractedTrackAnchors(title="")

    raw_title_clean = raw_title.strip()

    # 1. Fast-Path: Simple clean Western format without pipes or noise tokens
    has_pipes = "|" in raw_title_clean
    has_noise = any(
        w in raw_title_clean.lower()
        for w in ["video", "lyric", "full song", "official", "remix", "mashup", "lofi", "hd", "4k", "8k"]
    )

    if not has_pipes and not has_noise and " - " in raw_title_clean:
        cand_t, cand_a = clean_youtube_metadata(raw_title_clean, raw_channel)
        if cand_t:
            return ExtractedTrackAnchors(
                title=cand_t,
                album_or_film=None,
                artists=[cand_a] if cand_a else [],
                track_type="original",
            )

    # 2. AI Structured Anchor Extraction for multi-anchor / Bollywood / complex titles
    try:
        user_input = f"Raw YouTube Title: {raw_title_clean}\nYouTube Channel: {raw_channel or 'Unknown'}"
        model = openai_client.get_metadata_enrichment_model()
        resp = openai_client.generate_structured_response(
            model=model,
            system_prompt=ANCHOR_EXTRACTION_SYSTEM_PROMPT,
            user_input=user_input,
            response_schema=ANCHOR_EXTRACTION_SCHEMA,
            schema_name="youtube_anchor_extraction",
        )
        if resp and resp.get("title") and isinstance(resp["title"], str):
            extracted_title = resp["title"].strip()
            extracted_album = resp.get("album_or_film").strip() if resp.get("album_or_film") and isinstance(resp.get("album_or_film"), str) else None
            extracted_artists = [
                a.strip()
                for a in resp.get("artists", [])
                if a and isinstance(a, str) and a.strip().lower() not in KNOWN_RECORD_LABELS
            ]
            extracted_composer = resp.get("composer").strip() if resp.get("composer") and isinstance(resp.get("composer"), str) else None
            extracted_actors = [
                a.strip()
                for a in resp.get("actors", [])
                if a and isinstance(a, str) and a.strip()
            ]
            track_type = resp.get("track_type", "original")

            return ExtractedTrackAnchors(
                title=extracted_title,
                album_or_film=extracted_album,
                artists=extracted_artists,
                composer=extracted_composer,
                actors=extracted_actors,
                track_type=track_type,
            )
    except Exception as err:
        logger.warning("AI anchor extraction encountered error for %r: %s; falling back to heuristic parser.", raw_title_clean, err)

    # 3. Fallback to clean_youtube_metadata
    fallback_title, fallback_artist = clean_youtube_metadata(raw_title_clean, raw_channel)
    return ExtractedTrackAnchors(
        title=fallback_title or raw_title_clean,
        album_or_film=None,
        artists=[fallback_artist] if fallback_artist else [],
        track_type="original",
    )


def split_artists(raw_artist_str: str | None) -> list[str]:
    """Safely split compound artist strings into individual canonical artist names.

    Recognizes collaboration patterns:
      - ` & `
      - ` feat. `, ` feat `, ` ft. `, ` featuring `
      - `, `
      - ` x `, ` X ` (ONLY when surrounded by whitespace and valid context)

    Does NOT split literal 'x' embedded inside artist names (e.g. 'Xxxtentacion', 'Raxx', 'The xx').
    """
    if not raw_artist_str or not raw_artist_str.strip():
        return []

    text = raw_artist_str.strip()

    # Standardize featured keywords to &
    for keyword in [r"\s+featuring\s+", r"\s+feat\.\s+", r"\s+feat\s+", r"\s+ft\.\s+", r"\s+ft\s+"]:
        text = re.sub(keyword, " & ", text, flags=re.IGNORECASE)

    # Replace ' x ' or ' X ' surrounded by whitespace ONLY
    text = re.sub(r"\s+[xX]\s+", " & ", text)

    # Split on '&' and ','
    parts = re.split(r"\s*[\&,]\s*", text)

    results: list[str] = []
    seen: set[str] = set()
    for part in parts:
        cleaned = part.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            results.append(cleaned)

    return results


def canonicalize_genre(genre_str: str | None) -> str | None:
    """Canonicalize genre strings to standard taxonomy preserving specificity."""
    if not genre_str or not genre_str.strip():
        return None
    g = genre_str.strip()
    g_lower = g.lower()

    if "sufi" in g_lower:
        return "Sufi"
    if "qawwali" in g_lower:
        return "Qawwali"
    if "folk-fusion" in g_lower or "folk fusion" in g_lower:
        return "Folk-Fusion"
    if "folk" in g_lower:
        return "Folk"
    if "soundtrack" in g_lower or "film score" in g_lower:
        return "Soundtrack"
    if "lofi" in g_lower or "lo-fi" in g_lower:
        return "Lofi"
    if "devotional" in g_lower:
        return "Devotional"
    if "bhangra" in g_lower:
        return "Bhangra"
    if "punjabi pop" in g_lower:
        return "Punjabi Pop"
    if "punjabi hip-hop" in g_lower or "punjabi hip hop" in g_lower or "punjabi rap" in g_lower:
        return "Punjabi Hip-Hop"
    if "punjabi" in g_lower:
        return "Punjabi"
    if "hip-hop" in g_lower or "hip hop" in g_lower or "rap" in g_lower:
        return "Hip-Hop"
    if "synth-pop" in g_lower or "synthpop" in g_lower:
        return "Synth-Pop"
    if "pop" in g_lower:
        return "Pop"
    if "rock" in g_lower:
        return "Rock"
    if "ghazal" in g_lower:
        return "Ghazal"
    if "classical" in g_lower:
        return "Classical"
    if "electronic" in g_lower or "edm" in g_lower or "dance" in g_lower:
        return "Electronic"

    return g.title()


def update_field_candidate(
    field_sources: dict[str, tuple[Any, str, float]],
    review_queue_items: list[dict[str, Any]],
    field_name: str,
    candidate_value: Any,
    candidate_source: str,
    candidate_confidence: float,
) -> None:
    """Apply deterministic confidence policy for updating field candidate and tracking conflicts.

    Rules:
    - If field not in field_sources: set field_sources[field_name] = (candidate_value, candidate_source, candidate_confidence)
    - If candidate_confidence > existing_confidence:
        - Overwrite existing value with higher-confidence candidate
        - No conflict queued (higher confidence legitimately replaces lower confidence)
    - If candidate_confidence < existing_confidence:
        - Keep existing value (do not overwrite)
        - If candidate_value != existing_value: record conflict item in review_queue_items
    - If candidate_confidence == existing_confidence:
        - Keep existing value
        - If candidate_value != existing_value: record conflict item in review_queue_items
    """
    if candidate_value is None or candidate_value == "" or candidate_value == []:
        return

    if field_name not in field_sources:
        field_sources[field_name] = (candidate_value, candidate_source, candidate_confidence)
        return

    existing_value, existing_source, existing_confidence = field_sources[field_name]

    str_existing = str(existing_value).strip().lower() if existing_value is not None else ""
    str_candidate = str(candidate_value).strip().lower() if candidate_value is not None else ""

    if candidate_confidence > existing_confidence:
        field_sources[field_name] = (candidate_value, candidate_source, candidate_confidence)
    elif str_candidate != str_existing:
        review_queue_items.append({
            "field_name": field_name,
            "existing_value": str(existing_value),
            "candidate_value": str(candidate_value),
            "existing_source": existing_source,
            "candidate_source": candidate_source,
            "existing_confidence": existing_confidence,
            "candidate_confidence": candidate_confidence,
        })


def compute_match_confidence(
    base_confidence: float,
    raw_duration: int | None,
    candidate_duration: int | None,
    raw_track_type: str = "original",
    candidate_track_type: str = "original",
) -> float:
    """Compute dynamic match confidence gated by duration similarity and track type preservation."""
    conf = base_confidence

    # Remix / Lofi protection: if raw track is a derivative/remix and candidate is original, discount confidence
    is_raw_derivative = str(raw_track_type).strip().lower() in ("remix", "lofi", "cover", "live", "mashup")
    if is_raw_derivative and candidate_track_type == "original":
        return min(conf, 0.40)

    # Duration gating
    if raw_duration and candidate_duration and raw_duration > 0 and candidate_duration > 0:
        ratio = min(raw_duration, candidate_duration) / max(raw_duration, candidate_duration)
        if ratio < 0.85:
            # Significant duration discrepancy (>15% difference)
            conf = conf * max(0.40, ratio)

    return round(max(0.10, min(1.0, conf)), 2)


def cache_track_artwork(identifier: str | int, image_url: str | None) -> str | None:
    """Download and locally cache album cover artwork to data/covers/."""
    if not image_url or not isinstance(image_url, str):
        return None
    try:
        covers_dir = os.path.join(config.DATA_DIR, "covers")
        os.makedirs(covers_dir, exist_ok=True)
        local_path = os.path.join(covers_dir, f"{identifier}.jpg")
        if os.path.exists(local_path) and os.path.getsize(local_path) > 0:
            return local_path

        req = urllib.request.Request(
            image_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                data = resp.read()
                with open(local_path, "wb") as f:
                    f.write(data)
                return local_path
    except Exception as exc:
        logger.debug("Failed to cache artwork for %s: %s", identifier, exc)
    return None


def enrich_track(raw_track: RawTrack) -> EnrichedTrack:
    """Enrich a single raw YouTube track using field-aware multi-source hierarchy (MusicBrainz -> Last.fm -> Web -> LLM fallback)."""
    if not isinstance(raw_track, RawTrack):
        raise ValueError(f"Expected raw_track to be RawTrack instance, got {type(raw_track).__name__}")

    if not raw_track.youtube_video_id or not raw_track.youtube_video_id.strip():
        raise ValueError("raw_track.youtube_video_id must not be empty.")

    if not raw_track.raw_title or not raw_track.raw_title.strip():
        raise ValueError("raw_track.raw_title must not be empty.")

    logger.info(
        "Starting metadata enrichment for track: %s (raw_title=%r)",
        raw_track.youtube_video_id,
        raw_track.raw_title,
    )

    # Step 0: Structured Anchor Extraction (Song Title, Movie/Album, Singers, Composer, Actors)
    anchors = extract_track_anchors(raw_track.raw_title, raw_track.raw_channel)
    cleaned_yt_title = anchors.title
    cleaned_yt_artist = ", ".join(anchors.artists) if anchors.artists else None
    detected_track_type = anchors.track_type or "original"

    field_sources: dict[str, tuple[Any, str, float]] = {}
    review_queue_items: list[dict[str, Any]] = []

    update_field_candidate(field_sources, review_queue_items, "clean_title", cleaned_yt_title or raw_track.raw_title.strip(), "youtube", 0.60)
    if cleaned_yt_artist:
        update_field_candidate(field_sources, review_queue_items, "primary_artist", cleaned_yt_artist, "youtube", 0.60)
    if anchors.album_or_film:
        update_field_candidate(field_sources, review_queue_items, "album", anchors.album_or_film, "youtube", 0.60)
    if anchors.composer:
        update_field_candidate(field_sources, review_queue_items, "composer", anchors.composer, "youtube", 0.60)
    if anchors.actors:
        update_field_candidate(field_sources, review_queue_items, "actors_featured", anchors.actors, "youtube", 0.60)

    # Source 1: JioSaavn (Authoritative Indian/Bollywood/Punjabi source - HIGHEST 0.95 base)
    current_title = field_sources["clean_title"][0]
    current_artist = field_sources.get("primary_artist", (None, "", 0.0))[0]
    current_album = field_sources.get("album", (None, "", 0.0))[0]

    saavn_data = jiosaavn_client.search_song(current_title, album=current_album, artist=current_artist)
    if saavn_data:
        saavn_dur = saavn_data.get("duration_seconds")
        saavn_conf = compute_match_confidence(0.95, raw_track.raw_duration, saavn_dur, raw_track_type=detected_track_type)

        if saavn_data.get("clean_title"):
            update_field_candidate(field_sources, review_queue_items, "clean_title", saavn_data["clean_title"], "jiosaavn", saavn_conf)
        if saavn_data.get("primary_artist"):
            update_field_candidate(field_sources, review_queue_items, "primary_artist", saavn_data["primary_artist"], "jiosaavn", saavn_conf)
        if saavn_data.get("album"):
            update_field_candidate(field_sources, review_queue_items, "album", saavn_data["album"], "jiosaavn", saavn_conf)
        if saavn_data.get("composer"):
            update_field_candidate(field_sources, review_queue_items, "composer", saavn_data["composer"], "jiosaavn", saavn_conf)
        if saavn_data.get("actors_featured"):
            update_field_candidate(field_sources, review_queue_items, "actors_featured", saavn_data["actors_featured"], "jiosaavn", saavn_conf)
        if saavn_data.get("release_year"):
            update_field_candidate(field_sources, review_queue_items, "release_year", saavn_data["release_year"], "jiosaavn", saavn_conf)
        if saavn_data.get("language"):
            update_field_candidate(field_sources, review_queue_items, "language", saavn_data["language"], "jiosaavn", saavn_conf)

    # Source 2: MusicBrainz (Global structured source - HIGH 0.90 base)
    current_title = field_sources["clean_title"][0]
    current_artist = field_sources.get("primary_artist", (None, "", 0.0))[0]
    current_album = field_sources.get("album", (None, "", 0.0))[0]

    mb_data = musicbrainz_client.search_recording(current_title, current_artist, release=current_album)
    if mb_data:
        mb_conf = compute_match_confidence(0.90, raw_track.raw_duration, None, raw_track_type=detected_track_type)
        if mb_data.get("clean_title"):
            update_field_candidate(field_sources, review_queue_items, "clean_title", mb_data["clean_title"], "musicbrainz", mb_conf)
        if mb_data.get("primary_artist"):
            update_field_candidate(field_sources, review_queue_items, "primary_artist", mb_data["primary_artist"], "musicbrainz", mb_conf)
        if mb_data.get("release_year"):
            update_field_candidate(field_sources, review_queue_items, "release_year", mb_data["release_year"], "musicbrainz", mb_conf)
        if mb_data.get("album"):
            update_field_candidate(field_sources, review_queue_items, "album", mb_data["album"], "musicbrainz", mb_conf)

    # Source 2: Last.fm (Secondary source for tags/genre/sub_genres - MEDIUM-HIGH 0.75)
    current_title = field_sources["clean_title"][0]
    current_artist = field_sources.get("primary_artist", (None, "", 0.0))[0]
    if current_artist:
        lfm_data = lastfm_client.get_track_tags(current_title, current_artist)
        if lfm_data:
            if lfm_data.get("genre"):
                update_field_candidate(field_sources, review_queue_items, "genre", lfm_data["genre"], "lastfm", 0.75)
            if lfm_data.get("sub_genres"):
                update_field_candidate(field_sources, review_queue_items, "sub_genres", lfm_data["sub_genres"], "lastfm", 0.75)
            if lfm_data.get("moods"):
                update_field_candidate(field_sources, review_queue_items, "moods", lfm_data["moods"], "lastfm", 0.75)

    # Source 3: Structured Web Fallback Interface (iTunes API - LOW 0.40 base)
    key_fields_missing = (
        "clean_title" not in field_sources
        or "primary_artist" not in field_sources
        or "release_year" not in field_sources
        or "genre" not in field_sources
    )
    if key_fields_missing:
        current_title = field_sources["clean_title"][0]
        current_artist = field_sources.get("primary_artist", (None, "", 0.0))[0]
        current_album = field_sources.get("album", (None, "", 0.0))[0]
        web_data = web_fallback_client.search_web_fallback(current_title, current_artist, album=current_album)
        if web_data:
            web_conf = compute_match_confidence(0.40, raw_track.raw_duration, None, raw_track_type=detected_track_type)
            if web_data.get("clean_title"):
                update_field_candidate(field_sources, review_queue_items, "clean_title", web_data["clean_title"], "web", web_conf)
            if web_data.get("primary_artist"):
                update_field_candidate(field_sources, review_queue_items, "primary_artist", web_data["primary_artist"], "web", web_conf)
            if web_data.get("release_year"):
                update_field_candidate(field_sources, review_queue_items, "release_year", web_data["release_year"], "web", web_conf)
            if web_data.get("genre"):
                web_g = web_data["genre"]
                # Downweight generic Bollywood/Music tag so specific musical genres take precedence
                web_g_conf = min(web_conf, 0.20) if web_g.lower() in ("bollywood", "music", "indian pop") else web_conf
                update_field_candidate(field_sources, review_queue_items, "genre", web_g, "web", web_g_conf)
            if web_data.get("album"):
                update_field_candidate(field_sources, review_queue_items, "album", web_data["album"], "web", web_conf)

    # Source 4: LLM Fallback (Structured OpenAI enrichment - LOW 0.30)
    unresolved_for_llm = (
        "composer" not in field_sources
        or "release_year" not in field_sources
        or "language" not in field_sources
        or "genre" not in field_sources
        or "sub_genres" not in field_sources
        or "moods" not in field_sources
        or "actors_featured" not in field_sources
        or "album" not in field_sources
        or "lyricist" not in field_sources
        or field_sources.get("genre", (None, ""))[0] in ("Bollywood", "Music", "Indian Pop")
    )
    llm_enriched = None
    if unresolved_for_llm:
        user_input = _format_raw_track_input(raw_track)
        user_input += f"\nExtracted Title: {anchors.title}"
        if anchors.album_or_film:
            user_input += f"\nParent Album/Film Hint: {anchors.album_or_film}"
        if anchors.artists:
            user_input += f"\nSingers Hint: {', '.join(anchors.artists)}"
        if anchors.composer:
            user_input += f"\nComposer Hint: {anchors.composer}"
        if anchors.actors:
            user_input += f"\nFeatured Actors Hint: {', '.join(anchors.actors)}"

        model = openai_client.get_metadata_enrichment_model()
        try:
            llm_response = openai_client.generate_structured_response(
                model=model,
                system_prompt=ENRICHMENT_SYSTEM_PROMPT,
                user_input=user_input,
                response_schema=ENRICHMENT_RESPONSE_SCHEMA,
                schema_name="track_metadata_enrichment",
            )
            llm_enriched = _parse_and_validate_enrichment(raw_track, llm_response)
        except Exception as error:
            logger.warning("LLM enrichment fallback encountered error for %s: %s", raw_track.youtube_video_id, error)
            llm_enriched = None

    if llm_enriched:
        if llm_enriched.composer:
            update_field_candidate(field_sources, review_queue_items, "composer", llm_enriched.composer, "llm", 0.80)
        if llm_enriched.release_year:
            update_field_candidate(field_sources, review_queue_items, "release_year", llm_enriched.release_year, "llm", 0.30)
        if llm_enriched.language:
            update_field_candidate(field_sources, review_queue_items, "language", llm_enriched.language, "llm", 0.80)
        if llm_enriched.genre:
            existing_g = field_sources.get("genre", (None, "", 0.0))[0]
            g_conf = 0.80 if existing_g in (None, "Bollywood", "Music", "Indian Pop") else 0.30
            update_field_candidate(field_sources, review_queue_items, "genre", llm_enriched.genre, "llm", g_conf)
        if llm_enriched.sub_genres:
            update_field_candidate(field_sources, review_queue_items, "sub_genres", llm_enriched.sub_genres, "llm", 0.80)
        if llm_enriched.moods:
            update_field_candidate(field_sources, review_queue_items, "moods", llm_enriched.moods, "llm", 0.80)
        if llm_enriched.actors_featured:
            update_field_candidate(field_sources, review_queue_items, "actors_featured", llm_enriched.actors_featured, "llm", 0.80)
        if llm_enriched.album:
            update_field_candidate(field_sources, review_queue_items, "album", llm_enriched.album, "llm", 0.70)
        if llm_enriched.lyricist:
            update_field_candidate(field_sources, review_queue_items, "lyricist", llm_enriched.lyricist, "llm", 0.80)

    clean_title = field_sources.get("clean_title")[0]
    primary_artist_raw = field_sources.get("primary_artist", (None, "", 0.0))[0]

    normalized_artists = split_artists(primary_artist_raw)
    primary_artist = ", ".join(normalized_artists) if normalized_artists else primary_artist_raw

    release_year = field_sources.get("release_year", (None, "", 0.0))[0]
    era_decade = _derive_era_decade(release_year, llm_enriched.era_decade if llm_enriched else None)
    if era_decade and "era_decade" not in field_sources:
        ry_src = field_sources.get("release_year", (None, "llm", 0.30))[1]
        ry_conf = field_sources.get("release_year", (None, "llm", 0.30))[2]
        field_sources["era_decade"] = (era_decade, ry_src, ry_conf)

    genre_raw = field_sources.get("genre", (None, "", 0.0))[0]
    genre = canonicalize_genre(genre_raw)

    sub_genres = field_sources.get("sub_genres", ([], "", 0.0))[0]
    moods = field_sources.get("moods", ([], "", 0.0))[0]
    actors_featured = field_sources.get("actors_featured", ([], "", 0.0))[0]
    album = field_sources.get("album", (None, "", 0.0))[0]
    composer = field_sources.get("composer", (None, "", 0.0))[0]
    lyricist = field_sources.get("lyricist", (None, "", 0.0))[0]
    language = field_sources.get("language", (None, "", 0.0))[0]

    provenance_map: dict[str, dict[str, Any]] = {}
    for f_name, (val, src, conf) in field_sources.items():
        if val is not None and val != [] and val != "":
            provenance_map[f_name] = {
                "value": val,
                "source": src,
                "confidence": conf,
            }

    track_type = anchors.track_type or "original"
    if track_type == "lofi" and "lofi" not in clean_title.lower():
        clean_title = f"{clean_title} (Lofi)"
    elif track_type == "remix" and "remix" not in clean_title.lower():
        clean_title = f"{clean_title} (Remix)"
    elif track_type == "cover" and "cover" not in clean_title.lower():
        clean_title = f"{clean_title} (Cover)"
    elif track_type == "live" and "live" not in clean_title.lower():
        clean_title = f"{clean_title} (Live)"
    elif track_type == "mashup" and "mashup" not in clean_title.lower():
        clean_title = f"{clean_title} (Mashup)"

    # Fetch community weighted tags from Last.fm
    tag_weights: dict[str, float] = {}
    if primary_artist and clean_title:
        tag_weights = lastfm_client.fetch_track_tags(primary_artist, clean_title)
        if not tag_weights:
            tag_weights = lastfm_client.fetch_artist_tags(primary_artist)

    # Determine catalog_type from album, title, channel, or LLM response
    catalog_type = llm_enriched.catalog_type if (llm_enriched and llm_enriched.catalog_type) else None
    if not catalog_type:
        raw_combined = (raw_track.raw_title + " " + (raw_track.raw_channel or "") + " " + (album or "")).lower()
        if "hustle" in raw_combined or "mtv hustle" in raw_combined or "gully gang" in raw_combined:
            catalog_type = "reality_show_hustle"
        elif "coke studio" in raw_combined or "unplugged" in raw_combined or "tiny desk" in raw_combined:
            catalog_type = "live_studio"
        elif album or "ost" in raw_combined or "movie" in raw_combined or "film" in raw_combined or (actors_featured and len(actors_featured) > 0):
            catalog_type = "bollywood"
        else:
            catalog_type = "indie_pop"

    image_url = saavn_data.get("image_url") if saavn_data else None
    if image_url:
        cache_track_artwork(raw_track.youtube_video_id, image_url)

    enriched = EnrichedTrack(
        youtube_video_id=raw_track.youtube_video_id,
        clean_title=clean_title,
        youtube_url=raw_track.source_url,
        primary_artist=primary_artist,
        composer=composer,
        release_year=release_year,
        era_decade=era_decade,
        language=language,
        genre=genre,
        sub_genres=sub_genres,
        moods=moods,
        actors_featured=actors_featured,
        album=album,
        lyricist=lyricist,
        track_type=track_type,
        image_url=image_url,
        tag_weights=tag_weights,
        catalog_type=catalog_type,
        duration_seconds=(
            (raw_track.raw_duration if (raw_track.raw_duration and raw_track.raw_duration > 0) else None)
            or (saavn_data.get("duration_seconds") if saavn_data else None)
            or (web_data.get("duration_seconds") if "web_data" in locals() and web_data else None)
            or 180
        ),
        field_provenance=provenance_map,
        review_queue_items=review_queue_items,
    )

    logger.info(
        "Completed multi-source enrichment for track: %s (clean_title=%r, artist=%r, album=%r, genre=%r, sub_genres=%r)",
        raw_track.youtube_video_id,
        enriched.clean_title,
        enriched.primary_artist,
        enriched.album,
        enriched.genre,
        enriched.sub_genres,
    )
    return enriched



from concurrent.futures import ThreadPoolExecutor, as_completed

def enrich_tracks(
    raw_tracks: list[RawTrack],
    on_track_start: Callable[[int, int, RawTrack], None] | None = None,
    on_track_enriched: Callable[[int, int, RawTrack, EnrichedTrack], None] | None = None,
) -> list[EnrichedTrack]:
    """Enrich a batch of raw YouTube tracks in parallel while preserving input order.

    Respects `config.METADATA_ENRICHMENT_BATCH_SIZE` for controlled batching
    and progress reporting. Uses ThreadPoolExecutor to enrich tracks concurrently.
    Avoids duplicate OpenAI calls when raw_tracks contains duplicate video IDs.

    Args:
        raw_tracks: List of RawTrack objects to enrich.
        on_track_start: Optional callback(current_index, total, raw_track) called before processing.
        on_track_enriched: Optional callback(current_index, total, raw_track, enriched_track)
            called after each track completes enrichment.

    Returns:
        List of EnrichedTrack objects in the exact input order. Returns [] if empty.

    Raises:
        ValueError: If any input track is invalid or LLM output is malformed.
        openai.OpenAIError: If an OpenAI API call fails.
    """
    if not raw_tracks:
        logger.info("enrich_tracks called with empty track list. Returning empty list.")
        return []

    for index, track in enumerate(raw_tracks):
        if not isinstance(track, RawTrack):
            raise ValueError(f"raw_tracks[{index}] must be a RawTrack instance, got {type(track).__name__}")

    batch_size = getattr(config, "METADATA_ENRICHMENT_BATCH_SIZE", 20)
    if not isinstance(batch_size, int) or batch_size <= 0:
        batch_size = 20

    total_tracks = len(raw_tracks)
    logger.info("Starting parallel batch enrichment for %d track(s) with batch size %d.", total_tracks, batch_size)

    enriched_results: list[EnrichedTrack] = [None] * total_tracks  # type: ignore
    enriched_cache: dict[str, EnrichedTrack] = {}

    max_workers = min(10, max(1, batch_size))

    for start_idx in range(0, total_tracks, batch_size):
        end_idx = min(start_idx + batch_size, total_tracks)
        batch = raw_tracks[start_idx:end_idx]
        batch_num = (start_idx // batch_size) + 1
        total_batches = (total_tracks + batch_size - 1) // batch_size

        logger.info(
            "Processing enrichment batch %d/%d (tracks %d-%d of %d)...",
            batch_num,
            total_batches,
            start_idx + 1,
            end_idx,
            total_tracks,
        )

        # Notify start callbacks for tracks in batch
        for idx_in_batch, track in enumerate(batch):
            track_idx = start_idx + idx_in_batch + 1
            if on_track_start:
                try:
                    on_track_start(track_idx, total_tracks, track)
                except Exception as cb_err:
                    logger.warning("on_track_start callback failed for track %s: %s", track.youtube_video_id, cb_err)

        # Prepare tasks for executor
        futures_to_track: dict[Any, tuple[int, RawTrack]] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for idx_in_batch, track in enumerate(batch):
                track_idx = start_idx + idx_in_batch + 1
                vid = track.youtube_video_id

                if vid in enriched_cache:
                    logger.info("Reusing cached enrichment result for duplicate video ID: %s", vid)
                    cached = enriched_cache[vid]
                    if cached.youtube_url != track.source_url or cached.duration_seconds != track.raw_duration:
                        item = EnrichedTrack(
                            youtube_video_id=vid,
                            clean_title=cached.clean_title,
                            youtube_url=track.source_url,
                            primary_artist=cached.primary_artist,
                            composer=cached.composer,
                            release_year=cached.release_year,
                            era_decade=cached.era_decade,
                            language=cached.language,
                            genre=cached.genre,
                            moods=list(cached.moods),
                            actors_featured=list(cached.actors_featured),
                            duration_seconds=track.raw_duration,
                        )
                    else:
                        item = cached
                    enriched_results[track_idx - 1] = item
                    if on_track_enriched:
                        try:
                            on_track_enriched(track_idx, total_tracks, track, item)
                        except Exception as cb_err:
                            logger.warning("on_track_enriched callback failed for cached track %s: %s", vid, cb_err)
                else:
                    future = executor.submit(enrich_track, track)
                    futures_to_track[future] = (track_idx, track)

            # Gather parallel futures as they complete
            for future in as_completed(futures_to_track):
                track_idx, track = futures_to_track[future]
                vid = track.youtube_video_id
                try:
                    enriched_track = future.result()
                except Exception as error:
                    logger.error(
                        "Enrichment failed for track %s (position %d): %s",
                        vid,
                        track.position,
                        error,
                    )
                    raise

                enriched_cache[vid] = enriched_track
                enriched_results[track_idx - 1] = enriched_track
                if on_track_enriched:
                    try:
                        on_track_enriched(track_idx, total_tracks, track, enriched_track)
                    except Exception as cb_err:
                        logger.warning("on_track_enriched callback failed for track %s: %s", vid, cb_err)

    logger.info("Successfully enriched all %d track(s).", len(enriched_results))
    return enriched_results
