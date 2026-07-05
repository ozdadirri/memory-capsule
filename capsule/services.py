"""Component status checks and start/stop actions for the Services page.

Everything is best-effort local process management: statuses are cheap probes
(sockets, launchctl, pgrep), actions shell out to macOS-native commands.
"""
import json
import socket
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from .config import Config, PROJECT_ROOT

PLIST = Path.home() / "Library" / "LaunchAgents" / "com.memory-capsule.sync.plist"
SYNC_LABEL = "com.memory-capsule.sync"
SYNC_LOG = PROJECT_ROOT / "data" / "logs" / "sync.log"
OLLAMA_APP = Path("/Applications/Ollama.app")
NEO4J_APP = Path("/Applications/Neo4j Desktop 2.app")


def _port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _run(cmd: list[str]) -> bool:
    return subprocess.run(cmd, capture_output=True).returncode == 0


def _ollama(config: Config) -> dict:
    base = config.models.base_url
    detail = base
    status = "stopped"
    available: list[str] = []
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=2) as resp:
            available = [m["name"] for m in json.loads(resp.read()).get("models", [])]
        status = "running"
        detail = f"{len(available)} models available at {base}"
    except OSError:
        pass
    return {"id": "ollama", "name": "Ollama (LLM runtime)", "status": status,
            "detail": detail, "actions": ["stop"] if status == "running" else ["start"],
            "available": available,
            "models": {"map": config.models.map, "reduce": config.models.reduce,
                       "extract": config.models.extract, "embed": config.models.embed}}


def _sqlite(config: Config) -> dict:
    from . import state
    if not config.db_path.exists():
        return {"id": "sqlite", "name": "SQLite (catalog)", "status": "stopped",
                "detail": "no catalog yet - run ingest", "actions": []}
    with state.connect(config.db_path) as conn:
        s = state.stats(conn)
    size_mb = config.db_path.stat().st_size / 1e6
    stats = {"sessions": s["sessions_total"]}
    stats.update({f"source: {k}": v for k, v in s["by_source"].items()})
    stats.update({f"cards {k}": v for k, v in s.get("cards", {}).items()})
    a, b = s["date_range"]
    return {"id": "sqlite", "name": "SQLite (catalog)", "status": "running",
            "detail": f"{config.db_path.name}, {size_mb:.1f} MB, "
                      f"{(a or '?')[:10]} to {(b or '?')[:10]}",
            "actions": [], "stats": stats}


def _neo4j(config: Config, driver=None) -> dict:
    u = urlparse(config.neo4j.uri)
    host, port = u.hostname or "localhost", u.port or 7687
    running = _port_open(host, port)
    out = {
        "id": "neo4j", "name": "Neo4j (knowledge graph)",
        "status": "running" if running else "stopped",
        "detail": f"{config.neo4j.uri}" + ("" if running else
                  " - start the instance in Neo4j Desktop"),
        "actions": [] if running else ["start"],
    }
    if running and driver is not None:
        try:
            stats: dict = {}
            r, _, _ = driver.execute_query(
                "MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY c DESC")
            for x in r:
                stats[x["l"]] = x["c"]
            r, _, _ = driver.execute_query("MATCH ()-[e]->() RETURN count(e) AS c")
            stats["relationships"] = r[0]["c"]
            out["stats"] = stats
        except Exception:
            pass
    return out


def get_sync_schedule() -> tuple[int, int]:
    import plistlib
    try:
        with open(PLIST, "rb") as f:
            cal = plistlib.load(f).get("StartCalendarInterval", {})
        return cal.get("Hour", 21), cal.get("Minute", 30)
    except OSError:
        return 21, 30


def set_sync_schedule(hour: int, minute: int) -> bool:
    import plistlib
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return False
    with open(PLIST, "rb") as f:
        p = plistlib.load(f)
    p["StartCalendarInterval"] = {"Hour": hour, "Minute": minute}
    with open(PLIST, "wb") as f:
        plistlib.dump(p, f)
    _run(["launchctl", "unload", str(PLIST)])
    return _run(["launchctl", "load", str(PLIST)])


def set_models(config: Config, mapping: dict[str, str]) -> None:
    """Persist model role changes to capsule.toml and apply them in-process."""
    import re
    path = config.config_path or Config.default_config_file()
    lines = path.read_text(encoding="utf-8").splitlines()
    in_models = False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            in_models = s.split("#", 1)[0].strip() == "[models]"
            continue
        if in_models:
            m = re.match(r"(\s*)(map|reduce|extract|embed)\s*=", line)
            if m and m.group(2) in mapping:
                comment = "  #" + line.split("#", 1)[1] if "#" in line else ""
                lines[i] = f'{m.group(1)}{m.group(2)} = "{mapping[m.group(2)]}"{comment}'
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for role, model in mapping.items():
        setattr(config.models, role, model)  # live config object, no restart needed


