"""Parser for custom document sources (notes folders, synced Google Drive, ...).

Each matching file becomes a one-turn 'document' session so it flows through the
same distill/index pipeline as agent sessions.
"""
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from ..models import NormalizedSession, Turn


def parse_document(path: Path, source_name: str) -> NormalizedSession | None:
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return None

    # Stable id from the absolute path so edits update rather than duplicate.
    doc_id = f"doc-{hashlib.sha1(str(path).encode()).hexdigest()[:16]}"
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    ts = mtime.isoformat(timespec="seconds")

    return NormalizedSession(
        session_id=doc_id,
        source=source_name,
        raw_path=str(path),
        project_hint=source_name,
        title_hint=path.stem,
        started_at=ts,
        ended_at=ts,
        turns=[Turn(role="user", text=text, ts=ts)],
    )
