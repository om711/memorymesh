# MemoryMesh

**Conflict-aware long-term memory for AI assistants.**
SpectoV SNH'26 · AI Track · Problem statement SNH-AI-03 (MemoryMesh)

![A Python upgrade replaces the old version and flags two dependent facts for review](docs/screenshots/cascade.png)

When an AI assistant learns something new, most memory systems either **append** it, so stale and current facts sit side by side, or **overwrite** the old fact, so history is gone. Neither copes with facts that are true only in one environment, true only until a date, reported by sources of different reliability, or that other facts depend on.

MemoryMesh decides, for every new fact, whether it **replaces, refines, coexists with, or is rejected by** what is already known. It keeps every past version with its source and validity dates, and when a fact changes it **flags every fact that depended on it** for a person to re-check.

**Live demo:** https://memorymesh-0xwu.onrender.com · **Video:** (https://drive.google.com/drive/folders/1EuKRuialBCGNCKQsBuvqWKoUh-_o47se?usp=drive_link)

---

## What it decides

| Decision | Shown as | When |
|---|---|---|
| `NEW` | Added | Nothing known yet for this subject and property |
| `COEXIST` | Kept both | Different value in a **different environment** (prod vs staging) |
| `DUPLICATE` | Confirmed | Same value again: extra evidence, higher confidence |
| `REFINE` | Refined | More specific value (3.12 → 3.12.4); dependencies move with it |
| `SUPERSEDE` | Replaced | Newer, equally or more trusted, same environment: old fact becomes history |
| `HISTORICAL` | Filed as history | An older observation arriving late: stored, current fact unchanged |
| `DISPUTED` | Disputed | Contradicts a fact from a **more trusted** source: goes to the review queue |
| `RETRACT` | Retracted | "X is no longer …": closes the old fact's validity, history kept |
| `NEEDS_REVIEW` | Needs review | A fact this one depended on changed (applied transitively) |

Nothing is ever deleted. "Expired" is worked out at query time from a fact's declared end date.

## Measured results

All numbers come from runs of the code in this repo. Rerun them with the commands shown.

**1. Same statements, three memory designs** (`Compare` tab, or `POST /api/benchmark/run`)

| Design | Questions answered correctly | Dependent facts flagged after the upgrade |
|---|---|---|
| Append-only log | 4 / 10 | 0 / 2 |
| Overwrite store | 5 / 10 | 0 / 2 |
| **MemoryMesh** | **10 / 10** | **2 / 2** |

![Comparison table](docs/screenshots/compare.png)

Caveats: this is our own 15-statement scenario, with 10 questions we wrote to cover each situation in the problem statement. It shows *which situations each design handles*, not general accuracy. The two baselines are simplified designs written for this comparison, **not** Mem0, Zep or any other product. All three designs receive identical structured facts, so only the memory logic is compared. Some baseline answers are right by coincidence.

**2. Free-text extraction with a free-tier LLM** (`python -m scripts.check_llm`)

On 1 Dec 2026, with `openai/gpt-oss-120b` on Groq (reasoning effort: low), the 15 scenario statements were read from plain English and fed through the engine:
- **15/15 memory decisions** matched the expected decision
- **13/15** facts matched the hand-labelled fields exactly (the 2 misses were sensible alternative names, which the model then reused consistently)

Same caveats: small, hand-written set; observed dates are given to the model.

## Coverage of the official expected outputs (SNH-AI-03)

| Expected output | Where in MemoryMesh |
|---|---|
| Memory graph | **Graph** tab: subjects, facts, "depends on" and "replaced by" links, cascade paths highlighted |
| Contradiction engine | `backend/engine.py`: nine decisions, trust-gated conflicts, human review queue |
| Temporal reasoning | Validity dates, declared expiry, late-arriving history, "as it was on" queries, **Timeline** tab |
| Provenance tracker | Every report stored as evidence; the Graph detail panel lists each source, trust, date and original sentence |
| Context-aware retrieval | **Ask** tab: a question in plain English (or a lookup form) answered by the rules for the right environment and date, with the source, confidence and warnings: disputed claims, facts needing review, expiry, retraction, and what has changed since |
| Demo with conflicting information | 15-statement scripted scenario, played step by step |

## Features

