# Memory Capsule — Operations

How to start, stop, and troubleshoot every component. The Services page in the
web UI (http://127.0.0.1:8765/#services) can do most of this with buttons; this
document is the command-line equivalent and the fallback when the UI is down.

All commands assume the project root:

```bash
cd ~/Dev/memory-capsule
```

## The short version

```bash
# start everything
open -a Ollama                          # or: ollama serve
open -a "Neo4j Desktop 2"               # start the memory-capsule instance in the app
.venv/bin/capsule serve                 # web UI at http://127.0.0.1:8765

# stop everything
pkill -f "capsule serve"                # web UI
osascript -e 'quit app "Ollama"'        # Ollama
# stop the Neo4j instance inside Neo4j Desktop
```

Component status at a glance: open the Services page, or run
`.venv/bin/capsule stats` (catalog) and check ports 11434 (Ollama), 7687/7474
(Neo4j), 8765 (web UI).

## Web UI + REST API

| Action | Command |
|---|---|
| Start (foreground) | `.venv/bin/capsule serve` |
| Start (background) | `nohup .venv/bin/capsule serve > data/logs/serve.log 2>&1 &` |
| Start on another port | `.venv/bin/capsule serve --port 9000` |
| Stop | `pkill -f "capsule serve"` |
| Check | `curl -s http://127.0.0.1:8765/api/stats` |
| Logs | `tail -f data/logs/serve.log` |

Requires Neo4j running (fails at startup otherwise). Ollama is optional at
runtime: without it, search degrades to keyword-only and chat is unavailable.

## Ollama (LLM runtime)

| Action | Command |
|---|---|
| Start (app) | `open -a Ollama` |
| Start (headless) | `ollama serve` |
| Stop | `osascript -e 'quit app "Ollama"'` then `pkill -x ollama` |
| Check | `curl -s http://localhost:11434/api/tags` |
| List models | `ollama list` |

Models in use are set in `capsule.toml` under `[models]`, or from the Services
page (persists to the same file, applies without restart).

## Neo4j (knowledge graph)

Managed through the Neo4j Desktop app: open **Neo4j Desktop 2**, start or stop
the **memory-capsule** instance there. Desktop instances cannot be started
headlessly from the terminal.

| Action | Command |
|---|---|
| Open the app | `open -a "Neo4j Desktop 2"` |
| Check bolt port | `nc -z localhost 7687 && echo up` |
| Browse the graph | open http://localhost:7474 (user `neo4j`) |

Credentials live in `capsule.toml` under `[neo4j]` (or the `NEO4J_PASSWORD` env
var). The graph is derived state: if it is ever wrong or lost, rebuild it with
`.venv/bin/capsule index --rebuild`.

## Sync (manual by default, optional daily auto-sync)

`capsule sync` runs ingest → distill → index → digests. By default sync is
**manual**: run it from the terminal or the Services page (which also lets you
pick which sources to include). Daily auto-sync via launchd is an opt-in toggle,
off by default; the time is configurable from the Services page or the plist.

| Action | Command |
|---|---|
| Sync now (all sources) | `.venv/bin/capsule sync` |
| Sync selected sources | `.venv/bin/capsule sync --source claude --source codex` (repeatable; also accepts custom source names) |
| Turn auto-sync on | `launchctl load ~/Library/LaunchAgents/com.memory-capsule.sync.plist` |
| Turn auto-sync off | `launchctl unload ~/Library/LaunchAgents/com.memory-capsule.sync.plist` |
| Check auto-sync state | `launchctl list com.memory-capsule.sync` |
| Watch the log | `tail -f data/logs/sync.log` |

A sync needs Ollama and Neo4j up; a failed sync is harmless and the next run
picks up where it left off (ingest state and card status live in SQLite).

## MCP server (agent access)

Not a daemon — Claude Code spawns `capsule-mcp` on demand over stdio. The code
is `capsule/mcp_server.py`; each `@mcp.tool()` function is one tool, and its
docstring is the description agents read.

| Action | Command |
|---|---|
| Register (start) | `claude mcp add memory-capsule --scope user -- ~/Dev/memory-capsule/.venv/bin/capsule-mcp` |
| Unregister (stop) | `claude mcp remove memory-capsule` |
| Check | `claude mcp list` |

### Testing the MCP server

Four ways, quickest first:

1. **Services page** → MCP card → **test**. Spawns a fresh server, performs the
   real MCP handshake, lists tools, and calls `list_projects`. Same via curl:

   ```bash
   curl -X POST http://localhost:8765/api/services/mcp/test
   ```

2. **Claude Code's own view**: `claude mcp list` — a "Connected" check mark
   means Claude Code spawned and handshook the server successfully.

3. **Raw probe, zero dependencies** — pipe an `initialize` request straight in
   and expect a JSON reply containing `"serverInfo"`:

   ```bash
   echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' \
     | ~/Dev/memory-capsule/.venv/bin/capsule-mcp 2>/dev/null | head -1
   ```

4. **MCP Inspector** (interactive browser UI; best when developing new tools).
   Requires Node.js, which is not otherwise used by this project:

   ```bash
   brew install node          # once
   npx @modelcontextprotocol/inspector ~/Dev/memory-capsule/.venv/bin/capsule-mcp
   ```

Pitfalls seen in practice:

- **Do not point inspectors at `capsule/mcp_server.py`** — it dies on startup
  ("Connection closed"): the file uses package-relative imports and would run
  under the wrong Python. Always use the `.venv/bin/capsule-mcp` binary, or
  equivalently `.venv/bin/python -m capsule.mcp_server`.
- **Third-party VS Code "MCP Inspector" extensions** may fail with
  `-32602 Invalid request parameters` during initialize: a protocol version
  mismatch between an outdated extension and the current MCP SDK. The server is
  fine if test 1 or 2 passes; use the official `npx` inspector instead.
- The handshake succeeds without Neo4j, but tool calls need it (and `search`
  works best with Ollama up).

## SQLite catalog

No process to manage — it is the file `data/capsule.db`.

```bash
.venv/bin/capsule stats                              # summary
sqlite3 data/capsule.db "SELECT * FROM cards;"        # inspect directly
```

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `capsule serve` exits immediately | Neo4j not running — start the instance in Neo4j Desktop |
| Search returns keyword-only results | Ollama down — start it; embeddings resume automatically |
| Distill errors `empty response from <model>` | Model missing from Ollama (`ollama list`) or thinking-mode issue; re-run `capsule distill` — errored sessions are retried |
| Chat very slow | Normal: the large model answers locally; first call after idle also loads the model into memory |
| Graph looks wrong or duplicated | `capsule index --rebuild` — wipes and reloads from cards |
| A bad fact keeps appearing | Facts page → retire it; or the supersedes review queue at the bottom of that page |
| Everything broken beyond repair | Delete `data/capsule.db` and `data/normalized/`, keep `data/cards/`, re-run `capsule ingest && capsule index --rebuild` |

## What is safe to delete

- `data/capsule.db`, `data/normalized/` — regenerated by `capsule ingest`
- the entire Neo4j database — regenerated by `capsule index --rebuild`
- `data/digests/` — regenerated by `capsule digest`
- `data/cards/` — **NOT safe**: regenerating costs a full re-distill of all
  history and results may differ; treat cards as the primary data to back up
