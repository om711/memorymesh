# HANDOVER

_Last updated: 1 Dec 2026, end of Milestone 2_

## Current state
Core engine + HTTP API written. In the build workspace (no FastAPI installed there):
- **58 passed**: engine, scenario and service-layer tests
- **API tests (`tests/test_api.py`) were not run there.** They need FastAPI and httpx. **Run them on the laptop to verify Milestone 2.**

## Completed
| Item | Verification |
|---|---|
| `db.py`: schema, constraints, seeded sources (adds `rejected` status) | tested |
| `engine.py`: 9 decision rules with reasons | tested |
| `memory.py`: apply decisions, transitive cascade, refine re-pointing, **human review (accept/reject)** | tested |
| `retrieval.py`: as-of, current, expiry, timeline, review queue, decisions | tested |
| `service.py`: framework-free logic behind every endpoint | tested |
| `app.py`: FastAPI routes, Pydantic validation, 400/404/422 errors, serves `frontend/` | compiles; API tests pending on laptop |
| `frontend/index.html`: placeholder linking to `/docs` | pending laptop check |

## API (see http://127.0.0.1:8000/docs)
`GET /api/health` · `GET /api/sources` · `POST /api/ingest` · `GET /api/facts` · `GET /api/facts/as-of?date=` · `GET /api/subjects` · `GET /api/subjects/{subject}/timeline` · `GET /api/decisions` · `GET /api/review` · `POST /api/review/{fact_id}` · `POST /api/demo/reset` · `POST /api/demo/load`

## Not started
- Milestone 3: `llm.py` + `extractor.py`. Free text → structured facts (`POST /api/ingest` with only `text` currently returns 400 by design)
- Milestone 4: frontend
- Milestone 5: benchmark, `/api/ask`, deploy, README, demo video

## Known limitations
- One current value per subject + attribute + context (multi-valued attributes are P2).
- No context and "prod" are treated as different contexts.
- A *disputed retraction* (e.g. Slack saying "moved off lb-legacy") is logged but has no fact row, so it can't be accepted from the review queue.
- One shared SQLite connection behind a lock: fine for a demo, not for many concurrent users (Postgres later).
- No authentication.

## Important commands
```bash
python -m pytest -q                      # all tests (API tests need FastAPI installed)
uvicorn backend.app:app --reload         # start server → http://127.0.0.1:8000
```

## Next steps
1. On the laptop: `pip install -r requirements.txt`, `python -m pytest -q`. Expect 66 passed, 0 skipped.
2. Start the server, open `/docs`, run `POST /api/demo/load`, then `GET /api/review`.
3. Milestone 3: LLM extraction.
