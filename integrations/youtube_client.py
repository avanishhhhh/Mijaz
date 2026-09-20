"""
integrations/youtube_client.py

Centralized YouTube Data API integration layer for the Personal Music
Intelligence System (PMIS).

All PMIS modules that need playlist or video metadata from YouTube should
go through this module rather than talking to the Google API client
library directly. This guarantees a single, consistently authenticated
client, consistent pagination/batching behavior, and a single place where
YouTube-specific exception handling and OAuth token lifecycle management
live.

This module owns ONLY the YouTube Data API integration mechanics. It does
not know about SQLite, OpenAI, ChromaDB, or any PMIS domain concepts. It
does not decide how a fetched playlist becomes a `Track`/`Playlist` row,
how metadata is enriched, or how ingestion is orchestrated; those
decisions belong to `pipeline/fetcher.py` and the rest of the ingestion
pipeline.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterator

import google_auth_httplib2
import httplib2
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
import wsgiref.simple_server
from google_auth_oauthlib.flow import InstalledAppFlow, _RedirectWSGIApp, _WSGIRequestHandler
from googleapiclient.discovery import Resource, build
from googleapiclient.errors import HttpError

import config
from logger import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Connection State Models
# ---------------------------------------------------------------------------


class YouTubeConnectionState(str, Enum):
    """Explicit connection states for YouTube API integration."""

    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class YouTubeConnectionStatus:
    """Structured status representation of YouTube connection and account state."""

    state: YouTubeConnectionState
    account_name: str | None = None
    account_channel_id: str | None = None
    message: str | None = None


# ---------------------------------------------------------------------------
# Hard API constraints
# ---------------------------------------------------------------------------
# This is a limit imposed by the YouTube Data API's `videos.list` endpoint
# itself (the `id` parameter accepts at most 50 comma-separated IDs per
# request). It is not a tunable PMIS setting, so it is not duplicated into
# config.py; config.YOUTUBE_API_MAX_RESULTS_PER_PAGE governs pagination
# page size, which is a distinct concept.
_MAX_VIDEO_IDS_PER_REQUEST: int = 50

# Number of automatic retries the Google API client library applies to a
# single request for transient (5xx / rate limit / connection) failures.
# Reuses the existing PMIS ingestion retry setting rather than introducing
# a second, YouTube-specific retry constant.
_API_NUM_RETRIES: int = config.INGESTION_RETRY_COUNT


# ---------------------------------------------------------------------------
# Clean, typed return shapes
# ---------------------------------------------------------------------------
# These dataclasses deliberately do NOT reuse database.models.Track /
# database.models.Playlist: this module has no dependency on the database
# layer. Converting these into persisted PMIS models is the responsibility
# of the ingestion pipeline (pipeline/fetcher.py), not this integration
# layer. Timestamps are returned as the raw ISO-8601 strings supplied by
# the YouTube API rather than parsed `datetime` objects, since interpreting
# them is a pipeline concern, not an API-mechanics concern.


@dataclass(frozen=True)
class PlaylistMetadata:
    """Clean representation of a YouTube playlist's metadata."""

    youtube_playlist_id: str
    title: str
    description: str | None
    channel_title: str | None
    item_count: int | None
    published_at: str | None


@dataclass(frozen=True)
class PlaylistItem:
    """Clean representation of a single item (video) within a playlist.

    `position` preserves the item's zero-based ordering within the
    playlist, as reported by the YouTube Data API.
    """

    youtube_video_id: str
    title: str
    description: str | None
    channel_title: str | None
    position: int
    published_at: str | None


@dataclass(frozen=True)
class VideoDetails:
    """Clean representation of a YouTube video's metadata."""

    youtube_video_id: str
    title: str
    description: str | None
    channel_title: str | None
    duration: str | None
    published_at: str | None
    view_count: int | None


# ---------------------------------------------------------------------------
# Input validation helpers
# ---------------------------------------------------------------------------


def _require_non_empty(value: str, name: str) -> None:
    if value is None or value.strip() == "":
        raise ValueError(f"{name} must not be empty")