- **Step-by-step demo player**: 15 conflicting statements, each shown with its source, trust, decision, reason and ripple of affected facts
- **Add a statement in plain English**: the AI reader turns it into facts, and you check and edit them before saving
- **Private memory for each visitor**: every browser gets its own memory, chosen by a random session cookie, so judges and visitors never see or change each other's data
- **Enter facts by hand**: the whole system works with the AI switched off
- **Decision log**: every decision with a plain-English reason; flagged facts nested under their cause
- **Ask MemoryMesh**: "What Python is web-01 prod on?" or "…on 1 March?" The AI only works out what you're asking about, choosing from names already in memory; the answer comes from the rules, with its source, confidence and anything to know before relying on it. A lookup form gives the same answer with the AI off
- **Memory graph**: one column per subject, ordered so changes ripple left to right; magenta links show the cascade path; select any fact to see every source that reported it and what it's connected to
- **Memory table** with an "as it was on" date filter (time travel)
- **Timeline**: every value of every property over time, disputed claims on their own row
- **Review queue**: accept or reject disputed and flagged facts; each review is logged as a human decision
- **Compare**: the measured comparison above, rerun live

![An answer with its source and two warnings: a disputed claim, and dependent facts needing review](docs/screenshots/ask.png)

![Memory graph with the cascade path and provenance panel](docs/screenshots/graph.png)

![Timeline of web-01](docs/screenshots/timeline.png)

## How it works

```mermaid
flowchart LR
    UI[Browser UI<br/>HTML/CSS/JS] -->|REST JSON| API[FastAPI]
    API --> EX[Extractor<br/>free-tier LLM, validated]
    EX -->|structured facts| ENG[Decision engine<br/>deterministic rules]
    ENG --> CAS[Cascade<br/>dependents → needs review]
    ENG --> DB[(SQLite)]
    CAS --> DB
    API --> RET[Retrieval<br/>now / as of a date]
    RET --> DB
```

**The AI reads; the rules decide.** The LLM only turns free text into structured facts, and questions into lookups that may only name what is already in memory (subject, property, value, environment, dates, dependencies). Every memory decision is made by unit-tested rules in `backend/engine.py`, so each one is explainable, repeatable, and still works when the LLM is down or rate-limited.

Safeguards on the AI side: the prompt includes property names already in memory so the model reuses them; every reply is validated (bad fields dropped with a note, one retry, then a clear error); near-duplicate property names are mapped to existing ones (except when the digits differ, e.g. ipv4 vs ipv6); identical prompts are cached; and the public deployment rate-limits AI calls per visitor.

More detail: [ARCHITECTURE.md](ARCHITECTURE.md)

## Tech stack

| Part | Choice |
|---|---|
| Backend | Python 3.11, FastAPI, Uvicorn, Pydantic |
| Storage | SQLite (Python standard library): one private in-memory database per visitor |
| AI reader | Groq API (`openai/gpt-oss-120b`) or Google Gemini API, free tier, via `httpx` |
| Frontend | Plain HTML, CSS and JavaScript (no build step), served by FastAPI |
| Tests | pytest; Playwright browser checks during development |
| Hosting | Render free web service (`render.yaml`) |

