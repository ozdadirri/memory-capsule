"""Layer 3: load session cards into the Neo4j knowledge graph.

Idempotent by construction (MERGE everywhere) — the graph is derived state and can
be wiped and rebuilt from data/cards/ at any time. Embeddings (nomic-embed-text,
768-dim) go on Session.narrative and Fact.text for the vector indexes.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from neo4j import Driver, GraphDatabase

from .config import Config
from .llm import Ollama, OllamaError

SCHEMA_STATEMENTS = [
    "CREATE CONSTRAINT project_slug IF NOT EXISTS FOR (p:Project) REQUIRE p.slug IS UNIQUE",
    "CREATE CONSTRAINT session_id  IF NOT EXISTS FOR (s:Session) REQUIRE s.id IS UNIQUE",
    "CREATE CONSTRAINT tech_name   IF NOT EXISTS FOR (t:Tech) REQUIRE t.name IS UNIQUE",
    "CREATE CONSTRAINT person_name IF NOT EXISTS FOR (p:Person) REQUIRE p.name IS UNIQUE",
    "CREATE FULLTEXT INDEX card_search IF NOT EXISTS "
    "FOR (s:Session) ON EACH [s.title, s.narrative]",
    "CREATE FULLTEXT INDEX fact_search IF NOT EXISTS "
    "FOR (f:Fact) ON EACH [f.text, f.topic]",
    "CREATE VECTOR INDEX fact_embedding IF NOT EXISTS FOR (f:Fact) ON (f.embedding) "
    "OPTIONS {indexConfig: {`vector.dimensions`: 768, `vector.similarity_function`: 'cosine'}}",
    "CREATE VECTOR INDEX session_embedding IF NOT EXISTS FOR (s:Session) ON (s.embedding) "
    "OPTIONS {indexConfig: {`vector.dimensions`: 768, `vector.similarity_function`: 'cosine'}}",
]


@dataclass
class IndexReport:
    cards_loaded: int = 0
    facts: int = 0
    decisions: int = 0
    supersede_proposals: int = 0
    embed_failures: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def connect(config: Config) -> Driver:
    driver = GraphDatabase.driver(
        config.neo4j.uri,
        auth=(config.neo4j.user, config.neo4j.resolved_password()),
        notifications_min_severity="OFF",  # silence vector-proc deprecation chatter
    )
    driver.verify_connectivity()
    return driver


def setup_schema(driver: Driver) -> None:
    for stmt in SCHEMA_STATEMENTS:
        driver.execute_query(stmt)


def wipe(driver: Driver) -> None:
    driver.execute_query("MATCH (n) DETACH DELETE n")


def _embed_safe(ollama: Ollama, texts: list[str], report: IndexReport) -> list[list[float] | None]:
    if not texts:
        return []
    try:
        return list(ollama.embed(texts))
    except OllamaError:
        report.embed_failures += len(texts)
        return [None] * len(texts)


def _load_card(driver: Driver, ollama: Ollama, entry: dict, report: IndexReport) -> list[dict]:
    card = entry["card"]
    sid = entry["session_id"]
    project = card.get("project") or "misc"

    facts = card.get("facts", [])
    texts = [card["narrative"]] + [f["text"] for f in facts]
    embeddings = _embed_safe(ollama, texts, report)
    session_emb, fact_embs = embeddings[0], embeddings[1:]

    driver.execute_query(
        """MERGE (p:Project {slug: $project})
             ON CREATE SET p.name = $project, p.status = 'active'
           MERGE (s:Session {id: $sid})
           SET s.source = $source, s.project = $project, s.started_at = $started_at,
               s.title = $title, s.narrative = $narrative, s.outcome = $outcome,
               s.card_version = $card_version, s.raw_path = $raw_path,
               s.tags = $tags, s.embedding = $embedding
           MERGE (s)-[:BELONGS_TO]->(p)""",
        project=project, sid=sid, source=entry.get("source"),
        started_at=entry.get("started_at"), title=card["title"],
        narrative=card["narrative"], outcome=card.get("outcome"),
        card_version=entry.get("prompt_version"), raw_path=entry.get("raw_path"),
        tags=card.get("tags", []), embedding=session_emb,
    )

    for d in card.get("decisions", []):
        driver.execute_query(
            """MATCH (s:Session {id: $sid})-[:BELONGS_TO]->(p:Project)
               MERGE (d:Decision {text: $text, session_id: $sid})
               SET d.why = $why, d.date = $date, d.project = p.slug
               MERGE (d)-[:DECIDED_IN]->(s)
               MERGE (d)-[:BELONGS_TO]->(p)""",
            sid=sid, text=d.get("text", ""), why=d.get("why", ""),
            date=entry.get("started_at"),
        )
        report.decisions += 1

    for f, emb in zip(facts, fact_embs):
        driver.execute_query(
            """MATCH (s:Session {id: $sid})
               MERGE (f:Fact {text: $text})
                 ON CREATE SET f.first_seen = $date, f.status = 'active'
               SET f.scope = $scope, f.topic = $topic, f.project = $project,
                   f.embedding = $embedding
               MERGE (f)-[:LEARNED_IN]->(s)""",
            sid=sid, text=f["text"], scope=f.get("scope", "project"),
            topic=f.get("topic", ""), date=entry.get("started_at"),
            project=None if f.get("scope") == "global" else card.get("project"),
            embedding=emb,
        )
        report.facts += 1

    for name in card.get("tech", []):
        driver.execute_query(
            """MATCH (s:Session {id: $sid})-[:BELONGS_TO]->(p:Project)
               MERGE (t:Tech {name: $name})
               MERGE (s)-[:USED]->(t)
               MERGE (p)-[:USED]->(t)""",
            sid=sid, name=name.strip().lower(),
        )

    for name in card.get("people", []):
        driver.execute_query(
            """MATCH (s:Session {id: $sid})
               MERGE (pe:Person {name: $name})
               MERGE (pe)-[:INVOLVED_IN]->(s)""",
            sid=sid, name=name.strip(),
        )

    # SUPERSEDES: never auto-applied — collect proposals for human review.
    proposals = []
    for hint in card.get("supersedes_hints", []):
        matches, _, _ = driver.execute_query(
            """CALL db.index.fulltext.queryNodes('fact_search', $q) YIELD node, score
               WHERE node.status = 'active'
               RETURN node.text AS text, score ORDER BY score DESC LIMIT 3""",
            q=hint,
        )
        proposals.append({
            "session_id": sid,
            "hint": hint,
            "candidate_facts": [dict(m) for m in matches],
        })
    return proposals


def index_cards(config: Config, rebuild: bool = False, log=lambda msg: None) -> IndexReport:
    report = IndexReport()
    ollama = Ollama(config.models, timeout=120)
    driver = connect(config)
    try:
        if rebuild:
            log("wiping graph")
            wipe(driver)
        setup_schema(driver)

        all_proposals = []
        for path in sorted(config.cards_dir.glob("*.json")):
            entry = json.loads(path.read_text())
            entry.setdefault("raw_path", "")
            try:
                proposals = _load_card(driver, ollama, entry, report)
                all_proposals.extend(proposals)
                report.cards_loaded += 1
                log(f"loaded {entry['session_id']} → {entry['card'].get('project')}")
            except Exception as e:
                report.errors.append((entry.get("session_id", str(path)), repr(e)))

        if all_proposals:
            review = config.data_dir / "supersedes_review.json"
            review.write_text(json.dumps(all_proposals, ensure_ascii=False, indent=1))
            report.supersede_proposals = len(all_proposals)
    finally:
        driver.close()
    return report
