"""Parser for Claude Code session logs: ~/.claude/projects/<slug>/<uuid>.jsonl

Line types observed: user / assistant / system / attachment / file-history-snapshot /
permission-mode / mode / ai-title / last-prompt. We keep only the human-visible
conversation: user prompts and assistant text, plus metadata.
"""
import json
from pathlib import Path

from ..models import NormalizedSession, Turn

# Harness-injected wrappers inside user messages that are not the user speaking.
_NOISE_MARKERS = (
    "<command-name>",
    "<local-command-stdout>",
    "<local-command-caveat>",
    "<system-reminder>",
    "<command-message>",
)


def _clean_user_text(text: str) -> str:
    if any(m in text for m in _NOISE_MARKERS):
        return ""
    return text.strip()


def _text_from_content(content) -> str:
    """message.content is either a plain string or a list of typed blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(p for p in parts if p)
    return ""


def parse_claude_session(path: Path) -> NormalizedSession | None:
    session = NormalizedSession(
        session_id=path.stem,
        source="claude",
        raw_path=str(path),
    )
    timestamps: list[str] = []

    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue

            rtype = rec.get("type")

            if rtype == "ai-title":
                session.title_hint = rec.get("aiTitle") or session.title_hint
                continue
            if rtype not in ("user", "assistant"):
                continue
            if rec.get("isSidechain") or rec.get("isMeta"):
                continue

            session.cwd = session.cwd or rec.get("cwd")
            session.git_branch = session.git_branch or rec.get("gitBranch")
            if rec.get("sessionId"):
                session.session_id = rec["sessionId"]
            ts = rec.get("timestamp")
            if ts:
                timestamps.append(ts)

            msg = rec.get("message") or {}
            text = _text_from_content(msg.get("content"))
            if rtype == "user":
                # tool_result feedback lines also arrive as role=user; they have
                # list content with no text blocks and are dropped by extraction.
                text = _clean_user_text(text)
            else:
                text = text.strip()
            if not text:
                continue
            session.turns.append(Turn(role=rtype, text=text, ts=ts))

    if not session.turns:
        return None
    if timestamps:
        session.started_at = min(timestamps)
        session.ended_at = max(timestamps)
    if session.cwd:
        session.project_hint = Path(session.cwd).name
    return session
