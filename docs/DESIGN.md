# Memory Capsule — Design

How the system works and why it is built this way. The original phased plan and
decision log live in [PLAN.md](../PLAN.md); this document describes the system as
built.

## Core idea

Raw agent session logs are ~95% noise: tool calls, file dumps, retries. The value
is not in indexing transcripts — it is in **distilling each session once** into a
structured card, then indexing only the distillate. Cards and digests on disk are
the source of truth; both databases are derived, rebuildable indexes.

## Architecture

```mermaid
flowchart TB
    subgraph Sources
        CC[Claude Code JSONL<br/>~/.claude/projects]
        CX[Codex JSONL<br/>~/.codex/sessions]
        CU[Custom folders<br/>markdown, text]
    end

    subgraph L1[Layer 1 - Ingest, no LLM]
        P[Parsers per source<br/>strip tool noise, keep dialogue]
        N[data/normalized/*.json]
        P --> N
    end

    subgraph L2[Layer 2 - Distill, Ollama]
        MAP[Map: chunk summaries<br/>small model]
        RED[Reduce: session card + entities<br/>large model]
        DIG[Project digests<br/>large model]
        MAP --> RED --> DIG
        CARDS[data/cards/*.json<br/>SOURCE OF TRUTH]
        RED --> CARDS
    end

    subgraph L3[Layer 3 - Knowledge]
        SQL[(SQLite catalog<br/>timeline, stats, state)]
        NEO[(Neo4j<br/>graph + fulltext + vectors)]
    end

    subgraph L4[Layer 4 - Serve]
        LIB[retrieval.py - core library]
        MCP[MCP server]
        API[REST API + Web UI]
        CLI[CLI]
        LIB --> MCP
        LIB --> API
        LIB --> CLI
    end

    Sources --> P
    N --> MAP
    CARDS --> NEO
    N --> SQL
    CARDS --> SQL
    SQL --> LIB
    NEO --> LIB
```

Key properties:

- **Idempotent everywhere.** Ingest tracks files by mtime+size+hash; the graph
  loader uses MERGE; `capsule index --rebuild` wipes and reloads from cards.
- **Versioned distillation.** Every card records the models and prompt version
  that produced it, so cards can be regenerated when models improve.
- **One retrieval implementation.** MCP, REST, and CLI are thin wrappers over
  `capsule/retrieval.py`, so agents and humans always see the same memory.

## The summary pyramid

```mermaid
flowchart BT
    T[Chunk summaries<br/>small model, transient] --> C[Session cards<br/>large model, stored]
    C --> D[Project digests<br/>rolling state of each project]
```

1. **Chunk summaries** — long transcripts are split (~16k chars); the small model
   summarizes each chunk. Never stored.
2. **Session cards** — the large model turns the transcript (or chunk summaries)
   into strict JSON: title, narrative, project, outcome, decisions with reasons,
   durable facts with scope, tech, people, tags, supersede hints.
3. **Project digests** — regenerated from all of a project's cards: current
   status, key decisions, open threads. Digests are for reading (focus mode, CV
   writing); cards and facts are for retrieval.

Sessions under 200 characters are marked trivial and get no card.

## Ontology

Deliberately small. All nodes carry a `project` property (or `scope: global` for
user-level facts) — that property, not graph structure, is what powers focus mode.

```mermaid
graph LR
    S[Session] -->|BELONGS_TO| P[Project]
    T[Task] -->|BELONGS_TO| P
    D[Decision] -->|BELONGS_TO| P
    D -->|DECIDED_IN| S
    F[Fact] -->|LEARNED_IN| S
    F -->|SUPERSEDES| F2[older Fact]
    S -->|USED| TE[Tech]
    P -->|USED| TE
    PE[Person] -->|INVOLVED_IN| S
```

Indexes: uniqueness constraints on Project.slug, Session.id, Tech.name,
Person.name; fulltext over Session title+narrative and Fact text+topic; 768-dim
cosine vector indexes over Session.embedding and Fact.embedding
(nomic-embed-text).

**Fact lifecycle.** Facts are `active` or `superseded`. The extractor emits
`supersedes_hints` when a session contradicts known facts; the loader converts
hints into review proposals (`data/supersedes_review.json`) surfaced in the web
UI. Nothing is retired automatically — the human confirms.

**Entity resolution.** Local models happily create "memory-capsule",
"Memory Capsule", and "the capsule project" as three entities. The extraction
prompt therefore receives the current canonical lists of projects, tech, and
people and must reuse exact names before inventing new ones. The known lists grow
during a distill run as new cards are accepted.

## Retrieval

Two stores, three capabilities, one home per query type:

| Query type | Home |
|---|---|
| Timeline, date/project filters, stats | SQLite |
| Keyword search | Neo4j fulltext (Lucene) |
| Semantic / paraphrase recall | Neo4j vector index |
| Relationships, focus mode, fact evolution | Neo4j graph |

Putting vectors inside Neo4j (rather than a separate vector store) means a
semantic hit on a Fact can walk directly to the session it came from, the
decisions around it, and any superseding fact — in one query.

```mermaid
sequenceDiagram
    participant U as Agent or user
    participant R as retrieval.search
    participant O as Ollama
    participant N as Neo4j

    U->>R: query, optional project filter
    R->>O: embed(query)
    O-->>R: vector (skipped if Ollama down)
    R->>N: vector search on facts + sessions
    R->>N: fulltext search on facts + sessions
    N-->>R: four ranked lists
    R->>R: reciprocal rank fusion, top-k
    R-->>U: mixed fact/session results
```

Retrieval is two-stage by design: search returns compact cards; the raw
transcript is fetched (`get_session(id, raw=true)`) only when a card is not
enough. This keeps agent token costs low.

**Focus mode** returns, in order: project digest (one screen), active facts
(global + project), decisions, recent sessions. That package is what an agent
needs to resume a project without noise from the others.

## Daily sync loop

```mermaid
sequenceDiagram
    participant L as launchd (daily)
    participant S as capsule sync
    participant O as Ollama
    participant DB as SQLite + Neo4j

    L->>S: run
    S->>S: ingest - parse new/changed session files
    S->>O: distill new sessions into cards
    S->>DB: index cards into graph + catalog
    S->>O: regenerate digests of touched projects
    S-->>L: log to data/logs/sync.log
```

## Trade-offs accepted

- **Neo4j is a server** the user must keep running; accepted for the graph +
  vector + browser combination in one free component.
- **Local-model distillation is the weakest link.** A bad card poisons retrieval.
  Mitigations: raw logs are never modified, cards are versioned and regenerable,
  and the distill command supports spot-checking before backfill.
- **No auth on the web UI** — it binds to 127.0.0.1 only, by design.
- **Frontend is plain HTML/CSS/JS** served by FastAPI: no build chain, no CDN,
  works fully offline. Revisit only if UI complexity outgrows it.
