"""MemoryMesh HTTP API (FastAPI).

Thin layer: validate input with Pydantic, call backend.service, map errors
to HTTP status codes. Each visitor (browser) gets a private memory, chosen by
a session cookie (backend/sessions.py). Run from the repo root:

    uvicorn backend.app:app --reload

Interactive API docs: http://127.0.0.1:8000/docs
"""
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import List, Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import service
from .ask import AskError
from .extractor import ExtractionError
from .llm import LLMError, LLMUnavailable, from_env
from .memory import IngestError, NotFoundError
from .ratelimit import AIGate, RateLimited
from .sessions import COOKIE, SessionStore, new_id, valid_id

load_dotenv()
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
SESSION_MAX_AGE = 7 * 24 * 3600          # cookie lifetime; the memory itself expires sooner


class _State:
    sessions = None
    llm = None
    gate = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    _State.sessions = SessionStore(
        max_sessions=int(os.getenv("MAX_SESSIONS", "200")),
        idle_seconds=float(os.getenv("SESSION_IDLE_HOURS", "6")) * 3600)
    _State.llm = from_env()
    _State.gate = AIGate(os.getenv("AI_LIMIT_PER_VISITOR", "8/60"),
                         os.getenv("AI_LIMIT_OVERALL", "20/60"))
    yield
    _State.sessions.close_all()


app = FastAPI(
    title="MemoryMesh API",
    version="0.7.0",
    description="Conflict-aware long-term memory for AI assistants (SNH'26, SNH-AI-03). "
                "Each visitor gets a private memory.",
    lifespan=lifespan,
)


