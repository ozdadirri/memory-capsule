"""Parser for Codex session logs: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl

Envelope types: session_meta / response_item / event_msg. Conversation text lives
in response_item payloads of type "message" (roles user/assistant, content items
carrying a "text" field) and, depending on version, in event_msg payloads of type
user_message / agent_message. We collect both and de-duplicate exact texts.
"""
import json
from pathlib import Path

from ..models import NormalizedSession, Turn

# Wrapper blocks Codex injects as pseudo-user messages.
_NOISE_PREFIXES = (
    "<environment_context",
    "<user_instructions",
    "<ide_context",
    "<permissions",
    "<turn_context",
)


def _is_noise(text: str) -> bool:
    t = text.lstrip()
    return any(t.startswith(p) for p in _NOISE_PREFIXES)


def _text_from_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(p for p in parts if p)
    return ""


def parse_codex_session(path: Path) -> NormalizedSession | None:
    session = NormalizedSession(
        session_id=path.stem,
        source="codex",
        raw_path=str(path),
    )
    timestamps: list[str] = []
    seen_texts: set[tuple[str, str]] = set()
    last_agent_message: str | None = None

    def add_turn(role: str, text: str, ts: str | None) -> None:
        text = text.strip()
        if not text or _is_noise(text):
            return
        key = (role, text)
        if key in seen_texts:
            return
        seen_texts.add(key)
        session.turns.append(Turn(role=role, text=text, ts=ts))

    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = rec.get("type")
            payload = rec.get("payload") or {}
            ts = rec.get("timestamp")
            if ts:
                timestamps.append(ts)

            if etype == "session_meta":
                session.session_id = payload.get("session_id") or payload.get("id") or session.session_id
                session.cwd = payload.get("cwd")
                continue

            if etype == "response_item" and payload.get("type") == "message":
                role = payload.get("role")
                if role in ("user", "assistant"):
                    add_turn(role, _text_from_content(payload.get("content")), ts)
                continue

            if etype == "event_msg":
                ptype = payload.get("type")
                if ptype == "user_message":
                    add_turn("user", payload.get("message") or payload.get("text") or "", ts)
                elif ptype == "agent_message":
                    add_turn("assistant", payload.get("message") or payload.get("text") or "", ts)
                elif ptype == "task_complete" and payload.get("last_agent_message"):
                    last_agent_message = payload["last_agent_message"]

    # Some Codex versions only record the final assistant text on task_complete.
    if last_agent_message and not any(t.role == "assistant" for t in session.turns):
        add_turn("assistant", last_agent_message, session.ended_at)

    if not session.turns:
        return None
    if timestamps:
        session.started_at = min(timestamps)
        session.ended_at = max(timestamps)
    if session.cwd:
        session.project_hint = Path(session.cwd).name
    return session