def _sync_job(config: Config) -> dict:
    loaded = _run(["launchctl", "list", SYNC_LABEL])
    running = _run(["pgrep", "-f", "capsule sync"])
    hour, minute = get_sync_schedule()
    last = ""
    if SYNC_LOG.is_file():
        ts = datetime.fromtimestamp(SYNC_LOG.stat().st_mtime)
        last = f"last activity {ts:%Y-%m-%d %H:%M}"
    if running:
        status, detail = "running", "sync in progress; " + last
    elif loaded:
        status, detail = "auto", f"auto-sync daily at {hour:02d}:{minute:02d}; " + last
    else:
        status, detail = "manual", "manual only (auto-sync off); " + last
    actions = ["run"]
    actions.append("disable auto" if loaded else "enable auto")
    sources = [{"name": "claude", "enabled": config.claude.enabled},
               {"name": "codex", "enabled": config.codex.enabled}]
    sources += [{"name": s.name, "enabled": s.enabled} for s in config.custom_sources]
    return {"id": "sync-job", "name": "Sync (manual, optional daily auto)",
            "status": status, "detail": detail, "actions": actions,
            "schedule": f"{hour:02d}:{minute:02d}",
            "sources": sources,
            "commands": [
                {"label": "sync now (all sources)",
                 "cmd": f"cd {PROJECT_ROOT} && .venv/bin/capsule sync"},
                {"label": "sync only some sources",
                 "cmd": f"cd {PROJECT_ROOT} && .venv/bin/capsule sync --source claude --source codex"},
                {"label": "turn auto-sync on", "cmd": f"launchctl load {PLIST}"},
                {"label": "turn auto-sync off", "cmd": f"launchctl unload {PLIST}"},
                {"label": "watch the log", "cmd": f"tail -f {SYNC_LOG}"},
                {"label": "check auto-sync state", "cmd": f"launchctl list {SYNC_LABEL}"},
            ]}


def _mcp() -> dict:
    cfg_file = Path.home() / ".claude.json"
    registered = False
    if cfg_file.is_file():
        try:
            registered = "memory-capsule" in json.loads(cfg_file.read_text()).get(
                "mcpServers", {})
        except json.JSONDecodeError:
            pass
    binary = PROJECT_ROOT / ".venv" / "bin" / "capsule-mcp"
    return {
        "id": "mcp", "name": "MCP server (agent access)",
        "status": "registered" if registered else "stopped",
        "detail": "spawned on demand by Claude Code" if registered
                  else "not registered - see commands below",
        "actions": ["test"],
        "commands": [
            {"label": "register with Claude Code (start)",
             "cmd": f"claude mcp add memory-capsule --scope user -- {binary}"},
            {"label": "unregister (stop)", "cmd": "claude mcp remove memory-capsule"},
            {"label": "check registration", "cmd": "claude mcp list"},
            {"label": "run by hand (stdio, Ctrl-C to quit)", "cmd": str(binary)},
        ],
    }


def _test_mcp() -> tuple[bool, str]:
    """Spawn capsule-mcp, do the MCP handshake, list tools, call one for real."""
    import asyncio

    async def run():
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=str(PROJECT_ROOT / ".venv" / "bin" / "capsule-mcp"))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool("list_projects", {})
                sample = result.content[0].text if result.content else ""
                names = ", ".join(t.name for t in tools.tools)
                return (f"handshake OK; {len(tools.tools)} tools ({names}); "
                        f"list_projects returned: {sample.replace(chr(10), ', ')}")

    try:
        message = asyncio.run(asyncio.wait_for(run(), timeout=30))
        return True, message
    except Exception as e:
        return False, f"MCP test failed: {e!r}"


def _web() -> dict:
    return {"id": "web", "name": "Web UI + REST API", "status": "running",
            "detail": "this server", "actions": []}


def list_services(config: Config, driver=None) -> list[dict]:
    return [_ollama(config), _neo4j(config, driver), _sqlite(config),
            _sync_job(config), _mcp(), _web()]


def perform(config: Config, service_id: str, action: str,
            payload: dict | None = None) -> tuple[bool, str]:
    if service_id == "ollama":
        if action == "start":
            if OLLAMA_APP.exists():
                ok = _run(["open", "-a", "Ollama"])
            else:
                subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                ok = True
            return ok, "starting Ollama"
        if action == "stop":
            subprocess.run(["osascript", "-e", 'quit app "Ollama"'], capture_output=True)
            subprocess.run(["pkill", "-x", "ollama"], capture_output=True)
            return True, "stopping Ollama"

    if service_id == "neo4j" and action == "start":
        if NEO4J_APP.exists():
            return _run(["open", "-a", "Neo4j Desktop 2"]), \
                "opened Neo4j Desktop — start the memory-capsule instance there"
        return False, "Neo4j Desktop not found in /Applications"

    if service_id == "sync-job":
        if action in ("enable", "enable auto"):
            return _run(["launchctl", "load", str(PLIST)]), "daily auto-sync enabled"
        if action in ("disable", "disable auto"):
            return _run(["launchctl", "unload", str(PLIST)]), "daily auto-sync disabled"
        if action == "run":
            cmd = [str(PROJECT_ROOT / ".venv" / "bin" / "capsule"), "sync"]
            selected = (payload or {}).get("sources") or []
            for name in selected:
                cmd += ["--source", str(name)]
            SYNC_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(SYNC_LOG, "a") as log:
                subprocess.Popen(cmd, cwd=PROJECT_ROOT, stdout=log, stderr=log,
                                 start_new_session=True)
            what = ", ".join(selected) if selected else "all sources"
            return True, f"sync started in background ({what})"

    if service_id == "mcp" and action == "test":
        return _test_mcp()

    return False, f"unknown action {service_id}/{action}"
