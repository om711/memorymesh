"""Framework-free application logic behind every API endpoint.

app.py only validates HTTP input and calls these functions, so all of this
is testable with plain pytest (no web server needed).
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import date

from . import ask as ask_mod
from . import benchmark, db, extractor, retrieval
from .engine import NewFact, norm_subject
from .llm import LLMClient
from .memory import IngestError, NotFoundError, ingest_fact, review_fact
from .scenario import load_file, run_scenario

MAX_FACTS_PER_REQUEST = 20


def _today(today: str | None) -> str:
    return today or date.today().isoformat()


def _summary(results: list[dict]) -> dict:
    counts = Counter(r["action"] for r in results)
    counts["NEEDS_REVIEW"] += sum(len(r.get("cascade", [])) for r in results)
    return {k: v for k, v in counts.items() if v}


def health(conn: sqlite3.Connection, llm: LLMClient | None = None) -> dict:
    n = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    return {"status": "ok", "database": "ok", "facts": n,
            "llm": llm.describe() if llm else "off (structured input only)",
            "llm_enabled": bool(llm and llm.enabled)}


def list_sources(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY trust DESC")]


def vocabulary(conn) -> tuple[dict[str, list[str]], list[str]]:
    """Subjects -> attributes already in memory, plus known contexts (for the prompt)."""
    vocab: dict[str, list[str]] = {}
    for r in conn.execute("SELECT DISTINCT subject, attribute FROM facts ORDER BY subject"):
        vocab.setdefault(r["subject"], []).append(r["attribute"])
    contexts = [r[0] for r in conn.execute(
        "SELECT DISTINCT context FROM facts WHERE context IS NOT NULL")]
    return vocab, contexts


def extract_preview(conn, text: str, observed_at: str | None = None,
                    llm: LLMClient | None = None) -> dict:
    """Run the extractor without saving anything (lets the UI show and edit facts)."""
    vocab, contexts = vocabulary(conn)
    return extractor.extract(text, observed_at or date.today().isoformat(), llm,
                             vocab, contexts)


def ingest(conn, source_id: int, text: str | None = None,
           facts: list[dict] | None = None, observed_at: str | None = None,
           llm: LLMClient | None = None) -> dict:
    """Ingest structured facts, or extract them from free text with the LLM first."""
    if db.source_by_id(conn, source_id) is None:
        raise IngestError(f"Unknown source_id {source_id}")
    extraction = None
    if not facts:
        if not (text and text.strip()):
            raise IngestError("Provide 'facts' or 'text'.")
        extraction = extract_preview(conn, text, observed_at, llm)
        facts = extraction["facts"]
        if not facts:
            raise IngestError("No facts could be extracted from that text. "
                              "Rephrase it or enter the fact manually.")
    if len(facts) > MAX_FACTS_PER_REQUEST:
        raise IngestError(f"At most {MAX_FACTS_PER_REQUEST} facts per request")

    default_from = observed_at or date.today().isoformat()
    results = []
    for fd in facts:
        fact = NewFact(
            subject=fd["subject"], attribute=fd["attribute"], value=fd["value"],
            valid_from=fd.get("valid_from") or default_from,
            context=fd.get("context"), valid_until=fd.get("valid_until"),
            is_retraction=bool(fd.get("is_retraction", False)),
        )
        results.append(ingest_fact(conn, fact, source_id, raw_text=text,
                                   depends_on=fd.get("depends_on")))
    return {"results": results, "summary": _summary(results), "extraction": extraction}


def list_facts(conn, status=None, subject=None, today=None) -> list[dict]:
    return retrieval.all_facts(conn, _today(today), status=status, subject=subject)


def facts_as_of(conn, on_date: str, subject=None, attribute=None, context=None) -> list[dict]:
    return retrieval.facts_as_of(conn, on_date, subject=subject,
                                 attribute=attribute, context=context)


def list_subjects(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT subject,
                  COUNT(*) AS fact_count,
                  SUM(status IN ('disputed', 'needs_review')) AS needs_attention
           FROM facts GROUP BY subject ORDER BY subject"""
    ).fetchall()
    return [dict(r) for r in rows]


def subject_timeline(conn, subject: str, today=None) -> dict:
    rows = retrieval.timeline(conn, subject, _today(today))
    if not rows:
        raise NotFoundError(f"No facts for subject '{norm_subject(subject)}'")
    return {"subject": norm_subject(subject), "facts": rows}


def list_decisions(conn, limit: int = 200) -> list[dict]:
    return retrieval.decisions(conn, max(1, min(limit, 1000)))


def get_review_queue(conn, today=None) -> list[dict]:
    return retrieval.review_queue(conn, _today(today))


def review(conn, fact_id: int, action: str, today=None) -> dict:
    return review_fact(conn, fact_id, action, today)


def demo_reset(conn) -> dict:
    db.reset_db(conn)
    return {"status": "reset"}


def demo_load(conn, name: str = "infra_demo.json") -> dict:
    """Reset, then replay the scripted scenario. Safe to run repeatedly."""
    scenario = load_file(name)
    db.reset_db(conn)
    results = run_scenario(conn, scenario)
    return {"scenario": scenario["name"], "results": results,
            "summary": _summary(results)}


