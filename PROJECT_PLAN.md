# MemoryMesh — Project Plan

**Event:** SpectoV SNH'26 · **Track:** AI (Track 1) · **Problem statement:** SNH-AI-03 MemoryMesh (Conflict-Aware Long-Term AI Memory)
**Entry:** Individual · **Build window:** 2 days (1–2 Dec 2026) · **Submission deadline:** 6 Dec 2026
**Constraints:** Python backend, plain HTML/CSS/JS frontend, free-tier LLM only

Status legend: `NOT STARTED` · `IN PROGRESS` · `DONE` · `TESTED` · `BLOCKED`

---

## 1. Problem definition

**The problem.** AI assistants that "remember" things usually do one of two naive things when new information arrives:
- **Append** it → the store now holds both "web-01 runs Python 3.8" and "web-01 runs Python 3.12", and retrieval may return the stale one.
- **Overwrite / delete** the old fact → history is lost, so the system can no longer answer "what was true in March?" or "who told us that?"

Neither approach handles facts that are **true in different contexts** (prod vs staging), **time-limited** (access until Friday), **reported by sources of different reliability**, or **dependent on other facts** (a library pinned to the old Python version).

**Target users.** Teams that run an AI assistant over operational knowledge: DevOps / IT ops teams, internal IT helpdesks, platform teams. The demo domain is **IT infrastructure knowledge**, the same domain as the official problem statement's example.

**Real-world use case.** An on-call engineer asks the ops assistant "What Python version does web-01 prod run, and is anything affected by the upgrade?" The assistant must answer with the *current* fact, cite where it came from, show the history, and warn that the billing service's library pin depends on the old version.

### Existing solutions (researched 30 Nov 2026), honestly stated
| Tool | What it already does | Gap we target |
|---|---|---|
| **Mem0** (open source) | LLM decides ADD / UPDATE / DELETE / NOOP per new fact. v3 reportedly moved to ADD-only extraction. | DELETE loses history; context-dependent facts can get collapsed and one deleted (publicly documented failure mode). |
| **Graphiti / Zep** (open source) | Bi-temporal knowledge graph: valid time and ingestion time, contradiction → edge invalidation, provenance. | Mature, but needs Neo4j/FalkorDB. Didn't find dependency-cascade re-verification or trust-gated rejection as headline features. |

**What we must NOT claim as novel:** bi-temporal tracking, provenance, LLM-based conflict classification. They exist (Graphiti, Mem0). We implement them because the problem statement requires them.

**Our differentiators (claim as "our approach", not "world first"):**
1. **Dependency cascade:** when a fact is superseded, every fact that depended on it is flagged `NEEDS_REVIEW` with a reason. ← main wow feature
2. **Trust-gated conflicts:** a low-trust source can't silently overwrite a high-trust fact. The new claim goes to a `DISPUTED` review queue instead.
3. **Context-scoped coexistence:** "Python 3.11 on staging" and "Python 3.12 on prod" both stay active, which directly addresses the Mem0 failure mode above.
4. **Deterministic, explainable decision engine:** the LLM only *extracts* structured facts. The replace/modify/coexist/reject decision is made by transparent, unit-tested rules, with every decision logged with a human-readable reason. This also keeps us inside free-tier LLM limits.
5. **Reproducible mini-benchmark:** a naive append-only store and MemoryMesh run on the same conflicting scenario, scored live.

---

## 2. Proposed solution

**Vision:** A memory layer for AI assistants that keeps knowledge *correct over time*, not just *stored*.

**Main workflow**
1. A statement arrives with a **source** (CMDB, monitoring, Slack message, intern note), each with a trust level, and an **observed date**.
2. **Extractor** (free-tier LLM, with a structured-input fallback) turns it into facts: `subject · attribute · value · context · valid_from · valid_until · depends_on`.
3. The **conflict engine** compares each fact with existing facts on the same subject + attribute and decides one of:

| Decision | Maps to brief | When |
|---|---|---|
| `NEW` | — | Nothing known about this subject + attribute yet |
| `DUPLICATE` | reject (reinforce) | Same value, same context → add provenance, raise confidence |
| `COEXIST` | coexist | Different value, **different context** |
| `SUPERSEDE` | replace | Different value, same context, newer, source trust ≥ current |
| `REFINE` | modify | More specific value of the same thing (3.12 → 3.12.4) |
| `DISPUTED` | reject | Contradicts a fact from a **more trusted** source → review queue |
| `RETRACT` | replace (with nothing) | "X is no longer…" → close validity of the old fact |
| `EXPIRED` | — | `valid_until` has passed (evaluated at query time) |

4. **Cascade:** on `SUPERSEDE` / `RETRACT`, facts that depend on the old fact become `NEEDS_REVIEW`.
5. **Retrieval:** "what is true now", "what was true on date X", per-context answers, every answer citing its source.
6. **UI** shows the decision log, the memory table with status badges, a per-subject timeline, the review queue and the benchmark.

---

## 3. Feature prioritisation