def _require_non_empty_list(values: list[str], name: str) -> None:
    if not values:
        raise ValueError(f"{name} must not be empty")


# ---------------------------------------------------------------------------
# OAuth credential lifecycle
# ---------------------------------------------------------------------------


def _build_client_config() -> dict[str, Any]:
    """Build the OAuth client config for an installed/local application.

    Reads the client ID/secret through the existing config accessors
    (`config.get_youtube_client_id`, `config.get_youtube_client_secret`)
    rather than reading environment variables directly.
    """
    return {
        "installed": {
            "client_id": config.get_youtube_client_id(),
            "client_secret": config.get_youtube_client_secret(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }


def _load_stored_credentials() -> Credentials | None:
    """Load previously persisted OAuth credentials, if any exist on disk.

    Returns `None` if no token file exists yet, or if the stored token is
    malformed and cannot be parsed. A malformed token is treated the same
    as "no token" rather than raising, so a corrupted token file never
    blocks re-authorization.
    """
    token_path = config.YOUTUBE_TOKEN_STORAGE_PATH

    if not token_path.exists():
        return None

    try:
        return Credentials.from_authorized_user_file(
            str(token_path), scopes=config.YOUTUBE_OAUTH_SCOPES
        )
    except (ValueError, OSError, json.JSONDecodeError):
        logger.warning(
            "Stored YouTube OAuth token at %s could not be read; a new "
            "authorization will be requested.",
            token_path,
        )
        return None


def _save_credentials(credentials: Credentials) -> None:
    """Persist OAuth credentials to `config.YOUTUBE_TOKEN_STORAGE_PATH`.

    Creates the parent directory if it does not already exist. Never logs
    the token contents themselves.
    """
    token_path: Path = config.YOUTUBE_TOKEN_STORAGE_PATH
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    logger.info("YouTube OAuth token saved to %s", token_path)


def _open_in_browser(url: str) -> None:
    """Reliably open a URL in the user's default browser on Windows."""
    import subprocess
    import webbrowser

    # Method 1: os.startfile (Windows native shell association)
    if hasattr(os, "startfile"):
        try:
            os.startfile(url)
            return
        except Exception as err:
            logger.debug("os.startfile failed: %s", err)

    # Method 2: Windows cmd start
    try:
        subprocess.Popen(["cmd", "/c", "start", "", url], shell=True)
        return
    except Exception as err:
        logger.debug("subprocess start failed: %s", err)

    # Method 3: Python webbrowser module fallback
    try:
        webbrowser.open(url, new=1, autoraise=True)
    except Exception as err:
        logger.debug("webbrowser.open failed: %s", err)


_oauth_lock = threading.Lock()
_oauth_server: Any = None
_oauth_thread: threading.Thread | None = None
_oauth_auth_url: str | None = None


def start_oauth_server() -> str:
    """Start local OAuth redirect server in a background thread and return authorization URL."""
    global _oauth_server, _oauth_thread, _oauth_auth_url

    from dotenv import load_dotenv
    load_dotenv(override=True)

    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret or "YOUR_REAL" in client_id or "YOUR_REAL" in client_secret:
        raise RuntimeError(
            "YouTube OAuth credentials are not configured in your .env file.\n"
            "Please ensure YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET are set in .env."
        )

    with _oauth_lock:
        if _oauth_auth_url and _oauth_thread and _oauth_thread.is_alive():
            return _oauth_auth_url

        flow = InstalledAppFlow.from_client_config(
            _build_client_config(), scopes=config.YOUTUBE_OAUTH_SCOPES
        )

        wsgi_app = _RedirectWSGIApp(
            "PMIS: YouTube authorization completed successfully! You can now close this tab and return to PMIS."
        )
        wsgiref.simple_server.WSGIServer.allow_reuse_address = False
        local_server = wsgiref.simple_server.make_server(
            "localhost", 0, wsgi_app, handler_class=_WSGIRequestHandler
        )
        _oauth_server = local_server

        flow.redirect_uri = f"http://localhost:{local_server.server_port}/"
        auth_url, _ = flow.authorization_url(prompt="consent", access_type="offline")
        _oauth_auth_url = auth_url
        logger.info("Started background OAuth server on port %d with URL: %s", local_server.server_port, auth_url)

        _open_in_browser(auth_url)

        def _worker():
            global _oauth_server, _oauth_auth_url
            try:
                local_server.timeout = 300
                local_server.handle_request()
                last_uri = getattr(wsgi_app, "last_request_uri", None)
                if last_uri:
                    authorization_response = last_uri.replace("http://", "https://")
                    flow.fetch_token(authorization_response=authorization_response)
                    _save_credentials(flow.credentials)
                    logger.info("YouTube OAuth authorization completed successfully in background worker.")
            except Exception as err:
                logger.exception("OAuth background worker error: %s", err)
            finally:
                try:
                    local_server.server_close()
                except Exception:
                    pass
                with _oauth_lock:
                    _oauth_server = None
                    _oauth_auth_url = None

        thread = threading.Thread(target=_worker, daemon=True)
        _oauth_thread = thread
        thread.start()

        return auth_url


def _run_oauth_flow() -> Credentials:
    """Run the interactive OAuth authorization flow for an installed app.

    Opens a local server on localhost to receive the OAuth redirect,
    reliably launches the user's default browser on Windows, and applies
    a 3-minute timeout to avoid infinite blocking.
    """
    import wsgiref.simple_server
    from google_auth_oauthlib.flow import _RedirectWSGIApp, _WSGIRequestHandler

    logger.info("Starting YouTube OAuth authorization flow.")
    flow = InstalledAppFlow.from_client_config(
        _build_client_config(), scopes=config.YOUTUBE_OAUTH_SCOPES
    )

    wsgi_app = _RedirectWSGIApp(
        "PMIS: YouTube authorization completed successfully! You can now close this tab and return to PMIS."
    )
    wsgiref.simple_server.WSGIServer.allow_reuse_address = False
    local_server = wsgiref.simple_server.make_server(
        "localhost", 0, wsgi_app, handler_class=_WSGIRequestHandler
    )

    try:
        flow.redirect_uri = f"http://localhost:{local_server.server_port}/"
        auth_url, _ = flow.authorization_url(prompt="consent", access_type="offline")
        logger.info("Generated YouTube OAuth URL: %s", auth_url)

        _open_in_browser(auth_url)

        # Apply a 3-minute timeout so Streamlit never hangs indefinitely
        local_server.timeout = 180
        local_server.handle_request()

        last_uri = getattr(wsgi_app, "last_request_uri", None)
        if not last_uri:
            raise TimeoutError(
                "Timed out waiting for authorization in the browser (3-minute limit). "
                "Please click Authorize again and complete the sign-in in your browser."
            )

        authorization_response = last_uri.replace("http://", "https://")
        flow.fetch_token(authorization_response=authorization_response)
        logger.info("YouTube OAuth authorization completed successfully.")
        return flow.credentials
    finally:
        local_server.server_close()


def _get_valid_credentials() -> Credentials:
    """Return valid OAuth credentials, reusing, refreshing, or (re)authorizing as needed.

    Behavior:
        * If a valid stored token exists, reuse it as-is.
        * If a stored token is expired but has a refresh token, refresh it.
        * Otherwise, run the interactive authorization flow (if credentials are set).
    """
    credentials = _load_stored_credentials()

    if credentials is not None and credentials.valid:
        return credentials

    if credentials is not None and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except RefreshError:
            logger.warning(
                "Stored YouTube OAuth token could not be refreshed; a new "
                "authorization will be requested."
            )
        else:
            logger.info("YouTube OAuth token refreshed.")
            _save_credentials(credentials)
            return credentials

    from dotenv import load_dotenv
    load_dotenv(override=True)

    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret or "YOUR_REAL" in client_id or "YOUR_REAL" in client_secret:
        raise RuntimeError(
            "YouTube OAuth credentials are not configured in your .env file.\n"
            "Please ensure YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET are set in .env."
        )

    credentials = _run_oauth_flow()
    _save_credentials(credentials)
    return credentials


# ---------------------------------------------------------------------------
# Client singleton
# ---------------------------------------------------------------------------
# The client is created lazily, on first use, so that importing this module
# never triggers OAuth authorization or a network request. This keeps the
# module safe to import repeatedly across Streamlit reruns without
# re-authenticating or rebuilding the service on every call.

_youtube_service: Resource | None = None
_cached_api_key: str | None = None


def get_youtube_client(require_oauth: bool = False) -> Resource:
    """Return the shared, lazily-initialized, authenticated YouTube API service.

    Args:
        require_oauth: If True, returns a YouTube client authenticated strictly via OAuth 2.0.
            Does NOT use YOUTUBE_API_KEY for write/export operations.

    Returns:
        An authenticated `googleapiclient.discovery.Resource` for the YouTube Data API.
    """
    global _youtube_service, _cached_api_key

    # Ensure environment variables are dynamically reloaded if .env changed
    from dotenv import load_dotenv
    load_dotenv(override=True)

    if require_oauth:
        credentials = _load_stored_credentials()
        if credentials is not None and credentials.valid:
            http = httplib2.Http(timeout=config.YOUTUBE_API_REQUEST_TIMEOUT_SECONDS)
            authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http)
            return build(
                config.YOUTUBE_API_SERVICE_NAME,
                config.YOUTUBE_API_VERSION,
                http=authorized_http,
                cache_discovery=False,
            )

        if credentials is not None and credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
                _save_credentials(credentials)
                http = httplib2.Http(timeout=config.YOUTUBE_API_REQUEST_TIMEOUT_SECONDS)
                authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http)
                return build(
                    config.YOUTUBE_API_SERVICE_NAME,
                    config.YOUTUBE_API_VERSION,
                    http=authorized_http,
                    cache_discovery=False,
                )
            except RefreshError:
                logger.warning("Stored YouTube OAuth token could not be refreshed.")

        raise RuntimeError(
            "YouTube OAuth 2.0 authorization is required for export operations. "
            "Please authorize PMIS to access your YouTube account."
        )

    # Priority 1: Check for simple YOUTUBE_API_KEY (sufficient for public playlists)
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    # GOCSPX- is an OAuth client secret, never a valid developer key
    if api_key.startswith("GOCSPX-") or api_key.startswith("YOUR_"):
        api_key = ""

    if _youtube_service is not None and _cached_api_key == api_key and api_key:
        return _youtube_service

    if api_key:
        _youtube_service = build(
            config.YOUTUBE_API_SERVICE_NAME,
            config.YOUTUBE_API_VERSION,
            developerKey=api_key,
            cache_discovery=False,
        )
        _cached_api_key = api_key
        logger.info("YouTube Data API client initialized with API Key.")
        return _youtube_service

    # Priority 2: Stored OAuth credentials
    credentials = _load_stored_credentials()
    if credentials is not None and credentials.valid:
        http = httplib2.Http(timeout=config.YOUTUBE_API_REQUEST_TIMEOUT_SECONDS)
        authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http)
        _youtube_service = build(
            config.YOUTUBE_API_SERVICE_NAME,
            config.YOUTUBE_API_VERSION,
            http=authorized_http,
            cache_discovery=False,
        )
        _cached_api_key = None
        logger.info("YouTube Data API client initialized with stored OAuth token.")
        return _youtube_service

    if credentials is not None and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
            _save_credentials(credentials)
            http = httplib2.Http(timeout=config.YOUTUBE_API_REQUEST_TIMEOUT_SECONDS)
            authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http)
            _youtube_service = build(
                config.YOUTUBE_API_SERVICE_NAME,
                config.YOUTUBE_API_VERSION,
                http=authorized_http,
                cache_discovery=False,
            )
            _cached_api_key = None
            logger.info("YouTube Data API client initialized with refreshed OAuth token.")
            return _youtube_service
        except RefreshError:
            logger.warning("Stored YouTube OAuth token could not be refreshed.")

    # Fail fast if credentials are not configured rather than blocking on run_local_server
    raise RuntimeError(
        "YouTube Data API key is missing or unconfigured. "
        "Please set a valid YOUTUBE_API_KEY in your .env file."
    )


