# MemoryMesh — Architecture

## 1. Stack and why
| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn | You already know Python/FastAPI; auto-generated API docs at `/docs` help the demo |
| Database | SQLite (stdlib `sqlite3`), one in-memory database per visitor (`backend/sessions.py`) | Zero setup; private memory per browser via a session cookie; schema ports to Postgres later |
| Validation | Pydantic (ships with FastAPI) | Request/response validation, LLM-output validation |
| LLM | Free tier: Gemini API **or** Groq (choose on Day 2 after checking current limits) | Only used for extraction (+ optional answer phrasing); behind one `llm.py` adapter |
| Frontend | Plain HTML/CSS/JS, served by FastAPI as static files | Your strongest frontend option; no build step |
| Graph view (P2) | vis-network via CDN | One `<script>` tag, no build |
| Tests | pytest | Engine rules are pure functions → easy to test |
| Deploy (P1) | Render free web service (or local + recorded demo) | One service serves API + frontend |

Deliberately **not** used: Neo4j, vector DB, LangChain, Docker. Each adds setup time without changing what judges see.

## 2. System architecture

```mermaid
flowchart LR
    UI[Browser UI<br/>HTML/CSS/JS] -->|REST JSON| API[FastAPI app]
    API --> EX[Extractor<br/>LLM or structured]
    EX -->|facts| ENG[Conflict engine<br/>deterministic rules]
    ENG --> CAS[Cascade<br/>dependents → NEEDS_REVIEW]
    ENG --> DB[(SQLite)]
    CAS --> DB
    API --> RET[Retrieval<br/>current / as-of / context]
    RET --> DB
    API --> BEN[Benchmark<br/>naive vs MemoryMesh]
    EX -. optional .-> LLM[Free-tier LLM API]
    RET -. optional phrasing .-> LLM
```

**Design principle:** the LLM turns messy text into structured facts; **rules** make every memory decision. Decisions are therefore explainable, testable, repeatable, and keep working when the LLM is down.

## 3. Ingest data flow

```mermaid
sequenceDiagram
    participant U as UI
    participant A as API /ingest
    participant X as Extractor
    participant E as Engine
    participant C as Cascade
    participant D as SQLite
    U->>A: text + source_id + observed_at
    A->>X: extract(text, known attributes for subject)
    X-->>A: [fact candidates] (LLM, or fallback)
    loop each fact
        A->>D: load active facts (same subject + attribute)
        A->>E: decide(new_fact, existing, source trust)
        E-->>A: Decision(action, target, reason)
        A->>D: write fact + update target + log decision
        alt SUPERSEDE or RETRACT
            A->>C: cascade(old_fact_id)
            C->>D: dependents → NEEDS_REVIEW (+ decision log)
        end
    end
    A-->>U: facts + decisions (with reasons)
```

## 4. Database schema

```mermaid
erDiagram
    SOURCES ||--o{ FACTS : reports
    FACTS ||--o{ DECISIONS : "logged in"
    FACTS ||--o{ DEPENDENCIES : "depends on"
    SOURCES {
        int id PK
        text name
        text kind "cmdb|monitoring|ticket|chat|note"
        real trust "0.0-1.0"
    }
    FACTS {
        int id PK
        text subject "normalised, e.g. web-01"
        text attribute "normalised, e.g. python_version"
        text value
        text context "prod|staging|NULL"
        text status "active|historical|disputed|needs_review|retracted"
        text valid_from "when true in the world"
        text valid_to "NULL = still valid"
        text valid_until "declared expiry, optional"
        text recorded_at "when we learned it"
        int source_id FK
        real confidence
        int superseded_by FK
        text raw_text
    }
    DECISIONS {
        int id PK
        int fact_id FK
        text action
        int target_fact_id
        text reason
        text method "rule|llm|user"
        text created_at
    }
    DEPENDENCIES {
        int fact_id FK
        int depends_on_fact_id FK
    }
```

