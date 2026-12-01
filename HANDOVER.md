# HANDOVER

_Last updated: 1 Dec 2026, end of Milestone 1_

## Current state
Core logic is complete and **tested: 41/41 pytest tests passing** (run in the build workspace, Python 3.13). There's no API or UI yet.

## Completed (tested and verified)
- `backend/db.py`: SQLite schema (sources, facts, evidence, dependencies, decisions), CHECK constraints, seeded sources with trust levels
- `backend/engine.py`: pure decision rules: NEW, COEXIST, DUPLICATE, REFINE, HISTORICAL, DISPUTED, SUPERSEDE, RETRACT, IGNORED, each with a plain-English reason
- `backend/memory.py`: applies decisions in one transaction per fact; **transitive dependency cascade** (cycle-safe); REFINE moves dependencies to the refined fact
- `backend/retrieval.py`: as-of-date queries, current facts, computed `expired` status, timeline, review queue, decision log
- `backend/scenario.py` + `scenarios/infra_demo.json`: 15-step conflicting scenario and 9 questions with expected answers fixed in advance
- `tests/`: unit tests per rule; scenario integration tests; bad-input, SQL-injection-as-data and dependency-cycle tests

## Not started
- Milestone 2: FastAPI app (`backend/app.py`): endpoints per ARCHITECTURE.md §6
- Milestone 3: `llm.py` + `extractor.py` (free tier, JSON validation, fallback)
- Milestone 4: frontend (`frontend/index.html`, `styles.css`, `app.js`)
- Milestone 5: naive-vs-MemoryMesh benchmark, deploy, README, demo video

## Known limitations (state honestly to judges)
- One current value per subject + attribute + context, so multi-valued attributes (several admins at once) need distinct attributes. P2.
- A fact with no context and a fact with context "prod" are treated as different contexts (COEXIST).
- DISPUTED/HISTORICAL compare against the latest current fact only.
- No authentication (single-user demo).

## Important commands
```bash
python -m pytest -q          # run all tests
python -m pytest -q -k scenario   # scenario tests only
```

## Next steps
1. Set up the GitHub repo and local venv; confirm `pytest` passes on your laptop.
2. Milestone 2: FastAPI endpoints + static file serving.

## Outstanding risks
- LLM attribute-name consistency (Milestone 3). Mitigation planned in ARCHITECTURE.md §7.
- The free-tier LLM provider is not chosen yet; check current limits before Milestone 3.
