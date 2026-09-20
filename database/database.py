"""
database/database.py

SQLite connection lifecycle and initialization for the Personal Music
Intelligence System (PMIS).

This module owns ONLY:
    * Creating correctly configured SQLite connections.
    * Ensuring the database's parent directory exists.
    * Initializing the PMIS schema (delegating the actual DDL to
      `database.schema.initialize_schema`).
    * Providing safe connection lifecycle helpers for repository/service
      code to build on.

It does not define any tables, does not implement track/playlist CRUD, and
does not touch ChromaDB, OpenAI, YouTube, or any UI code. It never keeps a
global open connection: every operation obtains, uses, and closes its own
connection, since PMIS runs under Streamlit (which reruns application code)
and may perform background ingestion work.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

import config
from database.schema import initialize_schema
from logger import get_logger

logger = get_logger(__name__)

# A local SQLite database with WAL journaling can briefly contend under
# concurrent access from Streamlit reruns and background ingestion work.
# This timeout lets SQLite wait for a lock to clear instead of immediately
# raising "database is locked".
_CONNECTION_TIMEOUT_SECONDS: float = 30.0


def _create_connection() -> sqlite3.Connection:
    """Open and fully configure a new SQLite connection.

    Ensures the database's parent directory exists, then opens a
    connection with foreign-key enforcement, name-based row access, WAL
    journaling, and a durability-conscious synchronous mode.

    Raises:
        sqlite3.Error: If the connection cannot be opened. The error is
            logged with context before propagating; no fallback database
            (e.g. in-memory) is ever substituted.
    """
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)

    try:
        connection = sqlite3.connect(
            config.SQLITE_DB_PATH,
            timeout=_CONNECTION_TIMEOUT_SECONDS,
        )
    except sqlite3.Error:
        logger.exception(
            "Failed to open SQLite connection at %s", config.SQLITE_DB_PATH
        )
        raise

    connection.row_factory = sqlite3.Row

    # Foreign-key enforcement is per-connection in SQLite and defaults to
    # OFF; the schema defines foreign keys, but they are only enforced if
    # this pragma is set on every connection.
    connection.execute("PRAGMA foreign_keys = ON;")

    # WAL improves read/write concurrency for a local, single-file database
    # accessed by a Streamlit app and background operations, without
    # requiring an external database server.
    connection.execute("PRAGMA journal_mode = WAL;")

    # NORMAL is the recommended synchronous level when using WAL: it
    # remains durable against application crashes while avoiding the
    # heavier fsync cost of FULL on every transaction.
    connection.execute("PRAGMA synchronous = NORMAL;")

    return connection


def get_connection() -> sqlite3.Connection:
    """Return a new, fully configured SQLite connection.

    Each call opens a brand-new connection; PMIS never shares or reuses a
    global connection across operations or threads. The caller owns the
    returned connection's lifecycle and is responsible for closing it
    (typically via `connection.close()` in a `finally` block), and for
    committing or rolling back its own transactions.

    For automatic commit/rollback/close handling, prefer
    `connection_scope()` instead of calling this function directly.

    Returns:
        A configured `sqlite3.Connection` with foreign keys enabled, a
        `sqlite3.Row` row factory, WAL journaling, and NORMAL synchronous
        mode.

    Raises:
        sqlite3.Error: If the connection cannot be opened.
    """
    return _create_connection()


@contextmanager
def connection_scope() -> Iterator[sqlite3.Connection]:
    """Context manager yielding a connection with safe commit/rollback/close.

    Note that a plain `sqlite3.Connection` used as a context manager only
    commits or rolls back the transaction on `__exit__`; it does not close
    the connection. This helper closes the connection as well, so it is
    the recommended way to satisfy a `with ... as connection:` usage
    pattern without leaking connections.

    On success, the transaction is committed and the connection is closed.
    On any exception, the transaction is rolled back, the connection is
    closed, and the original exception propagates unchanged.

    Yields:
        A configured `sqlite3.Connection`.
    """
    connection = _create_connection()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    """Ensure the PMIS SQLite database exists and its schema is up to date.

    Safe to call on every application startup, including repeated
    Streamlit reruns: it never drops tables, never deletes existing data,
    and relies on `database.schema.initialize_schema`, which uses
    idempotent `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`
    statements.

    Steps performed:
        1. Ensure the database's parent directory exists.
        2. Open a configured connection.
        3. Initialize all required tables and indexes via
           `database.schema.initialize_schema`.
        4. Close the connection.

    Raises:
        sqlite3.Error: If connection creation or schema initialization
            fails. The error is logged before propagating; PMIS never
            silently continues as though initialization succeeded.
    """
    connection = _create_connection()
    try:
        initialize_schema(connection)
    except sqlite3.Error:
        logger.exception("PMIS database initialization failed.")
        raise
    finally:
        connection.close()

    logger.info("PMIS database ready at %s", config.SQLITE_DB_PATH)


def check_database_connection() -> bool:
    """Verify that the PMIS database can be reached and queried.

    Executes a trivial `SELECT 1;` over a freshly opened, properly closed
    connection.

    Returns:
        `True` if the query succeeds, `False` if any SQLite error occurs.
    """
    try:
        with connection_scope() as connection:
            connection.execute("SELECT 1;")
        return True
    except sqlite3.Error:
        logger.exception("PMIS database health check failed.")
        return False