def demo_scenario(name: str = "infra_demo.json") -> dict:
    """The scripted statements, for the step-by-step demo player."""
    scenario = load_file(name)
    return {
        "name": scenario["name"],
        "description": scenario.get("description", ""),
        "steps": [{"index": i, "source": s["source"], "text": s["text"]}
                  for i, s in enumerate(scenario["steps"], start=1)],
    }


def demo_step(conn, index: int, name: str = "infra_demo.json") -> dict:
    """Play one scripted statement (structured facts, no LLM needed).

    Step 1 clears memory first, so the demo always starts clean.
    """
    scenario = load_file(name)
    steps = scenario["steps"]
    if not 1 <= index <= len(steps):
        raise NotFoundError(f"Step {index} doesn't exist (1-{len(steps)})")
    if index == 1:
        db.reset_db(conn)
    step = steps[index - 1]
    one = {"name": scenario["name"], "steps": [step]}
    results = run_scenario(conn, one)
    for r in results:
        r["step"] = index
    return {"step": index, "total": len(steps), "source": step["source"],
            "text": step["text"], "results": results, "summary": _summary(results)}


def run_benchmark() -> dict:
    """Append-only log vs overwrite store vs MemoryMesh on the scenario questions."""
    return benchmark.run()


def memory_graph(conn, today=None) -> dict:
    """Facts as nodes; 'depends on' and 'replaced by' links as edges.

    Also returns, for each fact, every source that reported it (provenance)
    and the subject ordering by dependency depth (for a left-to-right layout).
    """
    facts = retrieval.all_facts(conn, _today(today))
    by_id = {f["id"]: f for f in facts}
    edges = [{"from": r["fact_id"], "to": r["depends_on_fact_id"], "type": "depends_on"}
             for r in conn.execute("SELECT fact_id, depends_on_fact_id FROM dependencies")]
    edges += [{"from": f["id"], "to": f["superseded_by"], "type": "replaced_by"}
              for f in facts if f["superseded_by"]]

    evidence: dict[int, list[dict]] = {}
    for r in conn.execute(
            """SELECT ev.fact_id, ev.observed_at, ev.raw_text, s.name AS source_name, s.trust
               FROM evidence ev JOIN sources s ON s.id = ev.source_id ORDER BY ev.id"""):
        evidence.setdefault(r["fact_id"], []).append(
            {"source": r["source_name"], "trust": r["trust"], "observed_at": r["observed_at"],
             "text": r["raw_text"]})
    for f in facts:
        f["evidence"] = evidence.get(f["id"], [])

    # Subject depth: 0 if it depends on nothing, else 1 + depth of what it depends on.
    deps: dict[str, set[str]] = {}
    for e in edges:
        if e["type"] == "depends_on":
            a, b = by_id[e["from"]]["subject"], by_id[e["to"]]["subject"]
            if a != b:
                deps.setdefault(a, set()).add(b)
    depth: dict[str, int] = {}

    def walk(s: str, seen: frozenset = frozenset()) -> int:
        if s in depth:
            return depth[s]
        if s in seen:                      # dependency cycle between subjects
            return 0
        d = 1 + max((walk(t, seen | {s}) for t in deps.get(s, ())), default=-1)
        depth[s] = d
        return d

    subjects = sorted({f["subject"] for f in facts})
    for s in subjects:
        walk(s)
    order = sorted(subjects, key=lambda s: (depth[s], s))
    return {"nodes": facts, "edges": edges,
            "subjects": [{"subject": s, "depth": depth[s]} for s in order]}


def vocabulary_info(conn) -> dict:
    """What memory knows about: subjects, their properties, and environments."""
    vocab, contexts = vocabulary(conn)
    return {"subjects": vocab, "contexts": sorted(contexts)}


def ask(conn, question: str | None = None, subject: str | None = None,
        attribute: str | None = None, context: str | None = None,
        on_date: str | None = None, llm: LLMClient | None = None, today=None) -> dict:
    """Answer from memory. A question goes through the AI to become a lookup;
    a subject + property skips the AI. The answer itself is always rule-based."""
    today = _today(today)
    notes: list[str] = []
    if question and question.strip():
        vocab, contexts = vocabulary(conn)
        if not vocab:
            raise IngestError("Memory is empty. Play the scenario or add a statement first.")
        parsed = ask_mod.parse_question(question, today, llm, vocab, contexts)
        lookup, notes, method = dict(parsed["lookup"]), list(parsed["notes"]), "ai"
        if on_date:
            lookup["date"] = on_date             # an explicit date wins over the question's
    else:
        if not (subject and subject.strip() and attribute and attribute.strip()):
            raise IngestError("Ask a question, or choose a subject and a property.")
        lookup, method = {"subject": subject, "attribute": attribute,
                          "context": context or None, "date": on_date}, "form"
    result = ask_mod.answer(conn, lookup["subject"], lookup["attribute"], lookup["context"],
                            lookup["date"], today)
    result.update(question=question if method == "ai" else None, method=method, notes=notes,
                  model=llm.describe() if method == "ai" and llm else None)
    return result
