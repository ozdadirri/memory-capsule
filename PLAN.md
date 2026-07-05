# Memory Capsule — Design Plan

Personal memory system that ingests all Claude Code / Codex sessions, distills them
into structured knowledge, and serves it back to coding agents (via MCP) and to the
user (web UI + CLI) — for dev work, CV/cover-letter writing, and general life recall.

**Constraints:** 100% free and local. Ollama for all LLM work. Neo4j Community
Edition + SQLite for storage. No cloud services.

---

## 1. Architecture

```
Layer 1: INGEST      Raw JSONL sessions → normalized records (no LLM)
Layer 2: DISTILL     Ollama map-reduce → summary pyramid (cards + digests) + entities
Layer 3: KNOWLEDGE   SQLite (catalog) + Neo4j (graph + fulltext + vectors)
Layer 4: SERVE       core library → MCP server + REST API → web frontend + CLI
```

**Source of truth = cards/digests as JSON on disk.** Both stores are derived,
rebuildable indexes. Every card stores the model+prompt version that made it.

### Data sources
- Claude Code: `~/.claude/projects/<project-slug>/<session-uuid>.jsonl`
- Codex: `~/.codex/sessions/` (date-nested JSONL; verify format in Phase 1)
- Incremental ingest: processed-file tracking (path + mtime + hash) in SQLite;
  daily launchd job only touches new/changed files.

### Ingest normalization
Strip tool-call noise; keep user messages, assistant text, session metadata
(project, timestamps, cwd, git branch). One record schema for both sources:
`{session_id, source, project_hint, started_at, ended_at, turns: [{role, text, ts}]}`

---

## 2. Summary pyramid (Layer 2)

1. **Chunk summaries** — `qwen3.5:9b` map phase over ~6–8k-token chunks; transient,
   not stored.
2. **Session cards** — `qwen3.6:27b` reduce phase; the workhorse level (schema §5).
3. **Project digests** — `qwen3.6:27b`; rolling "state of this project" summary
   (current status, key decisions, open threads), regenerated whenever a project
   accumulates N new sessions (start N=5). Stored on disk like cards.

Digests are for **reading** (focus mode, CV writing); cards/facts are for
**retrieval**. Digests are not embedded; facts and card narratives are.

---

## 3. Knowledge layer: 2 stores, 3 capabilities, one home per query type

| Query type | Home |
|---|---|
| Timeline, date/project filters, stats | SQLite |
| Keyword search | Neo4j fulltext (Lucene) |
| Semantic / paraphrase recall | Neo4j vector index (nomic-embed-text, 768-dim) |
| Relationships, focus mode, fact evolution | Neo4j graph |

**SQLite = catalog:** ingestion state, `sessions`, `cards` (date, project, outcome,
tags, card_version, paths). SQL owns tabular queries.

**Neo4j = knowledge:** ontology (§4), fulltext indexes, embeddings as node
properties on `Fact` and `Session` (narrative). No third vector store — a semantic
hit on a Fact walks directly to its session, decisions, and SUPERSEDES chain in one
Cypher query; a standalone vector DB would return disembodied chunks.

### Decisions log
| Decision | Rationale |
|---|---|
| Two stores, not three | Vector store folded into Neo4j native vector index; avoids sync drift and re-joining semantic hits to graph context by hand. |
| SQLite kept alongside Neo4j | Needed for pipeline state anyway; SQL beats Cypher for timeline/stats/filter queries (CV use case). |
| Embeddings from day 1 (revised from "defer") | User confirmed semantic recall as a required capability; nomic-embed-text already pulled. Embed facts + card narratives only — never raw transcripts, not digests. |
| Distill first, index the distillate | Raw transcripts are ~95% noise; indexing them gives garbage neighbors. |
| Scoping = filtering, not graph structure | Focus mode is a `project` property filter / subgraph projection + global facts. Graph is for SUPERSEDES chains, cross-project traversal, hierarchy. |
| Entity registry for resolution | Local LLMs duplicate entities ("memory-capsule" vs "Memory Capsule"). Extraction prompt receives canonical entity lists; match-before-create. Designed in from day 1. |
| Cards store model+prompt version | Bad distillation poisons retrieval; versioning makes re-runs targeted and safe. |

