"""Layer 4: REST API + static frontend (localhost only, no auth by design)."""
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import Config, PROJECT_ROOT
from .llm import Ollama
from .retrieval import Retriever
from . import state

WEB_DIR = PROJECT_ROOT / "web"

CHAT_SYSTEM = (
    "You answer questions about the user's own past work and life using their "
    "personal memory. Ground every claim in the provided memory items; if memory "
    "does not cover the question, say so plainly. Be concise. When you use a "
    "memory item, reference it like [1], [2] matching the numbered list."
)


class ChatRequest(BaseModel):
    question: str
    project: str | None = None


class RetireRequest(BaseModel):
    text: str


def create_app() -> FastAPI:
    config = Config.load()
    retriever = Retriever(config)
    app = FastAPI(title="Memory Capsule")

    @app.get("/api/stats")
    def api_stats():
        with state.connect(config.db_path) as conn:
            s = state.stats(conn)
        r, _, _ = retriever.driver.execute_query(
            "MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c")
        s["graph"] = {x["l"]: x["c"] for x in r}
        return s

    @app.get("/api/projects")
    def api_projects():
        return retriever.projects()

    @app.get("/api/search")
    def api_search(q: str, project: str | None = None):
        return retriever.search(q, project=project or None)

    @app.get("/api/focus/{project}")
    def api_focus(project: str):
        return retriever.focus_data(project)

    @app.get("/api/facts")
    def api_facts(topic: str | None = None, scope: str | None = None):
        return retriever.facts(topic=topic or None, scope=scope or None)

    @app.post("/api/facts/retire")
    def api_retire(req: RetireRequest):
        if not retriever.retire_fact(req.text):
            raise HTTPException(404, "fact not found")
        return {"ok": True}

    @app.get("/api/timeline")
    def api_timeline(project: str | None = None,
                     date_from: str | None = None, date_to: str | None = None):
        return retriever.timeline(project=project or None,
                                  date_from=date_from or None, date_to=date_to or None)

    @app.get("/api/session/{session_id}")
    def api_session(session_id: str, raw: bool = False):
        out = retriever.get_session(session_id, raw=raw)
        if "card" not in out and "transcript" not in out:
            raise HTTPException(404, "session not found")
        return out

    @app.get("/api/services")
    def api_services():
        from . import services
        return services.list_services(config, driver=retriever.driver)

    class ActionPayload(BaseModel):
        sources: list[str] | None = None

    @app.post("/api/services/{service_id}/{action}")
    def api_service_action(service_id: str, action: str,
                           payload: ActionPayload | None = None):
        from . import services
        ok, message = services.perform(
            config, service_id, action,
            payload.model_dump() if payload else None)
        if not ok:
            raise HTTPException(400, message)
        return {"ok": True, "message": message}

    class ModelsUpdate(BaseModel):
        map: str | None = None
        reduce: str | None = None
        extract: str | None = None
        embed: str | None = None

    @app.post("/api/config/models")
    def api_set_models(req: ModelsUpdate):
        from . import services
        mapping = {k: v for k, v in req.model_dump().items() if v}
        if not mapping:
            raise HTTPException(400, "no models given")
        services.set_models(config, mapping)
        return {"ok": True, "message": "models updated"}

    class ScheduleUpdate(BaseModel):
        time: str  # "HH:MM"

    @app.post("/api/config/sync-schedule")
    def api_set_schedule(req: ScheduleUpdate):
        from . import services
        try:
            hour, minute = (int(x) for x in req.time.split(":"))
        except ValueError:
            raise HTTPException(400, "time must be HH:MM")
        if not services.set_sync_schedule(hour, minute):
            raise HTTPException(400, "could not update schedule")
        return {"ok": True, "message": f"daily sync moved to {req.time}"}

    @app.get("/api/supersedes")
    def api_supersedes():
        f = config.data_dir / "supersedes_review.json"
        return json.loads(f.read_text()) if f.is_file() else []

    @app.post("/api/chat")
    def api_chat(req: ChatRequest):
        results = retriever.search(req.question, project=req.project or None, k=8)
        numbered = []
        for i, x in enumerate(results, 1):
            label = x.get("title") or x.get("text", "")
            body = x.get("text", "")
            numbered.append(f"[{i}] ({x['kind']}, project={x.get('project')}) {label}"
                            + (f"\n{body[:500]}" if x["kind"] == "session" else ""))
        ollama = Ollama(config.models, timeout=300)
        answer = ollama.chat(
            config.models.reduce, CHAT_SYSTEM,
            f"Question: {req.question}\n\nMemory items:\n" + "\n\n".join(numbered),
            num_ctx=16384,
        )
        return {"answer": answer, "sources": results}

    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    return app


app = create_app
