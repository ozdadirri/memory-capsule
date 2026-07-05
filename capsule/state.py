"""SQLite catalog: ingestion state + session index (the 'catalog' store of the plan)."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import NormalizedSession

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_files (
    path        TEXT PRIMARY KEY,
    mtime       REAL NOT NULL,
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    session_id  TEXT,
    source      TEXT,
    status      TEXT NOT NULL,          -- ok | empty | error
    error       TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id      TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    project_hint    TEXT,
    cwd             TEXT,
    git_branch      TEXT,
    title_hint      TEXT,
    started_at      TEXT,
    ended_at        TEXT,
    n_turns         INTEGER NOT NULL,
    n_user_turns    INTEGER NOT NULL,
    text_chars      INTEGER NOT NULL,
    raw_path        TEXT NOT NULL,
    normalized_path TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_hint);
CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at);

CREATE TABLE IF NOT EXISTS cards (
    session_id     TEXT PRIMARY KEY REFERENCES sessions(session_id),
    card_path      TEXT,
    prompt_version TEXT NOT NULL,
    status         TEXT NOT NULL,          -- ok | trivial | error
    error          TEXT,
    created_at     TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def file_is_current(conn: sqlite3.Connection, path: Path, mtime: float, size: int) -> bool:
    row = conn.execute(
        "SELECT mtime, size FROM ingest_files WHERE path = ?", (str(path),)
    ).fetchone()
    return row is not None and row["mtime"] == mtime and row["size"] == size


def record_file(
    conn: sqlite3.Connection,
    path: Path,
    mtime: float,
    size: int,
    sha256: str,
    source: str,
    status: str,
    session_id: str | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO ingest_files (path, mtime, size, sha256, session_id, source, status, error, ingested_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(path) DO UPDATE SET
             mtime=excluded.mtime, size=excluded.size, sha256=excluded.sha256,
             session_id=excluded.session_id, status=excluded.status,
             error=excluded.error, ingested_at=excluded.ingested_at""",
        (str(path), mtime, size, sha256, session_id, source, status, error, _now()),
    )


def upsert_session(conn: sqlite3.Connection, s: NormalizedSession, normalized_path: Path) -> None:
    conn.execute(
        """INSERT INTO sessions (session_id, source, project_hint, cwd, git_branch, title_hint,
                                 started_at, ended_at, n_turns, n_user_turns, text_chars,
                                 raw_path, normalized_path, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             project_hint=excluded.project_hint, cwd=excluded.cwd,
             git_branch=excluded.git_branch, title_hint=excluded.title_hint,
             started_at=excluded.started_at, ended_at=excluded.ended_at,
             n_turns=excluded.n_turns, n_user_turns=excluded.n_user_turns,
             text_chars=excluded.text_chars, raw_path=excluded.raw_path,
             normalized_path=excluded.normalized_path, updated_at=excluded.updated_at""",
        (
            s.session_id, s.source, s.project_hint, s.cwd, s.git_branch, s.title_hint,
            s.started_at, s.ended_at, len(s.turns), s.n_user_turns, s.text_chars,
            s.raw_path, str(normalized_path), _now(),
        ),
    )


def upsert_card(
    conn: sqlite3.Connection,
    session_id: str,
    card_path: Path | None,
    prompt_version: str,
    status: str,
    error: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO cards (session_id, card_path, prompt_version, status, error, created_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             card_path=excluded.card_path, prompt_version=excluded.prompt_version,
             status=excluded.status, error=excluded.error, created_at=excluded.created_at""",
        (session_id, str(card_path) if card_path else None, prompt_version, status, error, _now()),
    )


def sessions_needing_cards(
    conn: sqlite3.Connection, force: bool = False, session_id: str | None = None
) -> list[sqlite3.Row]:
    """Sessions with no card, a stale card (session re-ingested since), or a prior error."""
    q = """SELECT s.* FROM sessions s
           LEFT JOIN cards c ON c.session_id = s.session_id
           WHERE {cond}
           ORDER BY s.started_at"""
    if session_id:
        cond = "s.session_id = ?"
        args: tuple = (session_id,)
    elif force:
        cond = "1=1"
        args = ()
    else:
        cond = "c.session_id IS NULL OR c.status = 'error' OR s.updated_at > c.created_at"
        args = ()
    return list(conn.execute(q.format(cond=cond), args))


def stats(conn: sqlite3.Connection) -> dict:
    out: dict = {}
    out["sessions_total"] = conn.execute("SELECT COUNT(*) c FROM sessions").fetchone()["c"]
    out["by_source"] = {
        r["source"]: r["c"]
        for r in conn.execute("SELECT source, COUNT(*) c FROM sessions GROUP BY source")
    }
    out["by_project"] = {
        (r["project_hint"] or "?"): r["c"]
        for r in conn.execute(
            "SELECT project_hint, COUNT(*) c FROM sessions GROUP BY project_hint ORDER BY c DESC"
        )
    }
    row = conn.execute("SELECT MIN(started_at) a, MAX(ended_at) b FROM sessions").fetchone()
    out["date_range"] = (row["a"], row["b"])
    out["errors"] = conn.execute(
        "SELECT COUNT(*) c FROM ingest_files WHERE status = 'error'"
    ).fetchone()["c"]
    out["cards"] = {
        r["status"]: r["c"]
        for r in conn.execute("SELECT status, COUNT(*) c FROM cards GROUP BY status")
    }
    return out
