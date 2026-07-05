"""Layer 2: map-reduce distillation of normalized sessions into cards + digests.

Pyramid: chunk summaries (map model, transient) → session cards (reduce model,
stored) → project digests (reduce model, stored). Cards carry model + prompt
versions so they can be regenerated when either improves.
"""
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import Config
from .llm import Ollama, OllamaError
from . import state

PROMPT_VERSION = "v1"
CHUNK_CHARS = 16_000      # ~4k tokens per map chunk
SINGLE_PASS_CHARS = 20_000  # below this, skip the map phase entirely
TRIVIAL_CHARS = 200       # below this, session gets no card

MAP_SYSTEM = (
    "You summarize part of a conversation between a user and an AI coding assistant. "
    "Write a dense factual summary (5-12 sentences): what the user wanted, what was "
    "done, decisions made and why, durable facts learned, tools/technologies used, "
    "and the outcome. No preamble, no commentary."
)

CARD_SYSTEM = """You distill AI-assistant sessions into structured memory cards for a personal knowledge base.
Return ONLY a JSON object with exactly these keys:
  title: string, one line, specific ("Set up Neo4j ontology loader", not "coding session")
  narrative: string, 5-10 sentences, what happened and why
  project: string, kebab-case project slug
  outcome: one of "shipped" | "abandoned" | "ongoing" | "learning"
  decisions: array of {"text": str, "why": str}
  facts: array of {"text": str, "scope": "global"|"project", "topic": str} — only durable facts worth remembering later (preferences, constraints, learned technical facts). Session-transient trivia is NOT a fact.
  tech: array of strings (tools, languages, frameworks actually used)
  people: array of strings (real people mentioned, if any)
  tags: array of strings from: dev, config, debugging, learning, writing, personal, cv
  supersedes_hints: array of strings — quote any KNOWN FACT (listed below) that this session contradicts or updates; empty if none

Known projects (reuse these exact slugs when the session belongs to one): <<PROJECTS>>
Known tech names (reuse exact spelling): <<TECH>>
Known people (reuse exact spelling): <<PEOPLE>>
Use "global" scope only for facts about the user themself; everything else is "project"."""


@dataclass
class DistillReport:
    distilled: int = 0
    trivial: int = 0
    skipped_current: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def render_transcript(turns: list[dict]) -> str:
    return "\n\n".join(f"[{t['role']}]\n{t['text']}" for t in turns)


def chunk_transcript(turns: list[dict]) -> list[str]:
    chunks: list[list[str]] = [[]]
    size = 0
    for t in turns:
        block = f"[{t['role']}]\n{t['text']}"
        if size + len(block) > CHUNK_CHARS and chunks[-1]:
            chunks.append([])
            size = 0
        chunks[-1].append(block)
        size += len(block)
    return ["\n\n".join(c) for c in chunks if c]


def gather_known(conn, cards_dir: Path) -> dict:
    """Canonical entity lists passed to the extraction prompt (match-before-create)."""
    projects = {
        r["project_hint"]
        for r in conn.execute("SELECT DISTINCT project_hint FROM sessions")
        if r["project_hint"]
    }
    tech: set[str] = set()
    people: set[str] = set()
    for f in cards_dir.glob("*.json"):
        try:
            card = json.loads(f.read_text())["card"]
        except (json.JSONDecodeError, KeyError):
            continue
        projects.add(card.get("project", ""))
        tech.update(card.get("tech", []))
        people.update(card.get("people", []))
    return {
        "projects": sorted(p for p in projects if p),
        "tech": sorted(tech),
        "people": sorted(people),
    }


def _parse_card_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw
    card = json.loads(raw)
    if not isinstance(card, dict):
        raise ValueError("card is not a JSON object")
    if not card.get("title") or not card.get("narrative"):
        raise ValueError("card missing title/narrative")
    card.setdefault("project", "")
    card.setdefault("outcome", "ongoing")
    for key in ("decisions", "facts", "tech", "people", "tags", "supersedes_hints"):
        if not isinstance(card.get(key), list):
            card[key] = []
    return card


