"""Discover session files, parse new/changed ones, write normalized JSON, update catalog."""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Config
from .models import NormalizedSession
from .parsers import parse_claude_session, parse_codex_session
from .parsers.document import parse_document
from . import state


@dataclass
class IngestReport:
    scanned: int = 0
    skipped_unchanged: int = 0
    ingested: int = 0
    empty: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


Parser = Callable[[Path], NormalizedSession | None]


def discover(config: Config, sources: set[str] | None = None):
    """Yield (parser, path) for every enabled source.

    `sources` optionally restricts to named sources ("claude", "codex", or a
    custom source's name); None means all enabled sources.
    """
    def wanted(name: str) -> bool:
        return sources is None or name in sources

    if config.claude.enabled and wanted("claude") and config.claude.path.is_dir():
        for p in sorted(config.claude.path.glob("*/*.jsonl")):
            yield parse_claude_session, "claude", p
    if config.codex.enabled and wanted("codex") and config.codex.path.is_dir():
        for p in sorted(config.codex.path.rglob("*.jsonl")):
            yield parse_codex_session, "codex", p
    for src in config.custom_sources:
        if not src.enabled or not wanted(src.name) or not src.path.is_dir():
            continue
        parser: Parser = lambda p, name=src.name: parse_document(p, name)
        seen: set[Path] = set()
        for pattern in src.include:
            for p in sorted(src.path.rglob(pattern)):
                if p in seen or not p.is_file():
                    continue
                seen.add(p)
                if p.stat().st_size > src.max_kb * 1024:
                    continue
                yield parser, src.name, p


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ingest_all(config: Config, force: bool = False,
               sources: set[str] | None = None) -> IngestReport:
    config.ensure_dirs()
    report = IngestReport()

    with state.connect(config.db_path) as conn:
        for parser, source, path in discover(config, sources=sources):
            report.scanned += 1
            st = path.stat()
            if not force and state.file_is_current(conn, path, st.st_mtime, st.st_size):
                report.skipped_unchanged += 1
                continue

            sha = _sha256(path)
            try:
                session = parser(path)
            except Exception as e:  # a malformed file must not kill the run
                state.record_file(conn, path, st.st_mtime, st.st_size, sha, source,
                                  "error", error=repr(e))
                report.errors.append((str(path), repr(e)))
                continue

            if session is None:
                state.record_file(conn, path, st.st_mtime, st.st_size, sha, source, "empty")
                report.empty += 1
                continue

            out_path = config.normalized_dir / f"{session.session_id}.json"
            out_path.write_text(
                json.dumps(session.to_dict(), ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            state.upsert_session(conn, session, out_path)
            state.record_file(conn, path, st.st_mtime, st.st_size, sha, source,
                              "ok", session_id=session.session_id)
            report.ingested += 1

    return report