`EXPIRED` isn't stored. A fact is treated as expired at query time when `valid_until < query_date`, so it never goes stale in the database.

## 5. Decision rules (engine.py)

Input: new fact `N`, active facts `E` with the same normalised `subject` + `attribute`, source trusts.

1. No `E` → **NEW**.
2. `N` is a retraction → **RETRACT** matching `E` (`valid_to = N.valid_from`, status `retracted`) → cascade.
3. For each `E` with the **same context**:
   - same normalised value → **DUPLICATE** (add provenance, `confidence = min(1, c + 0.1)`), don't store `N` separately.
   - `N.value` is a more specific form of `E.value` → **REFINE** (`E` historical, `N` active, linked).
   - `trust(N) < trust(E)` → **DISPUTED** (`N` stored with status `disputed`; `E` unchanged).
   - otherwise → **SUPERSEDE** (`E.valid_to = N.valid_from`, `E.status = historical`, `E.superseded_by = N`) → cascade.
4. `E` only in **other contexts** → **COEXIST**.
5. Every decision writes a row in `decisions` with a reason in plain English, e.g. *"Superseded fact #4 (Python 3.8, prod): same context, newer observation, source CMDB trust 0.9 ≥ 0.9."*

## 6. API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness + whether the LLM is reachable |
| GET | `/api/sources` | List sources and trust |
| POST | `/api/ingest` | `{text, source_id, observed_at, facts?}`. If `facts` is supplied, LLM extraction is skipped |
| POST | `/api/extract` | `{text, observed_at?}` → extracted facts preview (saves nothing) |
| GET | `/api/facts` | Filters: `status`, `subject`, `context` |
| GET | `/api/facts/as-of` | `?date=YYYY-MM-DD` → facts valid on that date |
| GET | `/api/subjects/{subject}/timeline` | All versions of all attributes, ordered |
| POST | `/api/ask` | Question → lookup (LLM, validated against memory's vocabulary, rate-limited) or a direct lookup → rule-based answer per environment, with warnings (`backend/ask.py`) |
| GET | `/api/vocabulary` | Subjects → properties, and known environments |
| GET | `/api/graph` | Graph: facts as nodes, depends-on and replaced-by edges, evidence per fact, subjects ordered by dependency depth |
| GET | `/api/decisions` | Decision log, newest first |
| GET | `/api/review` | Disputed + needs-review facts |
| POST | `/api/review/{fact_id}` | `{action: accept|reject}` (P1) |
| POST | `/api/demo/reset` | Wipe and reseed sources |
| POST | `/api/demo/load` | Run the scripted conflicting scenario |
| GET | `/api/demo/scenario` | The scripted statements (for the step-by-step player) |
| POST | `/api/demo/step/{n}` | Play statement n (1 clears memory first) |
| POST | `/api/benchmark/run` | Append-only log vs overwrite store vs MemoryMesh, in a separate in-memory database |

## 7. AI component

- **Why AI is needed:** turning free-text statements ("prod box web-01 got bumped to 3.12 last night") into structured facts. Rules can't do that reliably; an LLM can.
- **Why AI is *not* used for decisions:** decisions must be explainable, repeatable, and work offline. Rules do that better.
- **Output validation:** the LLM must return JSON. Pydantic validates it. Invalid output is retried once, then the system falls back to asking the user for structured input.
- **Attribute consistency:** the prompt includes existing attribute names for the subject and tells the model to reuse them. Names are normalised (lowercase, underscores), and `difflib` similarity ≥ 0.85 maps near-duplicates.
- **When the API is unavailable:** `/health` shows "LLM offline". Ingest accepts structured facts, the demo scenario carries pre-structured facts, and `/ask` returns the cited facts without phrasing.

## 8. Errors and security
- API key only in `.env` (never committed); `.env.example` in repo; `.gitignore` includes `.env` and `*.db`.
- All SQL uses parameterised queries (no string formatting) → no SQL injection.
- Input length limits on ingest text; dates validated by Pydantic.
- The frontend renders user text with `textContent`, never `innerHTML` → no stored XSS.
- Each browser gets a random 192-bit session id in an HttpOnly, SameSite=Lax cookie (Secure over HTTPS). It selects that visitor's private in-memory database; ids that don't match the expected format are replaced. At most 200 visitors' memories are kept (least recently used dropped), and one unused for 6 hours is dropped. One request at a time per visitor (per-session lock).
- No accounts: memory is tied to the browser, not a person. Sessions live in one server process, so several processes would need a shared store (Postgres per team in production).
- LLM calls have a timeout; failures never crash ingest.
- AI calls are rate-limited per visitor and overall (`backend/ratelimit.py`, HTTP 429), so a public deployment can't exhaust the free-tier quota.
- On a 429 from the provider, the client waits for `Retry-After` (up to 30 s) and retries once.

## 9. Folder structure

```
memorymesh/
├── backend/
│   ├── app.py            # FastAPI app, routes, static file serving
│   ├── db.py             # connection, schema creation, seed sources
│   ├── models.py         # Pydantic models
│   ├── engine.py         # decision rules (pure functions)
│   ├── cascade.py        # dependency cascade
│   ├── retrieval.py      # current / as-of / context queries
│   ├── extractor.py      # LLM prompt + JSON validation + fallback
│   ├── llm.py            # provider adapter (Gemini | Groq | none)
│   ├── ask.py            # question → lookup (LLM), and the rule-based answer with warnings
│   ├── benchmark.py      # append-only log, overwrite store vs MemoryMesh
│   ├── ratelimit.py      # per-visitor and overall limits on AI calls
│   ├── sessions.py       # private in-memory database per visitor (cookie, LRU cap, idle expiry)
│   ├── service.py        # framework-free logic behind each endpoint
│   └── scenarios/infra_demo.json
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── scripts/check_llm.py  # measures real LLM extraction
├── docs/screenshots/     # images used in the README
├── render.yaml           # Render free deployment
├── tests/                # engine, scenario, service, extractor, rate limit, benchmark, API
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
└── ARCHITECTURE.md
```

## 10. Demo scenario (fictional infrastructure)

| # | Source (trust) | Statement | Expected decision |
|---|---|---|---|
| 1 | CMDB (0.9) | web-01 prod runs Python 3.8 (from 10 Jan) | NEW |
| 2 | CMDB (0.9) | billing-service on web-01 pins pandas 1.3, which needs web-01's Python 3.8 | NEW (depends on #1) |
| 3 | Slack, dev (0.5) | web-01 staging runs Python 3.11 | COEXIST |
| 4 | Monitoring (0.8) | web-01 prod Python 3.8 detected | DUPLICATE (confidence ↑) |
| 5 | CMDB (0.9) | web-01 prod migrated to Python 3.12 on 1 Jun | SUPERSEDE #1 → **#2 NEEDS_REVIEW** |
| 6 | Intern note (0.3) | web-01 prod is on Python 3.9 | DISPUTED |
| 7 | Monitoring (0.8) | web-01 prod Python 3.12.4 | REFINE |
| 8 | Ticket (0.8) | Temporary admin access for user "dev-a" on web-01 until 15 Jun | NEW (expires) |
| 9 | CMDB (0.9) | web-01 on-call owner: team-alpha | NEW |
| 10 | CMDB (0.9) | from 1 Jul, on-call owner: team-beta | SUPERSEDE |
| 11 | Ticket (0.8) | web-01 is no longer behind lb-legacy | RETRACT |

Benchmark questions (expected answers fixed in advance): current prod Python; Python on 1 Mar; staging Python; who has admin access on 20 Jun (none); current on-call owner; is web-01 behind lb-legacy; which facts need review.
