# Submission checklist: SNH'26

Deadline: **6 Dec 2026**. Aim to submit on **5 Dec**.

## Checklist
| Item | Status |
|---|---|
| All tests pass on laptop (`python -m pytest -q`) | ☐ |
| Repo pushed to GitHub; **public** or shared with organisers | ☐ |
| `.env` and `memorymesh.db` are NOT in the repo (`git status` / GitHub file list) | ☐ |
| Deployed on Render; `/api/health` shows `"llm_enabled": true` | ☐ |
| Live URL opened from a phone on mobile data | ☐ |
| README: live URL and video link filled in | ☐ |
| Demo video recorded (3–4 min), uploaded, link viewable without login | ☐ |
| Backup copy of repo zip + video saved offline | ☐ |
| Practised the five "explain without notes" items in `docs/JUDGE_QA.md` | ☐ |
| Submission form filled in using the text below | ☐ |

## Ready-to-paste field text

**Participant name:** Ketan Khandelwal
**Registration ID:** _(fill in)_
**Track:** AI (Track 1)
**Problem statement:** SNH-AI-03 · MemoryMesh (Conflict-Aware Long-Term AI Memory)
**Project title:** MemoryMesh: conflict-aware long-term memory for AI assistants

**Solution overview (short):**
MemoryMesh is a memory layer for AI assistants that keeps knowledge correct as facts change. For every new fact it decides whether to replace, refine, keep alongside, file as history, or dispute what is already known, using validity dates, source trust and environment. Nothing is deleted: every version keeps its source and dates, so the assistant can answer "what is true now?" and "what was true on 1 March?". When a fact changes, every fact that depended on it is flagged for a person to re-check. A free-tier LLM only turns plain English into structured facts. Every decision is made by unit-tested rules, so it is explainable and still works if the AI is unavailable.

**Key features:**
- Nine explainable decisions (Added, Kept both, Confirmed, Refined, Replaced, Filed as history, Disputed, Retracted, Needs review), each with a plain-English reason
- Transitive, cycle-safe dependency cascade that flags affected facts
- Trust-gated conflicts: weaker sources can't overwrite stronger ones; they go to a human review queue
- Validity dates, expiry and "as it was on" queries; no data deleted
- Plain-English input via a free-tier LLM, with editable preview before saving
- Memory graph: dependency and replacement links with the cascade path highlighted; per-fact provenance (every source, date and original sentence)
- Step-by-step demo player, decision log, timeline, review queue, and live comparison against two simpler memory designs

**Technology stack:** Python 3.11, FastAPI, Pydantic, SQLite; Groq API (`openai/gpt-oss-120b`, free tier) via httpx; plain HTML/CSS/JavaScript; pytest; Render.

**Technical architecture / workflow:**
Statement (plain English or structured) → AI reader extracts facts (validated, user-editable) → decision engine compares with current facts for the same subject, property and environment, using validity dates and source trust → decision applied in one database transaction and logged with a reason → if a fact was replaced or retracted, dependent facts are flagged (breadth-first, cycle-safe) → retrieval answers "now" or "as of a date". Diagram in README and ARCHITECTURE.md.

**AI / model / dataset details:**
Model: `openai/gpt-oss-120b` served by Groq (free tier, reasoning effort low), used only to extract structured facts from text; JSON output, validated, one retry, prompt cache, rate-limited. Gemini supported as an alternative. Dataset: a 15-statement fictional infrastructure scenario written for this project; no real or personal data. Measured on 1 Dec 2026: 15/15 correct memory decisions and 13/15 exact fact matches with the real model; comparison 10/10 vs 5/10 and 4/10 for two simplified baselines (own scenario; caveats in README).

**Third-party disclosure:** FastAPI, Starlette, Uvicorn, Pydantic, python-dotenv, httpx, pytest; Groq API (gpt-oss-120b); Google Fonts (Atkinson Hyperlegible, JetBrains Mono); Render hosting. Mem0 and Graphiti/Zep studied for positioning only, no code used. Development assisted by Claude (Anthropic).

**GitHub:** _(fill in)_
**Live demo:** _(fill in Render URL)_
**Demo video:** _(fill in)_
