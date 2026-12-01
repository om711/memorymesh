# HANDOVER

_Last updated: 1 Dec 2026, Milestone 3.2_

## Milestones
1. Core engine: **done, tested**
2. API: **done, verified on laptop** (96 passed, 1 Dec)
3. LLM extraction: **done**, tested with a fake LLM; **real-LLM accuracy not measured yet**
4. Frontend: not started
5. Benchmark, `/api/ask`, deploy, README, demo video: not started

## Verification status
- Build workspace: **88 passed, 1 skipped** (`test_api.py` needs FastAPI; not run there)
- Laptop, 1 Dec (Milestone 3 code): **96 passed**. After the 3.1 fix, expect **97 passed**
- 3.2 (after the first real run): prompt rules + 3 examples (other hosts, no demo data); dependency falls back to the same context when the LLM omits it (protects the cascade); 429 → wait Retry-After (≤30s) and retry once; optional `LLM_REASONING_EFFORT`; `check_llm` now also measures end-to-end memory decisions and cascade flags; scenario #3 text now says "In prod" (the expected label was wrong, not the model)
- Workspace: **99 passed, 1 skipped**. Laptop expectation: **108 passed**
- 3.1 fix: placeholder detection in `.env`; clear 401/403/404 messages; `check_llm` stops at the first configuration error
- Real LLM: run `python -m scripts.check_llm` and record the printed numbers below

| Date | Model | Expected facts found | Extra facts | valid_from correct |
|---|---|---|---|---|
| 1 Dec (run 1, old prompt) | groq/openai/gpt-oss-120b | 10/14 exact (stopped by HTTP 429 at #15) | 2 | not recorded |
| _(run 2, new prompt: fill in)_ | | | | |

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
