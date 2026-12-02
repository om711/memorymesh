# Demo video script (about 3¾ minutes)

**Before recording:** open the deployed URL (or `uvicorn backend.app:app`) and wait for it to load. Click **Clear memory**. Zoom the browser to 110–125% so text is readable on video. Close other tabs and notifications.

Show the most impressive moment (the ripple at statement 8, then the graph) within the first 100 seconds.

---

### 0:00–0:20 · The problem
**Show:** the home page.
**Say:**
> "AI assistants are getting long-term memory, but facts change. A server gets upgraded, someone gets temporary access, a junior engineer posts something wrong. Most memory systems either pile up old and new facts, or overwrite and lose history. MemoryMesh decides what each new fact means for what's already known."

### 0:20–1:30 · Watch memory decide
**Click:** Play statement 1 → 5 → 6, then 8. Pause on each verdict.
**Say, as they appear:**
- Statement 1 (Added): "The asset database says web-01 prod runs Python 3.8."
- Statement 5 (Kept both): "Slack says staging runs 3.11. That's a different environment, so both stay true."
- Statement 6 (Confirmed): "Monitoring repeats 3.8: no duplicate, just more evidence and higher confidence."
- Statement 8 (Replaced + ripple): **slow down here.**
> "Now prod is upgraded to 3.12. The old fact isn't deleted, it becomes history. And because the billing service's pandas pin depended on Python 3.8, MemoryMesh flags it for review, and the invoice job that depends on the billing service too. That's the dependency cascade."

**Click:** **Show on graph** (in the pink ripple panel).
**Say:**
> "Here's the memory as a graph. The pink links are the cascade: the billing service depended on Python 3.8, which was just replaced, and the invoice job depends on the billing service. Every fact shows exactly who reported it and when."

### 1:30–2:05 · Trust, refinement, late and retracted facts
**Click:** Play statements 9 to 15, pausing briefly on 10, 11, 12 and 15.
**Say:**
- 10 (Disputed): "An intern note says 3.9. A low-trust source can't overwrite the asset database, so it goes to review instead."
- 11 (Refined): "Monitoring reports 3.12.4, a more specific version of the same fact."
- 12 (Filed as history): "An old audit export arrives late. It's stored as history and doesn't override the present."
- 15 (Retracted): "'No longer behind lb-legacy' closes that fact. History kept."

### 2:05–2:35 · See it over time, settle it as a human
**Click:** Timeline tab → Review tab → Reject claim on 3.9.
**Say:**
> "The timeline shows every version of web-01's Python, with the disputed claim on its own dashed row. Disputed and flagged facts wait here for a person. Rejecting the intern's claim keeps it in the audit trail but never makes it current."

### 2:35–3:00 · Plain English in, checked facts out
**Type:** `web-01 prod was bumped to Python 3.13 last night` → **Read statement** → point at the fact card → **Save to memory**.
**Say:**
> "You can also type in plain English. A free-tier model reads the sentence and works out the actual date from 'last night'. I can check and edit the facts before saving. The AI only reads. The decision itself is always made by tested rules, so it's explainable and still works if the AI is down."

### 3:00–3:30 · Evidence
**Click:** Compare tab → Run comparison.
**Say:**
> "Same fifteen statements into three designs. An append-only log gets 4 of 10 questions right, an overwrite store 5, MemoryMesh 10, and it's the only one that flags the dependent facts. These are our own scenario and simplified baselines, not general benchmarks. With the real model, extraction gave the correct memory decision on all 15 statements."

### 3:30 · Close
> "MemoryMesh: memory that knows what changed, what it affects, and who to ask. Thank you."

---

**Backup:** record this once early. If the live demo fails during judging, play the recording.