### Model assignments (Ollama, localhost:11434)
| Model | Role |
|---|---|
| `qwen3.5:9b` | Map phase: chunk summaries (bulk, speed matters) |
| `qwen3.6:27b` | Reduce: session cards, project digests, entity/relation extraction (quality matters, offline) |
| `gemma4:12b` | Optional extraction cross-check; otherwise idle |
| `nomic-embed-text` | Embeddings for Neo4j vector index |

---

## 4. Ontology (keep brutally small — resist expansion)

### Node labels & key properties
- `Project {name*, slug*, status, description, started, source_dirs[]}`
- `Task {title*, project, status, created}` — significant work items, not micro-todos
- `Session {id*, source, project, started_at, title, narrative, outcome, card_version, raw_path, embedding}`
- `Decision {text*, why, date, project}`
- `Fact {text*, scope: global|project, topic, confidence, first_seen, status: active|superseded, embedding}`
- `Tech {name*}` — tools, languages, frameworks
- `Person {name*}`

All nodes carry `project` (or `scope: global` for Facts like user preferences) —
this powers focus mode.

### Relationships
- `(Task|Session|Decision)-[:BELONGS_TO]->(Project)`
- `(Session)-[:PART_OF]->(Task)`
- `(Fact)-[:LEARNED_IN]->(Session)`
- `(Decision)-[:DECIDED_IN]->(Session)`
- `(Session|Project)-[:USED]->(Tech)`
- `(Fact)-[:SUPERSEDES]->(Fact)` — old fact gets `status: superseded`
- `(Task)-[:DEPENDS_ON]->(Task)`
- `(Person)-[:INVOLVED_IN]->(Project|Session)`
- `(any)-[:RELATES_TO]->(any)` — escape hatch, use sparingly

### Constraints & indexes (run once at setup)
```cypher
CREATE CONSTRAINT project_slug IF NOT EXISTS FOR (p:Project) REQUIRE p.slug IS UNIQUE;
CREATE CONSTRAINT session_id  IF NOT EXISTS FOR (s:Session) REQUIRE s.id IS UNIQUE;
CREATE CONSTRAINT tech_name   IF NOT EXISTS FOR (t:Tech) REQUIRE t.name IS UNIQUE;
CREATE CONSTRAINT person_name IF NOT EXISTS FOR (p:Person) REQUIRE p.name IS UNIQUE;
CREATE FULLTEXT INDEX card_search IF NOT EXISTS
  FOR (s:Session) ON EACH [s.title, s.narrative];
CREATE FULLTEXT INDEX fact_search IF NOT EXISTS
  FOR (f:Fact) ON EACH [f.text, f.topic];
CREATE VECTOR INDEX fact_embedding IF NOT EXISTS
  FOR (f:Fact) ON (f.embedding)
  OPTIONS {indexConfig: {`vector.dimensions`: 768, `vector.similarity_function`: 'cosine'}};
CREATE VECTOR INDEX session_embedding IF NOT EXISTS
  FOR (s:Session) ON (s.embedding)
  OPTIONS {indexConfig: {`vector.dimensions`: 768, `vector.similarity_function`: 'cosine'}};
```

---

## 5. Session card schema (27B output, strict JSON)

```json
{
  "title": "one line",
  "narrative": "5-10 sentence account of what happened and why",
  "project": "canonical-project-slug",
  "outcome": "shipped | abandoned | ongoing | learning",
  "decisions": [{"text": "...", "why": "..."}],
  "facts": [{"text": "...", "scope": "global|project", "topic": "..."}],
  "tech": ["docker", "neo4j"],
  "people": [],
  "tags": ["dev", "cv", "personal"],
  "supersedes_hints": ["any prior fact this contradicts, quoted"]
}
```

Extraction prompt requirements:
1. Receives **current canonical entity lists** (projects, tech, people); must reuse
   exact existing names before inventing new ones.
2. Facts must be durable ("rate limit is 100/min", "prefers pytest") — not
   session-transient trivia.
3. `supersedes_hints` feed a second pass: fulltext search over existing Facts →
   proposed SUPERSEDES edges → review queue (automate later when trusted).

