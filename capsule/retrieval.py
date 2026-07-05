"""Core retrieval library — the single implementation behind MCP, CLI, and REST.

Query routing (see PLAN.md §3): tabular/timeline → SQLite; keyword → Neo4j
fulltext; semantic → Neo4j vector index; relationships/focus → Neo4j graph.
Hybrid search fuses vector + fulltext ranks with reciprocal rank fusion.
"""
import json
import re

from .config import Config
from .llm import Ollama, OllamaError
from . import graph, state

_LUCENE_SPECIALS = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/]')


def _lucene_safe(q: str) -> str:
    return _LUCENE_SPECIALS.sub(" ", q).strip()


class Retriever:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.load()
        self.driver = graph.connect(self.config)
        self.ollama = Ollama(self.config.models, timeout=60)

    def close(self) -> None:
        self.driver.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------- search ----------

    def search(self, query: str, project: str | None = None, k: int = 8) -> list[dict]:
        items: dict[tuple, dict] = {}
        ranklists: list[list[tuple]] = []

        def collect(records, kind):
            keys = []
            for r in records:
                key = (kind, r["key"])
                keys.append(key)
                if key not in items:
                    items[key] = dict(r)
                    items[key]["kind"] = kind
            return keys

        try:
            emb = self.ollama.embed([query])[0]
        except OllamaError:
            emb = None  # degrade to keyword-only when Ollama is down

        if emb is not None:
            r, _, _ = self.driver.execute_query(
                """CALL db.index.vector.queryNodes('fact_embedding', $k, $e) YIELD node, score
                   WHERE node.status = 'active'
                     AND ($project IS NULL OR node.project = $project OR node.scope = 'global')
                   RETURN node.text AS key, node.text AS text, node.topic AS topic,
                          node.project AS project, score""",
                k=k * 2, e=emb, project=project)
            ranklists.append(collect(r, "fact"))
            r, _, _ = self.driver.execute_query(
                """CALL db.index.vector.queryNodes('session_embedding', $k, $e) YIELD node, score
                   WHERE $project IS NULL OR node.project = $project
                   RETURN node.id AS key, node.title AS title, node.narrative AS text,
                          node.project AS project, node.started_at AS date, score""",
                k=k * 2, e=emb, project=project)
            ranklists.append(collect(r, "session"))

        lq = _lucene_safe(query)
        if lq:
            r, _, _ = self.driver.execute_query(
                """CALL db.index.fulltext.queryNodes('fact_search', $q) YIELD node, score
                   WHERE node.status = 'active'
                     AND ($project IS NULL OR node.project = $project OR node.scope = 'global')
                   RETURN node.text AS key, node.text AS text, node.topic AS topic,
                          node.project AS project, score LIMIT $k""",
                q=lq, k=k * 2, project=project)
            ranklists.append(collect(r, "fact"))
            r, _, _ = self.driver.execute_query(
                """CALL db.index.fulltext.queryNodes('card_search', $q) YIELD node, score
                   WHERE $project IS NULL OR node.project = $project
                   RETURN node.id AS key, node.title AS title, node.narrative AS text,
                          node.project AS project, node.started_at AS date, score LIMIT $k""",
                q=lq, k=k * 2, project=project)
            ranklists.append(collect(r, "session"))

        # reciprocal rank fusion across however many lists we got
        fused: dict[tuple, float] = {}
        for lst in ranklists:
            for i, key in enumerate(lst):
                fused[key] = fused.get(key, 0.0) + 1.0 / (60 + i + 1)

        ranked = sorted(fused, key=fused.get, reverse=True)[:k]
        out = []
        for key in ranked:
            item = items[key]
            item["rrf_score"] = round(fused[key], 4)
            if item["kind"] == "session":
                item["id"] = key[1]
            item.pop("score", None)
            item.pop("key", None)
            out.append(item)
        return out

    # ---------- focus ----------

    def focus_data(self, project: str) -> dict:
        out: dict = {"project": project, "digest": None}

        digest_file = self.config.data_dir / "digests" / f"{project}.json"
        if digest_file.is_file():
            d = json.loads(digest_file.read_text())
            out["digest"] = {"created_at": d["created_at"], "n_cards": d["n_cards"],
                             **d["digest"]}

        r, _, _ = self.driver.execute_query(
            """MATCH (f:Fact {status: 'active'})
               WHERE f.scope = 'global' OR f.project = $project
               RETURN f.scope AS scope, f.text AS text ORDER BY f.scope""", project=project)
        out["facts"] = [dict(x) for x in r]

        r, _, _ = self.driver.execute_query(
            """MATCH (d:Decision)-[:BELONGS_TO]->(:Project {slug: $project})
               RETURN d.text AS text, d.why AS why ORDER BY d.date""", project=project)
        out["decisions"] = [dict(x) for x in r]

        r, _, _ = self.driver.execute_query(
            """MATCH (s:Session)-[:BELONGS_TO]->(:Project {slug: $project})
               RETURN s.started_at AS date, s.title AS title, s.outcome AS outcome, s.id AS id
               ORDER BY s.started_at DESC LIMIT 10""", project=project)
        out["sessions"] = [dict(x) for x in r]
        return out

    def focus(self, project: str) -> str:
        d = self.focus_data(project)
        lines = [f"# Focus: {project}"]
        if d["digest"]:
            dg = d["digest"]
            lines += ["", f"## Digest (as of {dg['created_at']}, {dg['n_cards']} sessions)",
                      dg.get("status", "")]
            if dg.get("key_decisions"):
                lines += ["", "Key decisions:"] + [f"- {x}" for x in dg["key_decisions"]]
            if dg.get("open_threads"):
                lines += ["", "Open threads:"] + [f"- {x}" for x in dg["open_threads"]]
        if d["facts"]:
            lines += ["", "## Facts"] + [f"- [{x['scope']}] {x['text']}" for x in d["facts"]]
        if d["decisions"]:
            lines += ["", "## Decisions"] + [
                f"- {x['text']}" + (f" — {x['why']}" if x["why"] else "") for x in d["decisions"]]
        if d["sessions"]:
            lines += ["", "## Recent sessions"] + [
                f"- {(x['date'] or '?')[:10]} — {x['title']} ({x['outcome']}) [{x['id']}]"
                for x in d["sessions"][:5]]
        return "\n".join(lines)

    def retire_fact(self, text: str) -> bool:
        r, _, _ = self.driver.execute_query(
            """MATCH (f:Fact {text: $text}) SET f.status = 'superseded'
               RETURN count(f) AS n""", text=text)
        return bool(r and r[0]["n"])

    # ---------- facts / timeline / session ----------

    def facts(self, topic: str | None = None, scope: str | None = None) -> list[dict]:
        r, _, _ = self.driver.execute_query(
            """MATCH (f:Fact {status: 'active'})
               WHERE ($topic IS NULL OR toLower(f.topic) CONTAINS toLower($topic))
                 AND ($scope IS NULL OR f.scope = $scope)
               RETURN f.text AS text, f.topic AS topic, f.scope AS scope,
                      f.project AS project, f.first_seen AS first_seen
               ORDER BY f.first_seen""", topic=topic, scope=scope)
        return [dict(x) for x in r]

    def timeline(self, project: str | None = None,
                 date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        with state.connect(self.config.db_path) as conn:
            rows = conn.execute(
                """SELECT s.session_id, s.source, s.project_hint AS project,
                          s.started_at, s.title_hint, c.status AS card_status
                   FROM sessions s LEFT JOIN cards c ON c.session_id = s.session_id
                   WHERE (:p IS NULL OR s.project_hint = :p)
                     AND (:f IS NULL OR s.started_at >= :f)
                     AND (:t IS NULL OR s.started_at <= :t)
                   ORDER BY s.started_at""",
                {"p": project, "f": date_from, "t": date_to}).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            card_file = self.config.cards_dir / f"{d['session_id']}.json"
            if card_file.is_file():
                card = json.loads(card_file.read_text())["card"]
                d["title"] = card["title"]
                d["outcome"] = card["outcome"]
            out.append(d)
        return out

    def get_session(self, session_id: str, raw: bool = False, max_chars: int = 20_000) -> dict:
        out: dict = {"session_id": session_id}
        card_file = self.config.cards_dir / f"{session_id}.json"
        if card_file.is_file():
            out["card"] = json.loads(card_file.read_text())["card"]
        if raw:
            norm_file = self.config.normalized_dir / f"{session_id}.json"
            if norm_file.is_file():
                norm = json.loads(norm_file.read_text())
                text = "\n\n".join(f"[{t['role']}]\n{t['text']}" for t in norm["turns"])
                out["transcript"] = text[:max_chars]
                out["transcript_truncated"] = len(text) > max_chars
        return out

    def projects(self) -> list[str]:
        r, _, _ = self.driver.execute_query(
            "MATCH (p:Project) RETURN p.slug AS slug ORDER BY slug")
        return [x["slug"] for x in r]


def format_results(results: list[dict]) -> str:
    if not results:
        return "No results."
    lines = []
    for x in results:
        if x["kind"] == "fact":
            lines.append(f"- FACT [{x.get('project') or 'global'}] {x['text']}")
        else:
            date = (x.get("date") or "?")[:10]
            lines.append(f"- SESSION [{x.get('project')}] {date} — {x.get('title')} "
                         f"[{x.get('id', '')}]\n  {x.get('text', '')[:200]}")
    return "\n".join(lines)
