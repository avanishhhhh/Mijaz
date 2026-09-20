"""
intelligence/ask_pmis.py

Core orchestration layer for Ask PMIS in the Personal Music Intelligence System (PMIS 2.0).

This module acts as the capability router and intent interpreter for natural-language
interactions across PMIS. It connects user questions and UI contexts to existing PMIS
specialist modules (library_analytics, playlist_analytics, query_parser, retrieval,
ranking, recommender, music_dna, playlist_creator, smart_queue).

Architectural rules:
    - NO raw SQL execution or direct sqlite connection management.
    - NO duplicate retrieval, ranking, recommendation, or analytics engines.
    - NO Streamlit UI code.
    - Grounded & Deterministic-First: Factual questions use deterministic analytics modules directly.
    - Action Safety: All proposed AI actions use a strict typed allowlist; mutating actions require explicit confirmation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Final

import analytics.library_analytics as library_analytics
import analytics.playlist_analytics as playlist_analytics
import database.repositories as repositories
from logger import get_logger

logger = get_logger(__name__)

# Strict allowlist of safe UI actions
ALLOWED_ACTION_TYPES: Final[set[str]] = {
    "open_artist",
    "open_playlist",
    "show_tracks",
    "filter_library",
    "start_discovery",
    "open_playlist_studio",
    "build_smart_queue",
    "save_playlist",
    "delete_playlist",
    "modify_playlist",
    "open_sync",
    "review_changes",
}

MUTATING_ACTION_TYPES: Final[set[str]] = {
    "save_playlist",
    "delete_playlist",
    "modify_playlist",
}


class IntentType(str, Enum):
    """Supported intent taxonomy for PMIS natural language router."""

    LIBRARY_ANALYTICS = "library_analytics"
    PLAYLIST_ANALYTICS = "playlist_analytics"
    ARTIST_ANALYTICS = "artist_analytics"
    GENRE_ANALYTICS = "genre_analytics"
    DISCOVERY = "discovery"
    DISCOVERY_REFINEMENT = "discovery_refinement"
    MUSIC_DNA = "music_dna"
    TASTE_INSIGHT = "taste_insight"
    PLAYLIST_CREATION = "playlist_creation"
    PLAYLIST_REFINEMENT = "playlist_refinement"
    SMART_QUEUE = "smart_queue"
    NAVIGATION = "navigation"
    YOUTUBE_SYNC = "youtube_sync"
    GENERAL_MUSIC_CHAT = "general_music_chat"
    UNKNOWN = "unknown"


@dataclass
class AskPMISContext:
    """Structured representation of active UI context passed with every AI request."""

    screen: str = "home"
    playlist_id: int | None = None
    artist: str | None = None
    genre: str | None = None
    current_track_ids: list[int] = field(default_factory=list)
    current_discovery_query: str | None = None
    conversation_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return plain dictionary representation of active context."""
        return {
            "screen": self.screen,
            "playlist_id": self.playlist_id,
            "artist": self.artist,
            "genre": self.genre,
            "current_track_ids": list(self.current_track_ids),
            "current_discovery_query": self.current_discovery_query,
            "conversation_id": self.conversation_id,
        }


@dataclass
class AIAction:
    """Typed representation of a suggested user interface action produced by Ask PMIS.

    Attributes:
        action_type: Validated action type string from ALLOWED_ACTION_TYPES.
        label: Human-readable button label for UI.
        payload: Parameters passed to target view or component.
        requires_confirmation: True if action mutates persistent database state.
    """

    action_type: str
    label: str
    payload: dict[str, Any] = field(default_factory=dict)
    requires_confirmation: bool = False

    def __post_init__(self) -> None:
        clean_type = self.action_type.strip().lower()
        if clean_type not in ALLOWED_ACTION_TYPES:
            raise ValueError(
                f"Invalid action_type '{self.action_type}'. Must be one of {sorted(ALLOWED_ACTION_TYPES)}"
            )
        self.action_type = clean_type
        if self.action_type in MUTATING_ACTION_TYPES:
            self.requires_confirmation = True

    def to_dict(self) -> dict[str, Any]:
        """Return plain dictionary representation of this action."""
        return {
            "action_type": self.action_type,
            "label": self.label,
            "payload": dict(self.payload),
            "requires_confirmation": self.requires_confirmation,
        }


@dataclass
class AskPMISRequest:
    """Typed request container for Ask PMIS operations."""

    question: str
    context: AskPMISContext = field(default_factory=AskPMISContext)
    conversation_id: str | None = None

    def __post_init__(self) -> None:
        if not self.question or not self.question.strip():
            raise ValueError("AskPMISRequest 'question' cannot be empty or whitespace.")
        self.question = self.question.strip()


