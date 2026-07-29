import click

from capsule.config import Config, DEFAULT_CONFIG_TOML
from capsule import ingest as ingest_mod
from capsule import state


@click.group()
def main():
    """Memory Capsule — personal memory from coding-agent sessions."""


@main.command()
@click.option("--force", "overwrite", is_flag=True, help="Overwrite an existing capsule.toml.")
def init(overwrite: bool):
    """Write a default capsule.toml config file."""
    target = Config.default_config_file()
    if target.exists() and not overwrite:
        raise click.ClickException(f"{target} already exists (use --force to overwrite).")
    target.write_text(DEFAULT_CONFIG_TOML, encoding="utf-8")
    click.echo(f"wrote {target}")


@main.command("config")
def show_config():
    """Show the effective configuration."""
    cfg = Config.load()
    click.echo(f"config file: {cfg.config_path or '(defaults — run `capsule init`)'}")
    click.echo(f"data dir:    {cfg.data_dir}")
    for name, spec in (("claude", cfg.claude), ("codex", cfg.codex)):
        mark = "on " if spec.enabled else "off"
        click.echo(f"source {mark}  {name:<12} {spec.path}")
    for src in cfg.custom_sources:
        mark = "on " if src.enabled else "off"
        click.echo(f"source {mark}  {src.name:<12} {src.path}  {src.include}")
    m = cfg.models
    click.echo(f"models ({m.provider} @ {m.base_url})")
    click.echo(f"  map={m.map}  reduce={m.reduce}  extract={m.extract}  embed={m.embed}")
    click.echo(f"neo4j:       {cfg.neo4j.uri} (user={cfg.neo4j.user})")


@main.command()
@click.option("--force", is_flag=True, help="Re-parse all files even if unchanged.")
def ingest(force: bool):
    """Scan all enabled sources and ingest new/changed files."""
    cfg = Config.load()
    report = ingest_mod.ingest_all(cfg, force=force)
    click.echo(f"scanned:   {report.scanned}")
    click.echo(f"ingested:  {report.ingested}")
    click.echo(f"unchanged: {report.skipped_unchanged}")
    click.echo(f"empty:     {report.empty}")
    if report.errors:
        click.echo(f"errors:    {len(report.errors)}")
        for path, err in report.errors:
            click.echo(f"  {path}: {err}")


@main.command()
@click.option("--limit", type=int, default=None, help="Distill at most N sessions.")
@click.option("--force", is_flag=True, help="Re-distill even sessions that already have cards.")
@click.option("--session", "session_id", default=None, help="Distill one specific session id.")
def distill(limit, force, session_id):
    """Generate memory cards for sessions that need them (requires Ollama running)."""
    from . import distill as distill_mod

    cfg = Config.load()
    report = distill_mod.distill_pending(
        cfg, limit=limit, force=force, session_id=session_id, log=click.echo
    )
    click.echo(f"distilled: {report.distilled}")
    click.echo(f"trivial:   {report.trivial}")
    if report.errors:
        click.echo(f"errors:    {len(report.errors)}")
        for sid, err in report.errors:
            click.echo(f"  {sid}: {err}")


@main.command()
@click.option("--project", default=None, help="Regenerate the digest for one project only.")
def digest(project):
    """Generate rolling per-project digests from cards (requires Ollama running)."""
    from . import distill as distill_mod

    cfg = Config.load()
    written = distill_mod.generate_digests(cfg, project=project, log=click.echo)
    click.echo(f"digests written: {', '.join(written) or 'none'}")


@main.command()
@click.option("--rebuild", is_flag=True, help="Wipe the graph and reload everything from cards.")
def index(rebuild):
    """Load cards into the Neo4j knowledge graph (requires Neo4j + Ollama running)."""
    from . import graph as graph_mod

    cfg = Config.load()
    report = graph_mod.index_cards(cfg, rebuild=rebuild, log=click.echo)
    click.echo(f"cards loaded: {report.cards_loaded}")
    click.echo(f"facts: {report.facts}  decisions: {report.decisions}")
    if report.supersede_proposals:
        click.echo(f"SUPERSEDES proposals for review: {report.supersede_proposals} "
                   f"(data/supersedes_review.json)")
    if report.embed_failures:
        click.echo(f"embedding failures (nodes stored without vectors): {report.embed_failures}")
    for sid, err in report.errors:
        click.echo(f"error {sid}: {err}")