## Run it locally

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # Windows: copy .env.example .env  (then fill it in)
python -m pytest -q
uvicorn backend.app:app --reload     # app: http://127.0.0.1:8000   API docs: /docs
```

Without an LLM key everything except "Read statement" works: the scripted demo uses pre-structured facts.

### Configuration (`.env`)

| Variable | Example | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `groq` | `groq`, `gemini` or `none` |
| `LLM_API_KEY` | `gsk_…` | Your key. Never commit it |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Copy the exact ID from your provider's console |
| `LLM_REASONING_EFFORT` | `low` | For reasoning models: fewer tokens, fewer rate limits |
| `LLM_MIN_INTERVAL` | `2` | Seconds between LLM calls |
| `AI_LIMIT_PER_VISITOR` | `8/60` | AI calls allowed per visitor per 60 s |
| `AI_LIMIT_OVERALL` | `20/60` | AI calls allowed for everyone per 60 s |
| `MAX_SESSIONS` | `200` | Visitors whose memory is kept at once (least recently used dropped first) |
| `SESSION_IDLE_HOURS` | `6` | Hours before an unused visitor's memory is dropped |

## Deploy (Render, free)

1. Push this repo to GitHub.
2. On render.com: **New → Blueprint**, pick the repo. `render.yaml` sets up a free web service.
3. When asked, paste your Groq key into `LLM_API_KEY`.
4. Open the URL, then `/api/health`. It should say `"llm_enabled": true`.

Free-plan behaviour to expect: the service sleeps after 15 minutes without traffic and takes about a minute to wake, and every visitor's memory (kept in RAM) is cleared when it sleeps or redeploys. The demo always starts with "Play statement 1", which clears memory anyway. **Open the URL a minute before you present.**

## API

Interactive docs at `/docs`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Status, fact count, AI reader status |
| GET | `/api/sources` | Sources and their trust |
| POST | `/api/extract` | Free text → facts preview (saves nothing; rate-limited) |
| POST | `/api/ingest` | Save structured facts, or free text via the AI reader |
| GET | `/api/facts` | All facts (filters: `status`, `subject`) |
| GET | `/api/facts/as-of?date=` | What was true on a date |
| GET | `/api/subjects` | Subjects with counts |
| GET | `/api/subjects/{subject}/timeline` | Every version for one subject |
| POST | `/api/ask` | `{"question": …}` (AI finds the lookup; rate-limited) or `{"subject", "attribute", "context", "as_of"}` (no AI) → answers with context warnings |
| GET | `/api/vocabulary` | Subjects, their properties and environments in memory |
| GET | `/api/graph` | Facts, "depends on" and "replaced by" links, per-fact sources |
| GET | `/api/decisions` | Decision log with reasons |
| GET | `/api/review` | Disputed and flagged facts |
| POST | `/api/review/{fact_id}` | `{"action": "accept" \| "reject"}` |
| GET | `/api/demo/scenario` | The scripted statements |
| POST | `/api/demo/step/{n}` | Play statement *n* (1 clears memory first) |
| POST | `/api/demo/load` · `/api/demo/reset` | Play all · clear memory |
| POST | `/api/benchmark/run` | The comparison (separate in-memory copy) |

## Testing

```bash
python -m pytest -q              # engine rules, scenario, service, extractor, rate limits, API
python -m scripts.check_llm      # real LLM extraction accuracy (needs .env, ~2 minutes)
```

Tests cover each visitor's memory staying private (including a second browser's "Clear memory" leaving the first untouched), every decision rule, the full scenario, transitive and cyclic dependencies, bad input, SQL text stored safely as data, the LLM adapter (rate-limit retry, bad keys, bad JSON) using a fake model, and every API route. During development the frontend was also driven in Chrome with Playwright: all flows, keyboard tab navigation, mobile width, and an `<img onerror>` statement rendering as plain text.

## Limitations

- One current value per subject + property + environment. Multi-valued properties (several admins at once) need separate properties.
- A fact with no environment and one with "prod" are treated as different environments.
- Disputed *retractions* are logged but can't be accepted from the review queue.
- Trust scores are fixed per source (set in `backend/db.py`), not learned.
- Memory is private per browser but kept in RAM by one server process: it resets on restart, and there are no accounts. Production would use Postgres with a separate store per team.
- The comparison and extraction numbers come from one small hand-written scenario.

## Future work

Learned source trust from review outcomes; follow-up questions in Ask; multi-valued properties; Postgres; per-team authentication; connectors that ingest from a real CMDB, monitoring and tickets.

## Prior art, and what is ours

Studied for positioning; no code used:
- **Mem0**: an LLM decides ADD / UPDATE / DELETE / NOOP for each new fact.
- **Graphiti (Zep)**: temporal knowledge graph with validity and ingestion time, contradiction-based invalidation, and provenance.

So validity dates, provenance and LLM-assisted conflict handling are **not** new, and we don't claim them as such. Our approach adds: a **dependency cascade** (transitive, cycle-safe) that flags affected facts; **trust-gated conflicts** that send weaker contradicting claims to human review; **environment-scoped coexistence**; and **deterministic, explainable decisions** with the LLM limited to extraction.

## Third-party tools and AI disclosure

- **Libraries:** FastAPI, Starlette, Uvicorn, Pydantic, python-dotenv, httpx, pytest
- **Models / APIs:** Groq API serving `openai/gpt-oss-120b` (free tier); Google Gemini API supported as an alternative. Used only for fact extraction
- **Fonts:** Atkinson Hyperlegible, JetBrains Mono (Google Fonts, SIL Open Font License)
- **Hosting:** Render
- **Data:** the demo scenario describes a fictional server, written for this project. No real infrastructure or personal data
- **Development assistance:** built with help from Claude (Anthropic), an AI assistant, for code, tests and documentation. Design decisions were reviewed and can be explained by the author.
