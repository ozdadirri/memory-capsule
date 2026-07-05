# Memory Capsule

A fully local, fully free personal memory system. It ingests your Claude Code and
Codex session logs (plus any folders of notes you point it at), distills them into
structured memory with local Ollama models, stores the knowledge in SQLite and a
Neo4j graph, and serves it back three ways: a web UI, a CLI, and an MCP server so
your coding agents can query your own past.

Ask "have I solved this before?", scope an agent to a single project without noise
from the others, pull a timeline of shipped work for a CV, or chat with your whole
history — all offline, nothing leaves your machine.

![Memory Capsule web UI](images/demo.jpeg)

```mermaid
flowchart LR
    A[Claude Code<br/>sessions] --> I[Ingest]
    B[Codex<br/>sessions] --> I
    C[Custom folders<br/>notes, Drive sync] --> I
    I --> D[Distill<br/>Ollama map-reduce]
    D --> K[(SQLite catalog +<br/>Neo4j graph)]
    K --> W[Web UI]
    K --> M[MCP server<br/>for agents]
    K --> CLI[CLI]
```

## Features

- **Session cards** — every session becomes a structured card: title, narrative,
  decisions with reasons, durable facts, tech used, outcome.
- **Knowledge graph** — Projects, Sessions, Facts, Decisions, Tech, and People as
  Neo4j nodes with typed relationships, fulltext and vector indexes.
- **Hybrid search** — semantic (embeddings) + keyword (fulltext), fused by
  reciprocal rank; degrades to keyword-only when Ollama is down.
- **Focus mode** — a compact context package per project (digest, facts,
  decisions, recent sessions) that blocks noise from other projects.
- **Fact lifecycle** — facts can be superseded or retired; conflicts go to a
  review queue, never auto-applied.
- **MCP server** — `focus`, `search`, `facts`, `get_session`, `timeline`,
  `list_projects` available inside every Claude Code session.
- **Web UI** — search, per-project focus, timeline with markdown export (CV
  mode), facts browser, chat with your memory, and a services console with
  status, start/stop, model switching, and sync scheduling.
- **Sync on your terms** — manual sync by default, with per-source selection
  (Claude Code, Codex, or any custom folder); optional daily auto-sync toggle.

## Requirements

All free:

- macOS, Python 3.11+
- [Ollama](https://ollama.com) with a small and a large chat model plus an
  embedding model (defaults: `qwen3.5:9b`, `qwen3.6:27b`, `nomic-embed-text`)
- [Neo4j](https://neo4j.com) Community — Desktop app or Docker

## Quickstart

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e .

.venv/bin/capsule init          # writes capsule.toml — edit sources/models there
.venv/bin/capsule ingest        # parse session logs into normalized records
.venv/bin/capsule distill       # generate memory cards (needs Ollama)
.venv/bin/capsule index         # load cards into Neo4j (needs Neo4j)
.venv/bin/capsule digest        # per-project rolling digests
.venv/bin/capsule serve         # web UI at http://127.0.0.1:8765
```

Register the MCP server so agents can use your memory:

```bash
claude mcp add memory-capsule --scope user -- $(pwd)/.venv/bin/capsule-mcp
```

Everyday use after setup: `capsule sync` does ingest → distill → index → digest
in one command (the daily launchd job runs exactly this).

## CLI reference

| Command | Purpose |
|---|---|
| `capsule init` / `capsule config` | Create / show configuration |
| `capsule ingest` | Parse new or changed session files |
| `capsule distill` | Generate memory cards via Ollama |
| `capsule index` | Load cards into the Neo4j graph (`--rebuild` wipes first) |
| `capsule digest` | Regenerate per-project digests |
| `capsule sync` | All of the above, incrementally |
| `capsule search "query"` | Hybrid search from the terminal |
| `capsule focus <project>` | Print a project context package |
| `capsule facts` / `capsule timeline` | Browse facts / chronological sessions |
| `capsule serve` | Web UI + REST API |
| `capsule stats` | Catalog statistics |

## Documentation

- [docs/DESIGN.md](docs/DESIGN.md) — architecture, ontology, and pipeline design
  with diagrams
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — how to start, stop, and troubleshoot
  every component
- [docs/API.md](docs/API.md) — REST API reference and how to extend the backend
- [PLAN.md](PLAN.md) — the original build plan and decision log

## Privacy

Session logs contain everything you ever typed to your coding agents. Memory
Capsule never sends data anywhere: models run in Ollama on localhost, both
databases are local, and the web UI binds to 127.0.0.1 without auth by design.
Treat the `data/` directory and your Neo4j instance as sensitive.