@dataclass
class AskPMISResponse:
    """Typed response container for Ask PMIS operations.

    Attributes:
        answer: Concise, grounded natural-language response.
        intent: Classified IntentType.
        confidence: Interpretation confidence score (0.0 to 1.0).
        evidence: Dictionary of deterministic facts/metrics supporting answer.
        actions: Structured list of actionable UI buttons.
        follow_up_suggestions: Suggested next queries.
        result_track_ids: Internal track IDs associated with answer, if any.
        result_playlist_ids: Internal playlist IDs associated with answer, if any.
        result_artist_names: Primary artist names referenced, if any.
        result_genres: Genre strings referenced, if any.
    """

    answer: str
    intent: IntentType
    confidence: float = 1.0
    evidence: dict[str, Any] = field(default_factory=dict)
    actions: list[AIAction] = field(default_factory=list)
    follow_up_suggestions: list[str] = field(default_factory=list)
    result_track_ids: list[int] = field(default_factory=list)
    result_playlist_ids: list[int] = field(default_factory=list)
    result_artist_names: list[str] = field(default_factory=list)
    result_genres: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return plain dictionary representation of this response."""
        return {
            "answer": self.answer,
            "intent": self.intent.value if isinstance(self.intent, IntentType) else str(self.intent),
            "confidence": self.confidence,
            "evidence": dict(self.evidence),
            "actions": [a.to_dict() for a in self.actions],
            "follow_up_suggestions": list(self.follow_up_suggestions),
            "result_track_ids": list(self.result_track_ids),
            "result_playlist_ids": list(self.result_playlist_ids),
            "result_artist_names": list(self.result_artist_names),
            "result_genres": list(self.result_genres),
        }


def _format_total_duration(total_seconds: int) -> str:
    """Format duration in seconds into human readable string."""
    if total_seconds <= 0:
        return "0m"
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class AskPMISRouter:
    """Capability router and deterministic question answering engine for PMIS."""

    @staticmethod
    def classify_intent(request: AskPMISRequest) -> IntentType:
        """Classify user question intent deterministically or contextually."""
        q = request.question.lower()

        # Factual library analytics patterns
        if any(
            p in q
            for p in [
                "how many songs",
                "how many tracks",
                "how many playlists",
                "total songs",
                "total tracks",
                "total playlists",
                "how much music",
                "which artist dominates",
                "top artist",
                "most common artist",
                "artist dominates",
                "which genre dominates",
                "top genre",
                "most common genre",
                "genre dominates",
                "which language dominates",
                "top language",
                "most common language",
                "language dominates",
                "which decade dominates",
                "which era dominates",
                "top era",
                "most common era",
                "era dominates",
                "what mood dominates",
                "what's my most common mood",
                "most common mood",
                "top mood",
                "mood dominates",
                "total duration",
                "library duration",
                "library stats",
                "library statistics",
            ]
        ):
            return IntentType.LIBRARY_ANALYTICS

        # YouTube Sync patterns
        if any(p in q for p in ["sync", "synced", "out of sync", "youtube sync", "align"]):
            return IntentType.YOUTUBE_SYNC

        # Playlist-scoped analytics patterns
        if "this playlist" in q or (
            request.context.screen == "playlist_detail"
            and request.context.playlist_id is not None
            and not any(lib_word in q for lib_word in ["my library", "entire library", "all songs", "in library"])
        ):
            return IntentType.PLAYLIST_ANALYTICS

        # Music DNA patterns
        if any(p in q for p in ["music dna", "musical worlds", "taste profile", "my taste"]):
            return IntentType.MUSIC_DNA

        # Playlist Creation / Copilot
        if any(p in q for p in ["create playlist", "make playlist", "generate playlist"]):
            return IntentType.PLAYLIST_CREATION

        # Smart Queue
        if any(p in q for p in ["queue", "listening session", "play next"]):
            return IntentType.SMART_QUEUE

        # Default fallback to discovery or general chat
        if any(p in q for p in ["find", "search", "show me", "songs for", "music for", "give me"]):
            return IntentType.DISCOVERY

        return IntentType.GENERAL_MUSIC_CHAT

    @classmethod
    def process_request(cls, request: AskPMISRequest) -> AskPMISResponse:
        """Route request to appropriate specialist module and return structured response."""
        intent = cls.classify_intent(request)
        logger.info("AskPMIS request question='%s', intent=%s", request.question, intent.value)

        if intent == IntentType.LIBRARY_ANALYTICS:
            return cls._handle_library_analytics(request)

        if intent == IntentType.PLAYLIST_ANALYTICS:
            return cls._handle_playlist_analytics(request)

        if intent == IntentType.YOUTUBE_SYNC:
            return cls._handle_youtube_sync(request)

        # Basic fallback for other intents in Checkpoint 1
        return cls._handle_generic_response(request, intent)

    @classmethod
    def _handle_youtube_sync(cls, request: AskPMISRequest) -> AskPMISResponse:
        """Handle YouTube sync status queries using real persisted/live sync state without mutating YouTube."""
        import integrations.youtube_sync as youtube_sync

        target_playlist_id = request.context.playlist_id
        playlists = repositories.list_playlists()

        # If playlist_id not in context, try matching playlist name in question
        if target_playlist_id is None:
            q = request.question.lower()
            for p in playlists:
                if p.playlist_name.lower() in q:
                    target_playlist_id = p.playlist_id
                    break

        if target_playlist_id is not None:
            target_playlist = repositories.get_playlist_by_id(target_playlist_id)
            p_name = target_playlist.playlist_name if target_playlist else f"Playlist #{target_playlist_id}"

            # Query real sync state
            stored_sync = repositories.get_sync_state(target_playlist_id)
            mapping = repositories.get_youtube_playlist_mapping(target_playlist_id)

            if not mapping:
                answer = f"{p_name} has not been exported to YouTube yet."
                actions = [
                    AIAction(action_type="open_sync", label="Export / Sync Page", payload={"pmis_playlist_id": target_playlist_id})
                ]
            elif stored_sync and stored_sync.get("last_sync_status") == "SYNCED":
                last_time = stored_sync.get("last_synced_at") or "recently"
                answer = f"{p_name} is synced with YouTube. Last synchronized {last_time}."
                actions = [
                    AIAction(action_type="open_sync", label="View Sync Status", payload={"pmis_playlist_id": target_playlist_id})
                ]
            else:
                answer = f"{p_name} has changes that need review before syncing with YouTube."
                actions = [
                    AIAction(action_type="review_changes", label="Review Changes", payload={"pmis_playlist_id": target_playlist_id})
                ]

            return AskPMISResponse(
                answer=answer,
                intent=IntentType.YOUTUBE_SYNC,
                confidence=1.0,
                evidence={"pmis_playlist_id": target_playlist_id, "mapping": mapping},
                actions=actions,
                follow_up_suggestions=[
                    "Is my entire library synced?",
                    "Which playlists need review?",
                ],
            )

        # Overview sync query across all playlists
        mappings = repositories.get_all_youtube_playlist_mappings()
        sync_states = repositories.get_all_sync_states()

        total_playlists = len(playlists)
        mapped_count = len(mappings)
        synced_count = sum(1 for s in sync_states.values() if s.get("last_sync_status") == "SYNCED")
        pending_count = mapped_count - synced_count

        answer = f"You have {total_playlists} playlists in PMIS ({mapped_count} connected to YouTube). {synced_count} are synced, and {pending_count} need review."
        return AskPMISResponse(
            answer=answer,
            intent=IntentType.YOUTUBE_SYNC,
            confidence=1.0,
            evidence={
                "total_playlists": total_playlists,
                "mapped_count": mapped_count,
                "synced_count": synced_count,
            },
            actions=[
                AIAction(action_type="open_sync", label="Open YouTube Sync", payload={})
            ],
            follow_up_suggestions=[
                "Check sync status for a specific playlist",
            ],
        )


    @classmethod
    def _handle_library_analytics(cls, request: AskPMISRequest) -> AskPMISResponse:
        """Handle global library analytics questions deterministically without calling LLM."""
        q = request.question.lower()
        analytics_result = library_analytics.analyze_library()
        playlist_count = repositories.count_playlists()

        # 1. Track Count
        if "how many songs" in q or "how many tracks" in q or "total songs" in q or "total tracks" in q or "how much music" in q:
            dur_str = _format_total_duration(analytics_result.total_duration_seconds)
            answer = f"You have {analytics_result.total_tracks} tracks in your library."
            if dur_str != "0m":
                answer += f" Total duration: {dur_str}."
            return AskPMISResponse(
                answer=answer,
                intent=IntentType.LIBRARY_ANALYTICS,
                confidence=1.0,
                evidence={
                    "total_tracks": analytics_result.total_tracks,
                    "total_playlists": playlist_count,
                    "formatted_duration": dur_str,
                },
                actions=[
                    AIAction(action_type="show_tracks", label="View All Songs", payload={"view": "all_songs"}),
                ],
                follow_up_suggestions=[
                    "Which artist dominates my library?",
                    "Which genre dominates my library?",
                    "How many playlists do I have?",
                ],
                result_track_ids=[],
            )

        # 2. Playlist Count
        if "how many playlists" in q or "total playlists" in q:
            answer = f"You have {playlist_count} playlists in your library."
            return AskPMISResponse(
                answer=answer,
                intent=IntentType.LIBRARY_ANALYTICS,
                confidence=1.0,
                evidence={"playlist_count": playlist_count},
                actions=[
                    AIAction(action_type="open_playlist", label="View Playlists", payload={"view": "playlists"}),
                ],
                follow_up_suggestions=[
                    "How many songs do I have?",
                    "Which artist dominates my library?",
                ],
            )

        # 3. Dominant Artist / Artist dominates
        if "artist" in q:
            top_artist = analytics_result.most_common_artist
            if top_artist and top_artist in analytics_result.artist_track_counts:
                count = analytics_result.artist_track_counts[top_artist]
                answer = f"{top_artist} is your most represented artist in the library with {count} tracks."
                actions = [
                    AIAction(action_type="open_artist", label=f"Explore {top_artist}", payload={"artist": top_artist}),
                    AIAction(action_type="open_playlist_studio", label=f"Create {top_artist} Playlist", payload={"seed_artist": top_artist}),
                ]
                return AskPMISResponse(
                    answer=answer,
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_artist": top_artist, "track_count": count},
                    actions=actions,
                    result_artist_names=[top_artist],
                    follow_up_suggestions=[
                        "Which genre dominates my library?",
                        "Which language dominates my library?",
                    ],
                )
            else:
                return AskPMISResponse(
                    answer="There is currently no artist metadata available in your library.",
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_artist": None},
                )

        # 4. Dominant Genre / Genre dominates
        if "genre" in q:
            top_genre = analytics_result.most_common_genre
            if top_genre and top_genre in analytics_result.genre_distribution:
                count = analytics_result.genre_distribution[top_genre]
                answer = f"Your dominant genre is {top_genre} with {count} tracks in your library."
                return AskPMISResponse(
                    answer=answer,
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_genre": top_genre, "track_count": count},
                    actions=[
                        AIAction(action_type="filter_library", label=f"Filter {top_genre}", payload={"genre": top_genre}),
                    ],
                    result_genres=[top_genre],
                    follow_up_suggestions=[
                        "Which language dominates my library?",
                        "Which era dominates my library?",
                    ],
                )
            else:
                return AskPMISResponse(
                    answer="There is currently no genre metadata available in your library.",
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_genre": None},
                )

        # 5. Dominant Language / Language dominates
        if "language" in q:
            top_lang = analytics_result.most_common_language
            if top_lang and top_lang in analytics_result.language_distribution:
                count = analytics_result.language_distribution[top_lang]
                answer = f"Your dominant language is {top_lang} with {count} tracks."
                return AskPMISResponse(
                    answer=answer,
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_language": top_lang, "track_count": count},
                    actions=[
                        AIAction(action_type="filter_library", label=f"Filter {top_lang}", payload={"language": top_lang}),
                    ],
                    follow_up_suggestions=[
                        "Which genre dominates my library?",
                        "Which era dominates my library?",
                    ],
                )
            else:
                return AskPMISResponse(
                    answer="There is currently no language metadata available in your library.",
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_language": None},
                )

        # 6. Dominant Era / Decade
        if "era" in q or "decade" in q:
            top_era = analytics_result.most_common_era
            if top_era and top_era in analytics_result.era_distribution:
                count = analytics_result.era_distribution[top_era]
                answer = f"Your dominant era is the {top_era} with {count} tracks."
                return AskPMISResponse(
                    answer=answer,
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_era": top_era, "track_count": count},
                    actions=[
                        AIAction(action_type="filter_library", label=f"Filter {top_era}", payload={"era": top_era}),
                    ],
                    follow_up_suggestions=[
                        "Which artist dominates my library?",
                        "What's my most common mood?",
                    ],
                )
            else:
                return AskPMISResponse(
                    answer="There is currently no era/decade metadata available in your library.",
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_era": None},
                )

        # 7. Dominant Mood
        if "mood" in q:
            top_mood = analytics_result.most_common_mood
            if top_mood and top_mood in analytics_result.mood_distribution:
                count = analytics_result.mood_distribution[top_mood]
                answer = f"Your most common mood is {top_mood} with {count} tracks."
                return AskPMISResponse(
                    answer=answer,
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_mood": top_mood, "track_count": count},
                    actions=[
                        AIAction(action_type="filter_library", label=f"Filter {top_mood}", payload={"mood": top_mood}),
                    ],
                    follow_up_suggestions=[
                        "Which artist dominates my library?",
                        "Which genre dominates my library?",
                    ],
                )
            else:
                return AskPMISResponse(
                    answer="There is currently no mood metadata available in your library.",
                    intent=IntentType.LIBRARY_ANALYTICS,
                    confidence=1.0,
                    evidence={"top_mood": None},
                )

        # Default library summary
        answer = f"Your library contains {analytics_result.total_tracks} tracks across {playlist_count} playlists."
        if analytics_result.most_common_artist:
            answer += f" Top artist: {analytics_result.most_common_artist}."
        if analytics_result.most_common_genre:
            answer += f" Top genre: {analytics_result.most_common_genre}."

        return AskPMISResponse(
            answer=answer,
            intent=IntentType.LIBRARY_ANALYTICS,
            confidence=1.0,
            evidence={
                "total_tracks": analytics_result.total_tracks,
                "playlist_count": playlist_count,
                "top_artist": analytics_result.most_common_artist,
                "top_genre": analytics_result.most_common_genre,
            },
            follow_up_suggestions=[
                "Which artist dominates my library?",
                "Which genre dominates my library?",
                "How many playlists do I have?",
            ],
        )

    @classmethod
    def _handle_playlist_analytics(cls, request: AskPMISRequest) -> AskPMISResponse:
        """Handle playlist-scoped analytics questions using Phase 3 playlist_analytics."""
        playlist_id = request.context.playlist_id
        if playlist_id is None:
            return AskPMISResponse(
                answer="No active playlist context was selected.",
                intent=IntentType.PLAYLIST_ANALYTICS,
                confidence=0.5,
            )

        p_result = playlist_analytics.analyze_playlist(playlist_id)
        if p_result is None:
            return AskPMISResponse(
                answer=f"Playlist {playlist_id} could not be found.",
                intent=IntentType.PLAYLIST_ANALYTICS,
                confidence=0.5,
            )

        q = request.question.lower()
        if "how many" in q or "track count" in q or "songs" in q:
            answer = f"Playlist '{p_result.playlist_name}' has {p_result.total_tracks} tracks ({p_result.formatted_duration})."
        elif "artist" in q and p_result.top_artist:
            answer = f"The dominant artist in '{p_result.playlist_name}' is {p_result.top_artist}."
        elif "genre" in q and p_result.top_genre:
            answer = f"The dominant genre in '{p_result.playlist_name}' is {p_result.top_genre}."
        else:
            answer = f"Playlist '{p_result.playlist_name}' contains {p_result.total_tracks} tracks across {p_result.unique_artists} artists."

        return AskPMISResponse(
            answer=answer,
            intent=IntentType.PLAYLIST_ANALYTICS,
            confidence=1.0,
            evidence=p_result.to_dict(),
            actions=[
                AIAction(action_type="open_playlist", label=f"Open '{p_result.playlist_name}'", payload={"playlist_id": playlist_id}),
            ],
            result_playlist_ids=[playlist_id],
        )

    @classmethod
    def _handle_generic_response(cls, request: AskPMISRequest, intent: IntentType) -> AskPMISResponse:
        """Fallback response handler for intent routing in Checkpoint 1."""
        return AskPMISResponse(
            answer=f"I understood your request ('{request.question}'). Routing to {intent.value}.",
            intent=intent,
            confidence=0.8,
            evidence={"screen_context": request.context.screen},
            follow_up_suggestions=[
                "Which artist dominates my library?",
                "How many songs do I have?",
                "What is my most common genre?",
            ],
        )


def ask_pmis(question: str, context: AskPMISContext | dict[str, Any] | None = None) -> AskPMISResponse:
    """Public helper function for asking PMIS a question.

    Args:
        question: Natural language question or query.
        context: Optional active AskPMISContext object or dict.

    Returns:
        Structured AskPMISResponse container.
    """
    if isinstance(context, dict):
        ctx = AskPMISContext(
            screen=context.get("screen", "home"),
            playlist_id=context.get("playlist_id"),
            artist=context.get("artist"),
            genre=context.get("genre"),
            current_track_ids=context.get("current_track_ids", []),
            current_discovery_query=context.get("current_discovery_query"),
            conversation_id=context.get("conversation_id"),
        )
    elif isinstance(context, AskPMISContext):
        ctx = context
    else:
        ctx = AskPMISContext()

    req = AskPMISRequest(question=question, context=ctx)
    return AskPMISRouter.process_request(req)