@main.command()
@click.argument("query")
@click.option("--project", default=None, help="Restrict to one project slug.")
def search(query, project):
    """Hybrid semantic + keyword search over memory."""
    from .retrieval import Retriever, format_results

    with Retriever(Config.load()) as r:
        click.echo(format_results(r.search(query, project=project)))


@main.command()
@click.argument("project")
def focus(project):
    """Print the context package for one project."""
    from .retrieval import Retriever

    with Retriever(Config.load()) as r:
        click.echo(r.focus(project))


@main.command()
@click.option("--topic", default=None)
@click.option("--scope", type=click.Choice(["global", "project"]), default=None)
def facts(topic, scope):
    """List active remembered facts."""
    from .retrieval import Retriever

    with Retriever(Config.load()) as r:
        for x in r.facts(topic=topic, scope=scope):
            click.echo(f"- [{x['scope']}/{x.get('project') or '-'}] {x['text']}")


@main.command()
@click.option("--project", default=None)
@click.option("--from", "date_from", default=None, help="ISO date lower bound.")
@click.option("--to", "date_to", default=None, help="ISO date upper bound.")
def timeline(project, date_from, date_to):
    """Chronological session list (CV mode)."""
    from .retrieval import Retriever

    with Retriever(Config.load()) as r:
        for x in r.timeline(project=project, date_from=date_from, date_to=date_to):
            click.echo(f"- {(x['started_at'] or '?')[:10]} [{x.get('project')}] "
                       f"{x.get('title') or x.get('title_hint') or x['session_id']}")


@main.command()
@click.option("--port", default=8765, show_default=True)
@click.option("--host", default="127.0.0.1", show_default=True)
def serve(port, host):
    """Run the web UI + REST API (requires Neo4j; Ollama for search/chat)."""
    import uvicorn

    uvicorn.run("capsule.api:app", factory=True, host=host, port=port)


@main.command()
@click.option("--source", "sources", multiple=True,
              help="Only sync these sources: claude, codex, or a custom source "
                   "name from capsule.toml. Repeatable; default is all.")
def sync(sources):
    """Full pipeline: ingest → distill → index → digests."""
    from . import distill as distill_mod
    from . import graph as graph_mod

    cfg = Config.load()
    rep = ingest_mod.ingest_all(cfg, sources=set(sources) or None)
    click.echo(f"ingest: {rep.ingested} new/changed, {rep.skipped_unchanged} unchanged")
    if rep.ingested:
        drep = distill_mod.distill_pending(cfg, log=click.echo)
        click.echo(f"distill: {drep.distilled} cards, {drep.trivial} trivial")
        irep = graph_mod.index_cards(cfg, log=lambda m: None)
        click.echo(f"index: {irep.cards_loaded} cards → graph")
        if drep.distilled:
            distill_mod.generate_digests(cfg, log=click.echo)
    click.echo("sync done")


@main.command()
def stats():
    """Show catalog statistics."""
    cfg = Config.load()
    if not cfg.db_path.exists():
        raise click.ClickException("No catalog yet — run `capsule ingest` first.")
    with state.connect(cfg.db_path) as conn:
        s = state.stats(conn)
    click.echo(f"sessions: {s['sessions_total']}   (parse errors: {s['errors']})")
    click.echo(f"range:    {s['date_range'][0]} → {s['date_range'][1]}")
    click.echo("by source: " + ", ".join(f"{k}={v}" for k, v in s["by_source"].items()))
    click.echo("by project:")
    for proj, count in s["by_project"].items():
        click.echo(f"  {proj:<30} {count}")
    if s.get("cards"):
        click.echo("cards: " + ", ".join(f"{k}={v}" for k, v in s["cards"].items()))


if __name__ == "__main__":
    main()
