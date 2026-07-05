"""MCP server exposing the memory to Claude Code / Codex sessions (stdio)."""
import json

from mcp.server.fastmcp import FastMCP

from .retrieval import Retriever, format_results

mcp = FastMCP("memory-capsule")


def _r() -> Retriever:
    return Retriever()


@mcp.tool()
def focus(project: str) -> str:
    """Get the full context package for one project: digest, facts, decisions,
    recent sessions. Call this first when starting work on a known project.
    Use list_projects to see valid slugs."""
    with _r() as r:
        return r.focus(project)


@mcp.tool()
def search(query: str, project: str = "") -> str:
    """Hybrid semantic + keyword search over all remembered facts and past
    sessions. Use for questions like 'have I solved X before?'. Optionally
    restrict to one project slug."""
    with _r() as r:
        return format_results(r.search(query, project=project or None))


@mcp.tool()
def facts(topic: str = "", scope: str = "") -> str:
    """List active remembered facts, optionally filtered by topic substring or
    scope ('global' for user preferences, 'project' for project facts)."""
    with _r() as r:
        rows = r.facts(topic=topic or None, scope=scope or None)
    if not rows:
        return "No facts."
    return "\n".join(f"- [{x['scope']}/{x.get('project') or '-'}] {x['text']}" for x in rows)


@mcp.tool()
def get_session(session_id: str, raw: bool = False) -> str:
    """Get the memory card of one past session by id; raw=True additionally
    returns the (truncated) transcript."""
    with _r() as r:
        return json.dumps(r.get_session(session_id, raw=raw), ensure_ascii=False, indent=1)


@mcp.tool()
def timeline(project: str = "", date_from: str = "", date_to: str = "") -> str:
    """Chronological list of sessions (dates ISO, e.g. 2026-07-01). Useful for
    'what did I work on in June' or assembling CV material."""
    with _r() as r:
        rows = r.timeline(project=project or None,
                          date_from=date_from or None, date_to=date_to or None)
    if not rows:
        return "No sessions."
    return "\n".join(
        f"- {(x['started_at'] or '?')[:10]} [{x.get('project')}] "
        f"{x.get('title') or x.get('title_hint') or x['session_id']}"
        f" ({x.get('outcome', x.get('card_status'))})"
        for x in rows)


@mcp.tool()
def list_projects() -> str:
    """List all known project slugs in memory."""
    with _r() as r:
        return "\n".join(r.projects()) or "No projects."


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
