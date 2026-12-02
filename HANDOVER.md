# HANDOVER

_Last updated: 2 Dec 2026, Milestone 4_

## Milestones
1. Core engine: **done, tested**
2. API: **done, verified on laptop** (96 passed, 1 Dec)
3. LLM extraction: **done**. Real run 2: 15/15 memory decisions, 13/15 exact facts
4. Frontend: **done**. Tested in Chrome with Playwright (21 checks) against a stand-in server; **not yet run against the real FastAPI app**
5. Benchmark, `/api/ask`, deploy, README, demo video: not started

## Verification status
- Build workspace: **88 passed, 1 skipped** (`test_api.py` needs FastAPI; not run there)
- Laptop, 1 Dec (Milestone 3 code): **96 passed**. After the 3.1 fix, expect **97 passed**
- 3.2 (after the first real run): prompt rules + 3 examples (other hosts, no demo data); dependency falls back to the same context when the LLM omits it (protects the cascade); 429 → wait Retry-After (≤30s) and retry once; optional `LLM_REASONING_EFFORT`; `check_llm` now also measures end-to-end memory decisions and cascade flags; scenario #3 text now says "In prod" (the expected label was wrong, not the model)
- Laptop: **108 passed** (1 Dec)
- 3.3: scenario #4 text now states its dependency. Run 2 showed the text never said it, so the model correctly didn't invent the link; the expected label was wrong.
- 3.1 fix: placeholder detection in `.env`; clear 401/403/404 messages; `check_llm` stops at the first configuration error
- Real LLM: run `python -m scripts.check_llm` and record the printed numbers below

| Date | Model | Expected facts found | Extra facts | valid_from correct |
|---|---|---|---|---|
| 1 Dec (run 1, old prompt) | groq/openai/gpt-oss-120b | 10/14 exact (stopped by HTTP 429 at #15) | 2 | not recorded |
| 1 Dec (run 2, prompt 3.2) | groq/openai/gpt-oss-120b, reasoning low | **13/15 exact**; **15/15 memory decisions**; cascade flags 1/2 | 3 | — |
| _(run 3, scenario #4 states its dependency: fill in)_ | | | | |

## Milestone 3 summary
- `backend/llm.py`: Groq (OpenAI-compatible, JSON mode) and Gemini (JSON response type) adapters; timeout; pacing between calls; 429 → clear "rate limit" error; API key never echoed
- `backend/extractor.py`: prompt with existing vocabulary and the observed date; JSON validation; invalid fields dropped with notes; one retry; attribute-name mapping (not when the digits differ); prompt cache
- `POST /api/extract`: preview only, saves nothing (the UI will let users edit before saving)
- `POST /api/ingest` with only `text` → extract → same rule engine. The LLM never makes the memory decision.
- Errors: LLM off/unreachable/429 → **503**; unusable model output → **422**; unexpected provider response → **502**
- `scripts/check_llm.py`: measures real extraction against the 15 hand-written scenario facts

## Known limitations
- Extraction accuracy depends on the model; we report measured numbers only.
- Free-tier quotas are per project/organisation and change; the app degrades to structured input.
- Free-tier Gemini may use prompts for training; demo data is fictional. Groq's free tier doesn't train on data.
- Earlier limitations still apply (see Milestone 2 notes: multi-valued attributes, disputed retractions, single SQLite connection, no auth).

## Important commands
```bash
python -m pytest -q
python -m scripts.check_llm          # real API, ~15 calls
uvicorn backend.app:app --reload     # http://127.0.0.1:8000/docs
```

## Next steps
1. Laptop: copy `.env.example` → `.env`, set provider/key/model. Run the tests and `check_llm`.
2. Try `POST /api/extract` in `/docs` with: `web-01 prod got bumped to Python 3.13 last night`
3. Milestone 4: frontend.


## Milestone 4: frontend
- `frontend/index.html`, `styles.css`, `app.js`: plain HTML/CSS/JS, no build step, served by FastAPI at `/`
- **Stage (main demo):** play the scenario one statement at a time; shows the statement, source + trust, the decision in plain English, the reason, and the ripple of dependent facts flagged for review
- **Add a statement:** AI reads the sentence → editable fact cards → Save. If the AI is off, the button is disabled and manual entry opens
- **Tabs:** Decisions (log; cascade rows indented), Memory (table, "as it was on" date filter, status/subject filters), Timeline (one row per property per environment; disputed claims on a dashed second row), Review (accept/reject with consequences explained)
- New API: `GET /api/demo/scenario`, `POST /api/demo/step/{n}` (step 1 clears memory)
- Security: all text inserted with `textContent` (tested: an `<img onerror>` statement renders as text)
- Accessibility: keyboard tabs (arrow keys), visible focus, labels on every input, reduced-motion respected, live region for decisions
- Verified in the build workspace with a test-only stand-in server (same routes, same service functions, fake AI reader): 21/21 browser checks, no console errors, desktop 1440px and mobile 390px with no sideways scroll
- Workspace pytest: 103 passed, 1 skipped (API file skipped). Laptop expectation: **113 passed** (103 + 10 API tests)

## Next steps
1. Laptop: `python -m pytest -q` (expect 113), then `uvicorn backend.app:app --reload` and open http://127.0.0.1:8000
2. Click through: Play statement 1 to 8 → see the ripple → Play all → Timeline → Review
3. Milestone 5: benchmark, deploy, README with real screenshots, demo video