def reset_youtube_client() -> None:
    """Reset cached YouTube API service client singleton."""
    global _youtube_service, _cached_api_key
    _youtube_service = None
    _cached_api_key = None


def disconnect_youtube() -> bool:
    """Disconnect YouTube connection by removing persisted OAuth token and resetting client."""
    token_path = config.YOUTUBE_TOKEN_STORAGE_PATH
    reset_youtube_client()
    if token_path.exists():
        try:
            token_path.unlink()
            logger.info("Removed YouTube OAuth token at %s", token_path)
            return True
        except OSError as err:
            logger.error("Failed to remove YouTube token file: %s", err)
            return False
    return True


def get_connection_status(force_refresh: bool = False, require_oauth: bool = False) -> YouTubeConnectionStatus:
    """Safely check the current YouTube connection and OAuth account status.

    Args:
        force_refresh: Force checking live channel details.
        require_oauth: If True, check specifically for OAuth 2.0 user credentials (required for Export/Write).

    Returns structured status representing CONNECTED, DISCONNECTED, AUTH_REQUIRED,
    TOKEN_EXPIRED, or ERROR.
    """
    token_path = config.YOUTUBE_TOKEN_STORAGE_PATH
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    has_api_key = bool(api_key and not api_key.startswith("YOUR_"))

    if require_oauth:
        credentials = _load_stored_credentials()
        if credentials is None:
            return YouTubeConnectionStatus(
                state=YouTubeConnectionState.AUTH_REQUIRED,
                message="YouTube authorization required for export operations.",
            )
        if credentials.expired:
            if credentials.refresh_token:
                try:
                    credentials.refresh(Request())
                    _save_credentials(credentials)
                    reset_youtube_client()
                except RefreshError:
                    return YouTubeConnectionStatus(
                        state=YouTubeConnectionState.AUTH_REQUIRED,
                        message="Your YouTube connection needs to be renewed.",
                    )
                except Exception:
                    return YouTubeConnectionStatus(
                        state=YouTubeConnectionState.TOKEN_EXPIRED,
                        message="Token is expired and refresh failed.",
                    )
            else:
                return YouTubeConnectionStatus(
                    state=YouTubeConnectionState.AUTH_REQUIRED,
                    message="Your YouTube connection needs to be renewed.",
                )

        account_name = None
        account_channel_id = None
        try:
            service = get_youtube_client(require_oauth=True)
            res = service.channels().list(mine=True, part="snippet").execute()
            items = res.get("items", [])
            if items:
                snippet = items[0].get("snippet", {})
                account_name = snippet.get("title")
                account_channel_id = items[0].get("id")
        except Exception as channel_err:
            logger.debug("Could not fetch OAuth channel details: %s", channel_err)

        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.CONNECTED,
            account_name=account_name or "OAuth Connected Account",
            account_channel_id=account_channel_id,
            message="YouTube OAuth connection active.",
        )

    if not token_path.exists() and not has_api_key:
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.DISCONNECTED,
            message="No YouTube credentials or OAuth tokens found.",
        )

    credentials = _load_stored_credentials()

    if credentials is None:
        if has_api_key:
            return YouTubeConnectionStatus(
                state=YouTubeConnectionState.CONNECTED,
                account_name="API Key Mode (Public Read Only)",
                message="Connected using YouTube API Key.",
            )
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.DISCONNECTED,
            message="YouTube token file is missing or malformed.",
        )

    # Check expiration and refresh token availability
    if credentials.expired:
        if credentials.refresh_token:
            try:
                credentials.refresh(Request())
                _save_credentials(credentials)
                reset_youtube_client()
            except RefreshError:
                if has_api_key:
                    return YouTubeConnectionStatus(
                        state=YouTubeConnectionState.CONNECTED,
                        account_name="API Key Mode (Public Read Only)",
                        message="Connected using YouTube API Key.",
                    )
                return YouTubeConnectionStatus(
                    state=YouTubeConnectionState.AUTH_REQUIRED,
                    message="Your YouTube connection needs to be renewed.",
                )
            except Exception:
                if has_api_key:
                    return YouTubeConnectionStatus(
                        state=YouTubeConnectionState.CONNECTED,
                        account_name="API Key Mode (Public Read Only)",
                        message="Connected using YouTube API Key.",
                    )
                return YouTubeConnectionStatus(
                    state=YouTubeConnectionState.TOKEN_EXPIRED,
                    message="Token is expired and refresh failed.",
                )
        else:
            if has_api_key:
                return YouTubeConnectionStatus(
                    state=YouTubeConnectionState.CONNECTED,
                    account_name="API Key Mode (Public Read Only)",
                    message="Connected using YouTube API Key.",
                )
            return YouTubeConnectionStatus(
                state=YouTubeConnectionState.AUTH_REQUIRED,
                message="Your YouTube connection needs to be renewed.",
            )

    # Validate active connection and retrieve account info if available
    try:
        service = get_youtube_client()
        account_name = None
        account_channel_id = None

        if not has_api_key or (credentials and credentials.valid):
            try:
                res = service.channels().list(mine=True, part="snippet").execute()
                items = res.get("items", [])
                if items:
                    snippet = items[0].get("snippet", {})
                    account_name = snippet.get("title")
                    account_channel_id = items[0].get("id")
            except Exception as channel_err:
                logger.debug("Could not fetch channel details: %s", channel_err)

        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.CONNECTED,
            account_name=account_name or ("OAuth Connected Account" if credentials and credentials.valid else "API Key Mode"),
            account_channel_id=account_channel_id,
            message="YouTube connection active.",
        )
    except HttpError as http_err:
        status_code = getattr(getattr(http_err, "resp", None), "status", None)
        if status_code in (401, 403):
            return YouTubeConnectionStatus(
                state=YouTubeConnectionState.AUTH_REQUIRED,
                message="Your YouTube connection needs to be renewed.",
            )
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.ERROR,
            message=f"YouTube API returned error (status={status_code}).",
        )
    except Exception as exc:
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.ERROR,
            message=f"Connection check failed: {exc}",
        )


