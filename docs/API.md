# Memory Capsule — REST API

The backend and frontend are served by one process: `.venv/bin/capsule serve`
(default `http://127.0.0.1:8765`). The UI lives at `/`, all endpoints under the
`/api/...` prefix. There is no auth — the server binds to localhost only.

Interactive documentation with schemas and a try-it-out button is always
available at **http://localhost:8765/docs** (FastAPI Swagger UI, auto-generated
from the code, so it never goes stale).

## Endpoints

### Memory

| Method | Path | Purpose | Example |
|---|---|---|---|
| GET | `/api/stats` | Catalog + graph counts | `http://localhost:8765/api/stats` |
| GET | `/api/projects` | Known project slugs | `http://localhost:8765/api/projects` |
| GET | `/api/search` | Hybrid semantic + keyword search. Params: `q` (required), `project` | `http://localhost:8765/api/search?q=neo4j&project=memory-capsule` |
| GET | `/api/focus/{project}` | Context package: digest, facts, decisions, recent sessions | `http://localhost:8765/api/focus/memory-capsule` |
| GET | `/api/facts` | Active facts. Params: `topic` (substring), `scope` (`global`/`project`) | `http://localhost:8765/api/facts?scope=global` |
| GET | `/api/timeline` | Sessions chronologically. Params: `project`, `date_from`, `date_to` (ISO) | `http://localhost:8765/api/timeline?project=test` |
| GET | `/api/session/{id}` | One session's card. Param: `raw=true` adds the transcript | `http://localhost:8765/api/session/abc123?raw=true` |
| POST | `/api/chat` | Answer a question from memory. Body: `{"question": "...", "project": null}` | slow: local large model |

### Fact lifecycle

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/supersedes` | Pending supersede proposals for review |
| POST | `/api/facts/retire` | Retire a fact. Body: `{"text": "<exact fact text>"}` |

### Services and settings

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/services` | Status of every component (Ollama, Neo4j, SQLite, sync, MCP, web) |
| POST | `/api/services/{id}/{action}` | Perform an action, e.g. `ollama/start`, `mcp/test`, `sync-job/run`. Optional body for sync: `{"sources": ["codex"]}` |
| POST | `/api/config/models` | Switch Ollama models per role. Body: any of `{"map": "...", "reduce": "...", "extract": "...", "embed": "..."}` — persists to capsule.toml |
| POST | `/api/config/sync-schedule` | Change auto-sync time. Body: `{"time": "HH:MM"}` |

Quick sanity test:

```bash
curl http://localhost:8765/api/stats
```

## Changing the backend

Layering rule: routes are thin, logic is shared.

- `capsule/api.py` — HTTP layer only: routes, request models, status codes.
  All endpoints are defined inside `create_app()`.
- `capsule/retrieval.py` — the actual memory logic (`Retriever` class). The MCP
  server and CLI call the same methods, so new capabilities added here become
  available to agents and the terminal for free.
- `capsule/services.py` — services page logic: status probes and actions.

Adding an endpoint follows the existing shape:

```python
# in create_app(), capsule/api.py

@app.get("/api/outcomes")                      # query params are function args
def api_outcomes(project: str | None = None):
    return retriever.some_new_method(project)  # logic lives in retrieval.py

class MyBody(BaseModel):                       # POST bodies are pydantic models
    name: str

@app.post("/api/something")
def api_something(req: MyBody):
    ...
```

Apply changes by restarting the server, or develop with auto-reload:

```bash
# restart
pkill -f "capsule serve" && .venv/bin/capsule serve

# or auto-reload on every save while developing
.venv/bin/uvicorn capsule.api:app --factory --port 8765 --reload
```

After a change, confirm it on http://localhost:8765/docs — the new endpoint
appears there automatically.

## Extending the MCP server

Agent-facing tools live in `capsule/mcp_server.py` — one decorated function per
tool; the docstring is the description agents use to decide when to call it:

```python
@mcp.tool()
def my_tool(arg: str) -> str:
    """One-line description agents read when choosing tools."""
    with Retriever() as r:
        return ...
```

Keep logic in `retrieval.py` (shared with REST and CLI) and formatting in the
tool. No re-registration needed after edits: Claude Code spawns a fresh
`capsule-mcp` per session, so the next session picks up changes automatically.
Testing options are in [OPERATIONS.md](OPERATIONS.md#testing-the-mcp-server).
