# MemoryMesh

**Conflict-aware long-term memory for AI assistants.** SpectoV SNH'26 · AI Track · SNH-AI-03

MemoryMesh decides whether new information **replaces, refines, coexists with, or is rejected by** what an AI already remembers. It keeps every past version with its source and validity dates, and flags facts that depend on something that just changed.

> Work in progress: README will be completed on 3–5 Dec. See `PROJECT_PLAN.md` and `ARCHITECTURE.md`.

## Quick start
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m scripts.check_llm        # measure real LLM extraction (needs .env)
uvicorn backend.app:app --reload   # app: http://127.0.0.1:8000  API docs: /docs
```

## Status
- [x] Milestone 1: decision engine, cascade, temporal queries, demo scenario, tests
- [x] Milestone 2: FastAPI endpoints + review actions
- [x] Milestone 3: LLM extraction (Groq or Gemini free tier) with fallback
- [x] Milestone 4: frontend (step-by-step demo player, decisions, memory, timeline, review)
- [ ] Milestone 5: benchmark, deploy, docs, demo video

## Third-party acknowledgements
Python standard library (sqlite3), FastAPI, Uvicorn, Pydantic, python-dotenv, httpx, pytest. LLM provider: Groq or Google Gemini API (free tier), used only to extract structured facts from text.
Fonts: Atkinson Hyperlegible, JetBrains Mono (Google Fonts, SIL Open Font License).
Prior art studied for positioning (no code used): Mem0, Graphiti/Zep.