### P0 — must work in the demo
| # | Feature | Status |
|---|---|---|
| P0-1 | SQLite schema: sources (with trust), facts (bi-temporal), decisions, dependencies | TESTED |
| P0-2 | Conflict engine (all 8 decisions above), pure Python, unit-tested | TESTED |
| P0-3 | Dependency cascade → `NEEDS_REVIEW` with reason | TESTED |
| P0-4 | Temporal queries: current, as-of date, expiry | TESTED |
| P0-5 | Structured ingest API and demo scenario loader (runs with no LLM) | DONE (API tests pending on laptop) |
| P0-6 | LLM extractor (free tier) with fallback to structured mode | DONE (fake-LLM tested; real accuracy pending) |
| P0-7 | UI: ingest panel, decision log, memory table, review queue | DONE (browser-tested) |
| P0-8 | Per-subject timeline view | DONE (browser-tested) |

### P1 — strongly improves competitiveness
| # | Feature | Status |
|---|---|---|
| P1-1 | Mini-benchmark: naive append-only store vs MemoryMesh, scored live | DONE (10/10 vs 5/10 vs 4/10, measured) |
| P1-2 | `/ask` question answering with cited facts (LLM phrasing, falls back to raw facts) | DEFERRED to future work (scope) |
| P1-3 | Review queue actions (accept / reject a disputed fact) | TESTED (service layer) |
| P1-4 | Public deployment (Render free tier or similar) | READY (render.yaml); deploy pending |

### P2 — only if time remains
| # | Feature |
|---|---|
| P2-1 | Graph view (vis-network via CDN) |
| P2-2 | "Time-travel" date slider over the whole memory (DONE as an "as it was on" date filter) |
| P2-3 | Late-arriving historical facts that split an existing validity window |
| P2-4 | Embedding-based fuzzy matching of attributes |

**Cut order if behind schedule:** P2 entirely → P1-4 (record locally instead) → P1-2 LLM phrasing (show raw cited facts) → never cut P0-2/P0-3.

---

## 4. Success criteria (to be measured, not assumed)
- All engine unit tests pass (`pytest`). Count reported from the actual run.
- Demo scenario (~12 conflicting statements) runs end-to-end, repeatably, with LLM on **and** off.
- On the scenario question set, report MemoryMesh vs naive accuracy **as actually measured**. The set is small and hand-built, and we say so.
- Every fact on screen shows its source and validity window.

---

## 5. Two-day build plan

**Before you start coding (rule check):** the official pages say the build phase starts 1 Dec. They don't say whether code written before kick-off is allowed. Plan tonight, write code from 1 Dec. Disclose anything reused (e.g. snippets from earlier projects).

### Day 1 (1 Dec): backend works end-to-end without any LLM
| Block | Hours | Work | Done when |
|---|---|---|---|
| 1 | 1.5 | Repo, venv, FastAPI skeleton, SQLite schema, seed sources, `/api/health` | Server starts; tables exist |
| 2 | 3 | `engine.py` decision rules (pure functions) + `pytest` tests for each decision | All rule tests pass |
| 3 | 2 | Cascade, expiry, as-of queries | Superseding Python version flags the dependent fact |
| 4 | 2 | Structured ingest API, scenario loader (`scenarios/infra_demo.json`), decisions API | Whole scenario runs via API; log looks right |
| — | 0.5 | Update HANDOVER.md | |

**Day 1 checkpoint:** if Block 2 isn't passing by the evening, stop and fix it. Everything else depends on it.

### Day 2 (2 Dec): AI, UI, proof
| Block | Hours | Work | Done when |
|---|---|---|---|
| 1 | 2 | `llm.py` (provider switch + timeout + fallback), extractor prompt, attribute-name reuse | Free text → correct structured facts on scenario lines |
| 2 | 3 | Frontend: ingest panel, decision log, memory table w/ badges, review queue, timeline | Judge can follow the scenario visually |
| 3 | 2 | Benchmark page + `/ask` | Numbers come from a live run |
| 4 | 1.5 | Deploy, README draft | Public URL works from a phone |

### 3–6 Dec: no new features
Testing pass, bug register, README / docs, architecture diagram, demo video (3–4 min), backup recording, submit by **5 Dec** to leave a day of buffer.

---

## 6. Key risks
| Risk | Impact | Mitigation |
|---|---|---|
| LLM names the same attribute differently ("python version" vs "python_version") | Missed conflicts | Send existing attribute names for that subject in the prompt; normalise; `difflib` similarity ≥ 0.85 |
| Free-tier rate limits / outage during judging | Demo breaks | ≤1 LLM call per ingest; structured fallback; scenario runs with LLM off |
| Free-tier provider may use prompts for training | Data exposure | Demo uses fictional infrastructure only; no real hostnames or secrets |
| Scope creep (graph view, embeddings) | Unfinished P0 | Strict cut order above |
| Judge asks "isn't this just Mem0/Zep?" | Originality score | Answer with the comparison table in §1 honestly; show cascade + trust gating live |