def connect_youtube() -> YouTubeConnectionStatus:
    """Initiate or re-authorize YouTube OAuth connection."""
    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
        reset_youtube_client()
        _get_valid_credentials()
        return get_connection_status(require_oauth=True)
    except RuntimeError as rerr:
        logger.warning("YouTube OAuth connect failed: %s", rerr)
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.DISCONNECTED,
            message=str(rerr),
        )
    except Exception as exc:
        logger.exception("Failed to connect YouTube: %s", exc)
        return YouTubeConnectionStatus(
            state=YouTubeConnectionState.ERROR,
            message=f"Authorization failed: {exc}",
        )



# ---------------------------------------------------------------------------
# Shared error handling
# ---------------------------------------------------------------------------


def _log_and_reraise(operation: str, error: HttpError) -> None:
    """Log a YouTube Data API failure with useful, non-sensitive context and re-raise it."""
    status_code = getattr(getattr(error, "resp", None), "status", "unknown")
    if status_code in (400, 401, 403):
        reset_youtube_client()
    logger.error(
        "%s failed with a YouTube Data API error (status=%s): %s",
        operation,
        status_code,
        error,
    )
    raise error


# ---------------------------------------------------------------------------
# Pagination helper
# ---------------------------------------------------------------------------


def _paginate(request_factory: Callable[[str | None], Any], operation: str) -> Iterator[dict[str, Any]]:
    """Yield every item across all pages of a paginated YouTube Data API list call.

    Args:
        request_factory: A callable that, given a page token (or `None`
            for the first page), returns an unexecuted API request object
            (e.g. `youtube.playlistItems().list(...)`).
        operation: A short description of the operation, used only for
            error logging context.

    Yields:
        Each item dict from the `items` field of every page's response, in
        the order returned by the API.
    """
    page_token: str | None = None

    while True:
        request = request_factory(page_token)
        try:
            response = request.execute(num_retries=_API_NUM_RETRIES)
        except HttpError as error:
            _log_and_reraise(operation, error)
            return  # pragma: no cover - _log_and_reraise always raises

        for item in response.get("items", []):
            yield item

        page_token = response.get("nextPageToken")
        if not page_token:
            break