def distill_session(ollama: Ollama, norm: dict, known: dict, meta: dict) -> dict:
    turns = norm["turns"]
    transcript = render_transcript(turns)

    if len(transcript) > SINGLE_PASS_CHARS:
        summaries = [
            ollama.chat(ollama.models.map, MAP_SYSTEM,
                        f"Conversation part {i + 1}:\n\n{chunk}", num_ctx=8192)
            for i, chunk in enumerate(chunk_transcript(turns))
        ]
        material = "Summaries of consecutive parts of one session:\n\n" + "\n\n---\n\n".join(summaries)
    else:
        material = "Full session transcript:\n\n" + transcript

    system = (
        CARD_SYSTEM
        .replace("<<PROJECTS>>", json.dumps(known["projects"]))
        .replace("<<TECH>>", json.dumps(known["tech"]))
        .replace("<<PEOPLE>>", json.dumps(known["people"]))
    )
    user = (
        f"Session metadata: source={norm['source']}, project_hint={norm.get('project_hint')}, "
        f"title_hint={norm.get('title_hint')}, date={norm.get('started_at')}\n\n{material}"
    )

    raw = ollama.chat(ollama.models.reduce, system, user, json_mode=True, num_ctx=16384)
    try:
        card = _parse_card_json(raw)
    except (json.JSONDecodeError, ValueError):
        raw = ollama.chat(ollama.models.reduce, system,
                          user + "\n\nReturn ONLY the JSON object, nothing else.",
                          json_mode=True, num_ctx=16384)
        card = _parse_card_json(raw)

    if not card["project"]:
        card["project"] = norm.get("project_hint") or "misc"

    return {
        "session_id": norm["session_id"],
        "prompt_version": PROMPT_VERSION,
        "models": meta,
        "created_at": _now(),
        "source": norm["source"],
        "started_at": norm.get("started_at"),
        "card": card,
    }


def distill_pending(
    config: Config,
    limit: int | None = None,
    force: bool = False,
    session_id: str | None = None,
    log=lambda msg: None,
) -> DistillReport:
    config.ensure_dirs()
    report = DistillReport()
    ollama = Ollama(config.models)

    available = ollama.available_models()
    for role in ("map", "reduce"):
        name = getattr(config.models, role)
        if not any(m == name or m.startswith(name + ":") for m in available):
            raise OllamaError(f"{role} model '{name}' not found in Ollama ({available})")

    with state.connect(config.db_path) as conn:
        rows = state.sessions_needing_cards(conn, force=force, session_id=session_id)
        if limit:
            rows = rows[:limit]

        known = gather_known(conn, config.cards_dir)
        meta = {"map": config.models.map, "reduce": config.models.reduce}

        for row in rows:
            sid = row["session_id"]
            norm = json.loads(Path(row["normalized_path"]).read_text())

            if row["text_chars"] < TRIVIAL_CHARS:
                state.upsert_card(conn, sid, None, PROMPT_VERSION, "trivial")
                conn.commit()
                report.trivial += 1
                continue

            log(f"distilling {sid} ({row['source']}, {row['text_chars']} chars)")
            try:
                entry = distill_session(ollama, norm, known, meta)
            except Exception as e:
                state.upsert_card(conn, sid, None, PROMPT_VERSION, "error", error=repr(e))
                conn.commit()
                report.errors.append((sid, repr(e)))
                continue

            out = config.cards_dir / f"{sid}.json"
            out.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
            state.upsert_card(conn, sid, out, PROMPT_VERSION, "ok")
            conn.commit()
            report.distilled += 1

            card = entry["card"]
            known["projects"] = sorted(set(known["projects"]) | {card["project"]})
            known["tech"] = sorted(set(known["tech"]) | set(card["tech"]))
            known["people"] = sorted(set(known["people"]) | set(card["people"]))

    return report


DIGEST_SYSTEM = """You maintain a rolling digest of one project in a personal knowledge base.
Given memory cards of the project's sessions in chronological order, return ONLY a JSON object:
  status: string, 2-4 sentences — where the project stands now
  key_decisions: array of strings — the decisions that shaped the project, with the why
  open_threads: array of strings — unfinished work, unresolved questions
  tech: array of strings — the project's stack
Keep it dense; this digest is the first thing read when resuming the project."""


def generate_digests(config: Config, project: str | None = None, log=lambda msg: None) -> list[str]:
    config.ensure_dirs()
    digests_dir = config.data_dir / "digests"
    digests_dir.mkdir(exist_ok=True)
    ollama = Ollama(config.models)

    by_project: dict[str, list[dict]] = {}
    for f in config.cards_dir.glob("*.json"):
        entry = json.loads(f.read_text())
        slug = entry["card"].get("project") or "misc"
        if project and slug != project:
            continue
        by_project.setdefault(slug, []).append(entry)

    written = []
    for slug, entries in sorted(by_project.items()):
        entries.sort(key=lambda e: e.get("started_at") or "")
        material = "\n\n---\n\n".join(
            f"[{e.get('started_at', '?')}] {e['card']['title']} (outcome: {e['card']['outcome']})\n"
            f"{e['card']['narrative']}\n"
            f"decisions: {json.dumps(e['card']['decisions'])}"
            for e in entries
        )
        log(f"digest for {slug} ({len(entries)} cards)")
        raw = ollama.chat(ollama.models.reduce, DIGEST_SYSTEM,
                          f"Project: {slug}\n\n{material}", json_mode=True, num_ctx=16384)
        digest = json.loads(raw)
        out = digests_dir / f"{slug}.json"
        out.write_text(json.dumps({
            "project": slug,
            "prompt_version": PROMPT_VERSION,
            "model": config.models.reduce,
            "created_at": _now(),
            "n_cards": len(entries),
            "digest": digest,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        written.append(slug)
    return written
