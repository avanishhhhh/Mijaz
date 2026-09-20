"""
logger.py

Centralized logging infrastructure for the Personal Music Intelligence
System (PMIS).

All PMIS modules should obtain their logger through :func:`get_logger`
rather than configuring `logging` independently. This guarantees consistent
formatting, a single set of handlers, and idempotent setup that is safe
under repeated imports (e.g. Streamlit reruns).

This module owns ONLY logging infrastructure. It does not connect to any
database, external API, or UI framework.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import config

# ---------------------------------------------------------------------------
# Fallback values
# ---------------------------------------------------------------------------
# logger.py must not modify config.py. If a value it needs is missing from
# config.py for any reason, fall back to a sensible local default instead.

_DEFAULT_LOG_LEVEL: str = "INFO"
_DEFAULT_LOG_FORMAT: str = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DEFAULT_LOG_DIR: Path = Path("logs")
_DEFAULT_LOG_FILENAME: str = "pmis.log"

_LOG_LEVEL_NAME: str = getattr(config, "LOG_LEVEL", _DEFAULT_LOG_LEVEL) or _DEFAULT_LOG_LEVEL
_LOG_FORMAT: str = getattr(config, "LOG_FORMAT", _DEFAULT_LOG_FORMAT) or _DEFAULT_LOG_FORMAT
_LOG_DIR: Path = Path(getattr(config, "LOG_DIR", _DEFAULT_LOG_DIR) or _DEFAULT_LOG_DIR)
_LOG_FILE_PATH: Path = _LOG_DIR / _DEFAULT_LOG_FILENAME

_ROOT_LOGGER_NAME: str = getattr(config, "APP_SHORT_NAME", "PMIS") or "PMIS"

# Sentinel attribute used to mark a logger as already configured by PMIS,
# so repeated calls to get_logger() (or repeated module imports/Streamlit
# reruns) never attach duplicate handlers.
_CONFIGURED_MARKER: str = "_pmis_configured"

# Noisy third-party libraries whose log level we conservatively raise, so
# they only surface WARNING+ (never fully silenced).
_NOISY_THIRD_PARTY_LOGGERS: tuple[str, ...] = (
    "httpx",
    "httpcore",
    "urllib3",
    "googleapiclient",
    "google_auth_httplib2",
    "chromadb",
)


def _resolve_log_level(level_name: str) -> int:
    """Resolve a log level name to its numeric `logging` value.

    Falls back to INFO if the configured value is not a recognized level
    name, rather than raising and breaking application startup.
    """
    level = logging.getLevelName(str(level_name).upper())
    if isinstance(level, int):
        return level
    return logging.INFO


def _build_console_handler(formatter: logging.Formatter) -> logging.Handler:
    """Build a console (stdout) handler using the shared formatter."""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)
    return handler


def _build_file_handler(formatter: logging.Formatter) -> logging.Handler | None:
    """Build a rotating-free file handler that writes to the PMIS log file.

    Returns ``None`` (rather than raising) if the log directory/file cannot
    be created or opened, so that an unwritable filesystem never prevents
    application startup. In that case, console logging still functions.
    """
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(_LOG_FILE_PATH, encoding="utf-8")
        handler.setFormatter(formatter)
        return handler
    except OSError:
        # Fall back to console-only logging. We deliberately do not raise
        # here: a missing/unwritable log directory should not crash PMIS.
        fallback_logger = logging.getLogger(_ROOT_LOGGER_NAME)
        fallback_logger.warning(
            "Could not create/open log file at %s; continuing with "
            "console logging only.",
            _LOG_FILE_PATH,
        )
        return None


def _configure_root_logger() -> logging.Logger:
    """Configure and return the shared PMIS root logger, exactly once.

    Idempotent: safe to call multiple times (e.g. across Streamlit reruns
    or repeated imports) without accumulating duplicate handlers.
    """
    root_logger = logging.getLogger(_ROOT_LOGGER_NAME)

    if getattr(root_logger, _CONFIGURED_MARKER, False):
        return root_logger

    root_logger.setLevel(_resolve_log_level(_LOG_LEVEL_NAME))
    # Prevent double-emission via the standard library's root logger.
    root_logger.propagate = False

    # Defensive: clear any pre-existing handlers before attaching ours, in
    # case something else touched this logger before we did.
    for existing_handler in list(root_logger.handlers):
        root_logger.removeHandler(existing_handler)

    formatter = logging.Formatter(_LOG_FORMAT)

    root_logger.addHandler(_build_console_handler(formatter))

    file_handler = _build_file_handler(formatter)
    if file_handler is not None:
        root_logger.addHandler(file_handler)

    _quiet_noisy_third_party_loggers()

    setattr(root_logger, _CONFIGURED_MARKER, True)
    return root_logger


def _quiet_noisy_third_party_loggers() -> None:
    """Raise the log level of known-noisy third-party libraries.

    This reduces log clutter without fully suppressing warnings or errors
    from those libraries.
    """
    for library_name in _NOISY_THIRD_PARTY_LOGGERS:
        logging.getLogger(library_name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a configured, PMIS-namespaced logger for the given name.

    Intended usage in any PMIS module::

        from logger import get_logger

        logger = get_logger(__name__)
        logger.info("Playlist extraction started")
        logger.exception("Failed to enrich track")

    Calling this function repeatedly (including across Streamlit reruns)
    is safe and will never attach duplicate handlers, since handler setup
    is performed once on the shared PMIS root logger.

    Args:
        name: Usually the caller's `__name__`, used to namespace log
            records so their origin is identifiable in output.

    Returns:
        A `logging.Logger` instance that propagates to the configured
        PMIS root logger's handlers.
    """
    _configure_root_logger()

    child_name = f"{_ROOT_LOGGER_NAME}.{name}" if name else _ROOT_LOGGER_NAME
    return logging.getLogger(child_name)