def _chunked(values: list[str], size: int) -> Iterator[list[str]]:
    """Yield successive chunks of `values`, each with at most `size` elements."""
    for start in range(0, len(values), size):
        yield values[start : start + size]


# ---------------------------------------------------------------------------
# Response normalization helpers
# ---------------------------------------------------------------------------


def _normalize_playlist(item: dict[str, Any]) -> PlaylistMetadata:
    snippet = item.get("snippet", {})
    content_details = item.get("contentDetails", {})
    return PlaylistMetadata(
        youtube_playlist_id=item["id"],
        title=snippet.get("title", ""),
        description=snippet.get("description"),
        channel_title=snippet.get("channelTitle"),
        item_count=content_details.get("itemCount"),
        published_at=snippet.get("publishedAt"),
    )


def _normalize_playlist_item(item: dict[str, Any]) -> PlaylistItem:
    snippet = item.get("snippet", {})
    resource_id = snippet.get("resourceId", {})
    return PlaylistItem(
        youtube_video_id=resource_id.get("videoId", ""),
        title=snippet.get("title", ""),
        description=snippet.get("description"),
        channel_title=snippet.get("channelTitle") or snippet.get("videoOwnerChannelTitle"),
        position=snippet.get("position", 0),
        published_at=snippet.get("publishedAt"),
    )