@app.middleware("http")
async def visitor_session(request: Request, call_next):
    """Give each browser a random session id; it selects that visitor's memory."""
    sid = request.cookies.get(COOKIE)
    fresh = not valid_id(sid)
    if fresh:
        sid = new_id()
    request.state.sid = sid
    response = await call_next(request)
    if fresh:
        response.set_cookie(COOKIE, sid, max_age=SESSION_MAX_AGE, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https", path="/")
    return response


def _run(request: Request, fn, *args, **kwargs):
    """Run a service function on THIS visitor's memory, one request at a time."""
    conn, lock = _State.sessions.get(request.state.sid)
    with lock:
        return fn(conn, *args, **kwargs)


@app.exception_handler(IngestError)
async def _bad_request(request: Request, exc: IngestError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(NotFoundError)
async def _not_found(request: Request, exc: NotFoundError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(RateLimited)
async def _rate_limited(request: Request, exc: RateLimited):
    return JSONResponse(status_code=429, content={"detail": str(exc)},
                        headers={"Retry-After": "60"})


def _gate(request: Request) -> None:
    """Only requests that will call the LLM are limited."""
    if _State.llm is not None and _State.llm.enabled:
        _State.gate.check(request.client.host if request.client else "unknown")


@app.exception_handler(ExtractionError)
async def _extraction_failed(request: Request, exc: ExtractionError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(AskError)
async def _cant_answer(request: Request, exc: AskError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(LLMUnavailable)
async def _llm_unavailable(request: Request, exc: LLMUnavailable):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(LLMError)
async def _llm_error(request: Request, exc: LLMError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


# ---------- request models ----------

class DependencyRef(BaseModel):
    subject: str = Field(min_length=1, max_length=100)
    attribute: str = Field(min_length=1, max_length=100)
    context: Optional[str] = Field(default=None, max_length=50)


class FactInput(BaseModel):
    subject: str = Field(min_length=1, max_length=100, examples=["web-01"])
    attribute: str = Field(min_length=1, max_length=100, examples=["python_version"])
    value: str = Field(min_length=1, max_length=300, examples=["3.12"])
    context: Optional[str] = Field(default=None, max_length=50, examples=["prod"])
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    is_retraction: bool = False
    depends_on: List[DependencyRef] = Field(default_factory=list, max_length=10)


class IngestRequest(BaseModel):
    source_id: int = Field(ge=1)
    text: Optional[str] = Field(default=None, max_length=2000)
    observed_at: Optional[date] = None
    facts: Optional[List[FactInput]] = Field(default=None, max_length=20)


class ExtractRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    observed_at: Optional[date] = None


class AskRequest(BaseModel):
    question: Optional[str] = Field(default=None, max_length=300)
    subject: Optional[str] = Field(default=None, max_length=100)
    attribute: Optional[str] = Field(default=None, max_length=100)
    context: Optional[str] = Field(default=None, max_length=50)
    as_of: Optional[date] = None


class ReviewRequest(BaseModel):
    action: Literal["accept", "reject"]
    today: Optional[date] = None


def _iso(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


def _fact_dict(f: FactInput) -> dict:
    d = f.model_dump()
    d["valid_from"] = _iso(f.valid_from)
    d["valid_until"] = _iso(f.valid_until)
    return d


# ---------- endpoints ----------

@app.get("/api/health", tags=["system"])
def health(request: Request):
    return _run(request, service.health, _State.llm)


@app.get("/api/sources", tags=["system"])
def sources(request: Request):
    return _run(request, service.list_sources)


@app.post("/api/ingest", tags=["memory"])
def ingest(req: IngestRequest, request: Request):
    facts = [_fact_dict(f) for f in req.facts] if req.facts else None
    if not facts:
        _gate(request)
    return _run(request, service.ingest, req.source_id, text=req.text, facts=facts,
                observed_at=_iso(req.observed_at), llm=_State.llm)


@app.post("/api/extract", tags=["memory"])
def extract(req: ExtractRequest, request: Request):
    """Preview: free text -> structured facts. Saves nothing."""
    _gate(request)
    return _run(request, service.extract_preview, req.text, _iso(req.observed_at), _State.llm)


@app.get("/api/facts", tags=["memory"])
def facts(request: Request, status: Optional[str] = None, subject: Optional[str] = None,
          today: Optional[date] = None):
    return _run(request, service.list_facts, status=status, subject=subject, today=_iso(today))


@app.get("/api/facts/as-of", tags=["memory"])
def facts_as_of(request: Request, on_date: date = Query(alias="date"),
                subject: Optional[str] = None, attribute: Optional[str] = None,
                context: Optional[str] = Query(
                    default=None, description="Omit for any context; empty for 'general'")):
    return _run(request, service.facts_as_of, on_date.isoformat(), subject=subject,
                attribute=attribute, context=context)


@app.get("/api/subjects", tags=["memory"])
def subjects(request: Request):
    return _run(request, service.list_subjects)


@app.get("/api/subjects/{subject}/timeline", tags=["memory"])
def timeline(subject: str, request: Request, today: Optional[date] = None):
    return _run(request, service.subject_timeline, subject, today=_iso(today))


@app.post("/api/ask", tags=["memory"])
def ask(req: AskRequest, request: Request):
    """Answer from memory, with context warnings. A question uses the AI to find what
    you mean (rate-limited); subject + attribute skips the AI."""
    if req.question and req.question.strip():
        _gate(request)
    return _run(request, service.ask, question=req.question, subject=req.subject,
                attribute=req.attribute, context=req.context, on_date=_iso(req.as_of),
                llm=_State.llm)


@app.get("/api/vocabulary", tags=["memory"])
def vocabulary(request: Request):
    """Subjects, their properties and the environments memory knows about."""
    return _run(request, service.vocabulary_info)


@app.get("/api/graph", tags=["memory"])
def graph(request: Request, today: Optional[date] = None):
    """Facts, 'depends on' and 'replaced by' links, and per-fact provenance."""
    return _run(request, service.memory_graph, today=_iso(today))


@app.get("/api/decisions", tags=["memory"])
def decisions(request: Request, limit: int = Query(default=200, ge=1, le=1000)):
    return _run(request, service.list_decisions, limit)


@app.get("/api/review", tags=["review"])
def review_queue(request: Request, today: Optional[date] = None):
    return _run(request, service.get_review_queue, today=_iso(today))


@app.post("/api/review/{fact_id}", tags=["review"])
def review(fact_id: int, req: ReviewRequest, request: Request):
    return _run(request, service.review, fact_id, req.action, today=_iso(req.today))


@app.post("/api/demo/reset", tags=["demo"])
def demo_reset(request: Request):
    """Clear THIS visitor's memory."""
    return _run(request, service.demo_reset)


@app.post("/api/demo/load", tags=["demo"])
def demo_load(request: Request):
    return _run(request, service.demo_load)


@app.post("/api/benchmark/run", tags=["demo"])
def benchmark_run():
    """Compare MemoryMesh with two simple memory designs (separate in-memory copy)."""
    return service.run_benchmark()


@app.get("/api/demo/scenario", tags=["demo"])
def demo_scenario():
    return service.demo_scenario()


@app.post("/api/demo/step/{index}", tags=["demo"])
def demo_step(index: int, request: Request):
    """Play statement `index` of the scripted scenario (1 resets memory first)."""
    return _run(request, service.demo_step, index)


# Frontend (registered last so /api/* routes take priority)
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