---

## 6. Serving layer

One **core Python library** (`capsule/`) implements retrieval; three thin consumers
share it: MCP server, REST API, CLI. Query routing per §3 table — consumers never
know there are two databases.

### Focus mode (the headline feature)
`focus(project)` returns, in order: project digest (one screen) → active facts
(global + project) → recent session cards → open tasks.
```cypher
MATCH (p:Project {slug: $slug})<-[:BELONGS_TO]-(n)
OPTIONAL MATCH (n)<-[:LEARNED_IN|DECIDED_IN]-(d)
WITH collect(n) + collect(d) AS local
MATCH (g:Fact {scope: 'global', status: 'active'})
RETURN local, collect(g) AS global_facts
```

### MCP server (stdio, Python `mcp` package)
- `focus(project)` — context package above, compact markdown
- `search(query, project?)` — hybrid: vector + fulltext, merged/deduped, cards returned
- `facts(topic?, scope?)` — active facts only (SUPERSEDES-aware)
- `get_session(id)` — full card; `raw` flag pages into original JSONL
- `timeline(project?, from?, to?)` — chronological (CV use case; SQLite-backed)

Two-stage retrieval discipline: search returns cards (dense, cheap); drill into raw
JSONL only when the card is insufficient.

### Web frontend
**FastAPI** serves the REST API + a static **React (Vite)** SPA. Free, local
(`localhost`), no build treadmill — plain Vite, no framework-of-the-week. Pages:

- **Search** — hybrid search box; results as cards with project/date/outcome chips;
  click-through to full card → raw transcript viewer (paged)
- **Focus** — per-project view: digest up top, facts, timeline of sessions,
  open tasks; this is the "block all other noise" mode for the human
- **Timeline** — chronological across projects with filters (CV mode; export
  selected range as markdown)
- **Facts** — browser with topic filter and SUPERSEDES history chains; the
  review queue for proposed SUPERSEDES edges lives here
- **Chat** — "chat with your memory": Ollama (27B) + hybrid retrieval, answers
  grounded in cards with links back to sources
- **Graph** — link out to Neo4j Browser (localhost:7474) rather than rebuilding
  graph viz; embed later only if link-out proves clunky

### CLI + automation
`capsule ingest | distill | search | focus | facts | stats | serve`.
Daily launchd job: ingest → distill → index new sessions.

---

## 7. Build phases

**Phase 1 — Ingest (no LLM, no Neo4j).** Parser for both JSONL formats →
normalized records + SQLite state tracking.
*Accept:* `capsule ingest` finds all sessions, prints count/projects/date-range,
idempotent on re-run.

**Phase 2 — Distill.** Map-reduce pipeline (9B/27B) → cards as JSON on disk.
*Accept:* spot-check 10 cards for quality **before** full backfill; then backfill
all history; project digests generated.

**Phase 3 — Index.** Neo4j Community (Docker) + loader upserting cards into
ontology; entity registry; embeddings + vector indexes; SUPERSEDES review list;
SQLite catalog tables.
*Accept:* focus-mode query returns sensible package; hybrid search beats
keyword-only on 5 test paraphrase queries; Neo4j Browser shows non-sludgy graph.

**Phase 4 — Serve.** Core library + MCP server + CLI + launchd job.
*Accept:* fresh Claude Code session answers "have I solved X before?" via MCP.

**Phase 5 — Frontend.** FastAPI + React SPA, pages per §6.
*Accept:* search, focus, timeline, facts, chat all usable in browser; SUPERSEDES
review queue works end-to-end.

**Stack:** Python 3.12+, `uv`, `neo4j` driver, `ollama` client, `mcp`, `fastapi`,
`click`; React + Vite (TypeScript). Neo4j via `docker run neo4j:community`.

---

## 8. Open questions (decide when reached)

- Cards on disk: git-track? (Leaning yes — regeneration diffs visible.)
- Personal/life sessions: life-areas as Project nodes (leaning) vs global-only tags.
- SUPERSEDES: review queue first, automate when trusted.
- Codex session format field names — verify against real files in Phase 1.
- Frontend auth: none (localhost-only) unless it ever leaves the machine.