def _normalize_video(item: dict[str, Any]) -> VideoDetails:
    snippet = item.get("snippet", {})
    content_details = item.get("contentDetails", {})
    statistics = item.get("statistics", {})

    raw_view_count = statistics.get("viewCount")
    view_count = int(raw_view_count) if raw_view_count is not None else None

    return VideoDetails(
        youtube_video_id=item["id"],
        title=snippet.get("title", ""),
        description=snippet.get("description"),
        channel_title=snippet.get("channelTitle"),
        duration=content_details.get("duration"),
        published_at=snippet.get("publishedAt"),
        view_count=view_count,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_playlist(playlist_id: str) -> PlaylistMetadata:
    """Retrieve metadata for a single YouTube playlist."""
    _require_non_empty(playlist_id, "playlist_id")

    youtube = get_youtube_client()

    start_time = time.perf_counter()
    logger.info("Before get_playlist for playlist ID: %s", playlist_id)

    try:
        response = (
            youtube.playlists()
            .list(part="snippet,contentDetails", id=playlist_id)
            .execute(num_retries=_API_NUM_RETRIES)
        )
    except HttpError as error:
        _log_and_reraise(f"get_playlist(playlist_id={playlist_id})", error)
        raise

    elapsed = time.perf_counter() - start_time
    items = response.get("items", [])
    logger.info(
        "After get_playlist for playlist ID %s: elapsed=%.3fs, items_found=%d",
        playlist_id,
        elapsed,
        len(items),
    )

    if not items:
        raise LookupError(f"No YouTube playlist found for playlist_id={playlist_id!r}")

    return _normalize_playlist(items[0])


def get_playlist_items(
    playlist_id: str,
    max_unique_items: int | None = None,
    progress_callback: Callable[[str, int, int | None], None] | None = None,
    total_items: int | None = None,
) -> list[PlaylistItem]:
    """Retrieve items in a YouTube playlist, in playlist order.

    Handles pagination, stopping early if max_unique_items unique video IDs are reached.
    """
    _require_non_empty(playlist_id, "playlist_id")

    youtube = get_youtube_client()

    start_time = time.perf_counter()
    logger.info(
        "Before get_playlist_items for playlist ID: %s (max_unique_items=%s, total_expected=%s)",
        playlist_id,
        max_unique_items,
        total_items,
    )

    def _request_factory(page_token: str | None) -> Any:
        return youtube.playlistItems().list(
            part="snippet",
            playlistId=playlist_id,
            maxResults=config.YOUTUBE_API_MAX_RESULTS_PER_PAGE,
            pageToken=page_token,
        )

    items: list[PlaylistItem] = []
    seen_video_ids: set[str] = set()
    page_count = 0

    page_token: str | None = None
    while True:
        page_count += 1
        page_start = time.perf_counter()
        request = _request_factory(page_token)
        try:
            response = request.execute(num_retries=_API_NUM_RETRIES)
        except HttpError as error:
            _log_and_reraise(f"get_playlist_items(playlist_id={playlist_id}, page={page_count})", error)
            raise

        page_elapsed = time.perf_counter() - page_start
        raw_items = response.get("items", [])
        logger.info(
            "Fetched playlist items page %d for playlist ID %s: %d item(s) in %.3fs",
            page_count,
            playlist_id,
            len(raw_items),
            page_elapsed,
        )

        capped = False
        for raw_item in raw_items:
            item = _normalize_playlist_item(raw_item)
            items.append(item)
            if item.youtube_video_id:
                seen_video_ids.add(item.youtube_video_id)

            if max_unique_items is not None and len(seen_video_ids) >= max_unique_items:
                capped = True
                break

        if progress_callback:
            try:
                progress_callback("FETCHING_PLAYLIST_ITEMS", len(items), total_items)
            except Exception as cb_err:
                logger.warning("Progress callback error during get_playlist_items: %s", cb_err)

        if capped:
            logger.info(
                "Reached max_unique_items cap (%d) at page %d for playlist ID %s. Ending pagination early.",
                max_unique_items,
                page_count,
                playlist_id,
            )
            break

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    items.sort(key=lambda playlist_item: playlist_item.position)
    total_elapsed = time.perf_counter() - start_time
    logger.info(
        "After get_playlist_items for playlist ID %s: elapsed=%.3fs, total_items=%d, unique_video_ids=%d, pages=%d",
        playlist_id,
        total_elapsed,
        len(items),
        len(seen_video_ids),
        page_count,
    )
    return items


def get_video_details(
    video_ids: list[str],
    progress_callback: Callable[[str, int, int | None], None] | None = None,
) -> dict[str, VideoDetails]:
    """Retrieve metadata for one or more YouTube videos in batches."""
    _require_non_empty_list(video_ids, "video_ids")

    youtube = get_youtube_client()

    unique_video_ids = list(dict.fromkeys(video_ids))
    total_ids = len(unique_video_ids)
    results: dict[str, VideoDetails] = {}

    start_total_time = time.perf_counter()
    logger.info(
        "Before get_video_details for %d unique video ID(s) across batch(es) of %d.",
        total_ids,
        _MAX_VIDEO_IDS_PER_REQUEST,
    )

    batch_num = 0
    completed_count = 0

    for batch in _chunked(unique_video_ids, _MAX_VIDEO_IDS_PER_REQUEST):
        batch_num += 1
        batch_size = len(batch)
        batch_start_time = time.perf_counter()
        logger.info(
            "Before get_video_details batch %d (batch_size=%d, total_video_ids=%d)",
            batch_num,
            batch_size,
            total_ids,
        )

        try:
            response = (
                youtube.videos()
                .list(part="snippet,contentDetails,statistics", id=",".join(batch))
                .execute(num_retries=_API_NUM_RETRIES)
            )
        except HttpError as error:
            _log_and_reraise(f"get_video_details(batch={batch_num}, size={batch_size})", error)
            raise

        batch_elapsed = time.perf_counter() - batch_start_time
        fetched_items = response.get("items", [])
        logger.info(
            "After get_video_details batch %d: fetched %d item(s) in %.3fs",
            batch_num,
            len(fetched_items),
            batch_elapsed,
        )

        for item in fetched_items:
            video = _normalize_video(item)
            results[video.youtube_video_id] = video

        completed_count += batch_size
        if progress_callback:
            try:
                progress_callback("FETCHING_VIDEO_DETAILS", completed_count, total_ids)
            except Exception as cb_err:
                logger.warning("Progress callback error during get_video_details: %s", cb_err)

    total_elapsed = time.perf_counter() - start_total_time
    logger.info(
        "After get_video_details for %d video ID(s) across %d batch(es) in %.3fs (retrieved %d details).",
        total_ids,
        batch_num,
        total_elapsed,
        len(results),
    )

    return results
