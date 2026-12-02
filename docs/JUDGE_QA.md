# Likely judge questions and honest answers

### Originality
**"Isn't this just Mem0 or Zep?"**
No, and we say so in the README. Mem0 has an LLM choose add/update/delete per fact. Graphiti (Zep) tracks when facts were valid and invalidates contradicted ones. We don't claim validity dates or provenance as new. What we add: a transitive **dependency cascade** that flags affected facts; **trust-gated** conflicts, where a weaker source can't overwrite a stronger one and goes to review; facts that **coexist per environment**; and **rule-based decisions**, with the LLM only extracting.

**"What's the single most novel part?"**
The cascade. When web-01's Python changes, the billing service's library pin and the invoice job that depends on it are both flagged automatically, with the reason chain shown.

**"The brief asks for a memory graph and a provenance tracker. Where are they?"**
The Graph tab. Subjects are columns ordered by dependency, facts are nodes, and "depends on" and "replaced by" are links, with the cascade path in magenta. Selecting a fact lists every source that reported it, with trust, date and the original sentence. The README has a table mapping each expected output to where it lives.

### Model and AI choices
**"Why not let the LLM make the decision?"**
Decisions must be explainable, repeatable and testable. Rules give the same answer every time and come with a reason sentence. The LLM is good at reading messy text, so that's all it does. It also means the demo keeps working if the API is down.

**"Which model, and why?"**
`openai/gpt-oss-120b` on Groq's free tier: a current production model there, JSON output mode, fast, and Groq's free tier doesn't train on your data. Gemini is supported as a switch in `.env`.

**"How accurate is the extraction?"**
On our 15 statements: 15/15 correct memory decisions and 13/15 exact field matches with the real model. It's small and hand-written, so we don't present it as a general benchmark. `scripts/check_llm.py` reproduces it.

**"What if the model makes something up?"**
It's told never to invent facts, its output is validated, and the user sees and can edit the facts before saving. Trust and review rules still apply after that.

### Data and evaluation
**"Didn't you write the test so you'd win?"**
Partly, yes: the questions cover the situations the problem statement lists, which is what the system is built for. We say this on the Compare screen. The baselines get identical structured facts, so only memory logic differs, and some of their correct answers are coincidences.

**"Where do trust scores come from?"**
They're fixed per source in `db.py` (asset database 0.9, intern note 0.3). Learning trust from review outcomes is future work.

### Architecture and scalability
**"Will SQLite scale?"**
Not for many concurrent users. It's one connection behind a lock. The schema is plain SQL and ports to Postgres. Decisions only look at facts with the same subject and property (indexed), so cost per new fact stays small as memory grows.

**"What happens with thousands of dependencies?"**
The cascade is a breadth-first walk with a visited set, so each dependent is visited once and cycles can't loop. There's a test for a cycle.

### Security
**"Can someone abuse your public demo?"**
AI calls are rate-limited per visitor and overall. The free tier returns 429 instead of charging. The key lives only in the server's environment, never in the repo or browser. All user text is inserted as text, not HTML (tested with an `<img onerror>` payload), and SQL is parameterised (tested). There's no login, which is a known limitation.

### Adoption and impact
**"Who would use this?"**
Teams running an AI assistant over operational knowledge: DevOps, IT helpdesks, platform teams. Stale answers there cause real incidents, like "which Python is prod on?" or "who has admin access?".

**"What's next?"**
Connectors from a real asset database, monitoring and tickets; question answering with cited facts; learned trust; Postgres and authentication.

### Third-party and AI use
**"Did you use AI to build it?"**
Yes: Claude (Anthropic) helped with code, tests and docs, and it's disclosed in the README. Be ready to explain `engine.py` (the decision order), `memory.py` (cascade) and `extractor.py` (validation) yourself.

---

## Five things to be able to explain without notes
1. The order of checks in `engine.decide()`: retraction → no match → duplicate → refine → older → trust → replace.
2. Why "expired" is computed at query time, not stored.
3. How the cascade avoids infinite loops.
4. Why the LLM never makes the decision.
5. What the comparison does and doesn't prove.
