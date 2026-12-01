"""Framework-free application logic behind every API endpoint.

app.py only validates HTTP input and calls these functions, so all of this
is testable with plain pytest (no web server needed).
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import date

from . import db, retrieval
from .engine import NewFact, norm_subject
from .memory import IngestError, NotFoundError, ingest_fact, review_fact
from .scenario import load_file, run_scenario

MAX_FACTS_PER_REQUEST = 20


def _today(today: str | None) -> str:
    return today or date.today().isoformat()


def _summary(results: list[dict]) -> dict:
    counts = Counter(r["action"] for r in results)
    counts["NEEDS_REVIEW"] += sum(len(r.get("cascade", [])) for r in results)
    return {k: v for k, v in counts.items() if v}


def health(conn: sqlite3.Connection) -> dict:
    n = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    return {"status": "ok", "database": "ok", "facts": n,
            "llm": "not configured (Milestone 3)"}


def list_sources(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY trust DESC")]


def ingest(conn, source_id: int, text: str | None = None,
           facts: list[dict] | None = None, observed_at: str | None = None) -> dict:
    """Ingest structured facts. Free text needs the extractor (Milestone 3)."""
    if not facts:
        if text and text.strip():
            raise IngestError("Free-text extraction is not enabled yet (Milestone 3). "
                              "Send structured 'facts' for now.")
        raise IngestError("Provide 'facts' (or 'text' once extraction is enabled).")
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
    return {"results": results, "summary": _summary(results)}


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
