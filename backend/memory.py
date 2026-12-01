"""Applies engine decisions to the database and runs the dependency cascade."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone

from . import engine as E
from .db import source_by_id

CURRENT_STATUSES = ("active", "needs_review")


class IngestError(ValueError):
    """Bad input (unknown source, bad date, empty value...)."""


class NotFoundError(LookupError):
    """Requested fact / subject does not exist."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check_date(d: str | None, field: str) -> None:
    if d is None:
        return
    try:
        date.fromisoformat(d)
    except (TypeError, ValueError):
        raise IngestError(f"{field} must be YYYY-MM-DD, got {d!r}")


def _existing(conn, subject, attribute) -> list[E.ExistingFact]:
    rows = conn.execute(
        """SELECT f.id, f.value, f.context, f.valid_from, s.name, s.trust
           FROM facts f JOIN sources s ON s.id = f.source_id
           WHERE f.subject = ? AND f.attribute = ? AND f.status IN (?, ?)""",
        (subject, attribute, *CURRENT_STATUSES),
    ).fetchall()
    return [E.ExistingFact(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]


def _insert_fact(conn, f: E.NewFact, status, source, raw_text, valid_to=None) -> int:
    cur = conn.execute(
        """INSERT INTO facts (subject, attribute, value, context, status, valid_from,
                              valid_to, valid_until, recorded_at, source_id,
                              confidence, raw_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (f.subject, f.attribute, f.value, f.context, status, f.valid_from,
         valid_to, f.valid_until, _now(), source["id"], source["trust"], raw_text),
    )
    fact_id = cur.lastrowid
    _add_evidence(conn, fact_id, source, f.valid_from, raw_text)
    return fact_id


def _add_evidence(conn, fact_id, source, observed_at, raw_text) -> None:
    conn.execute(
        "INSERT INTO evidence (fact_id, source_id, observed_at, raw_text) VALUES (?, ?, ?, ?)",
        (fact_id, source["id"], observed_at, raw_text),
    )


def _log(conn, fact_id, target_id, action, reason, source=None, raw_text=None,
         method="rule") -> None:
    conn.execute(
        """INSERT INTO decisions (fact_id, target_fact_id, action, reason, method,
                                  source_id, raw_text, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (fact_id, target_id, action, reason, method,
         source["id"] if source else None, raw_text, _now()),
    )


def _close(conn, fact_id, status, valid_to, superseded_by=None) -> None:
    conn.execute(
        "UPDATE facts SET status = ?, valid_to = ?, superseded_by = ? WHERE id = ?",
        (status, valid_to, superseded_by, fact_id),
    )


def _fact_label(conn, fact_id) -> str:
    r = conn.execute(
        "SELECT subject, attribute, value, context FROM facts WHERE id = ?", (fact_id,)
    ).fetchone()
    ctx = f", {r['context']}" if r["context"] else ""
    return f"#{fact_id} {r['subject']} {r['attribute']} = '{r['value']}'{ctx}"


def _find_current(conn, subj, attr, ctx):
    return conn.execute(
        """SELECT id FROM facts WHERE subject = ? AND attribute = ? AND context IS ?
           AND status IN (?, ?) ORDER BY valid_from DESC LIMIT 1""",
        (subj, attr, ctx, *CURRENT_STATUSES),
    ).fetchone()


def _resolve_dependencies(conn, fact_id, depends_on, own_context=None) -> list[str]:
    """Link fact_id to the CURRENT facts it depends on. Returns warnings.

    If the dependency gives no context (common with LLM extraction), try the
    dependent fact's own context, then the only current fact for that
    subject + attribute if there is exactly one.
    """
    warnings = []
    for dep in depends_on or []:
        subj = E.norm_subject(dep["subject"])
        attr = E.norm_attribute(dep["attribute"])
        ctx = E.norm_context(dep.get("context"))
        row = _find_current(conn, subj, attr, ctx)
        if row is None and ctx is None and own_context is not None:
            row = _find_current(conn, subj, attr, own_context)
        if row is None and ctx is None:
            rows = conn.execute(
                """SELECT id FROM facts WHERE subject = ? AND attribute = ?
                   AND status IN (?, ?)""", (subj, attr, *CURRENT_STATUSES)).fetchall()
            row = rows[0] if len(rows) == 1 else None
        if row is None:
            warnings.append(f"Dependency not found: {subj} {attr} ({ctx or 'general'})")
            continue
        conn.execute(
            "INSERT OR IGNORE INTO dependencies (fact_id, depends_on_fact_id) VALUES (?, ?)",
            (fact_id, row["id"]),
        )
    return warnings


def cascade(conn, root_fact_id: int, cause: str) -> list[dict]:
    """Flag every active fact that (directly or transitively) depends on root.

    Breadth-first, with a visited set so dependency cycles can't loop forever.
    """
    flagged = []
    queue = [(root_fact_id, cause)]
    seen = {root_fact_id}
    while queue:
        fid, why = queue.pop(0)
        rows = conn.execute(
            """SELECT d.fact_id, f.status FROM dependencies d
               JOIN facts f ON f.id = d.fact_id WHERE d.depends_on_fact_id = ?""",
            (fid,),
        ).fetchall()
        for r in rows:
            dep_id = r["fact_id"]
            if dep_id in seen:
                continue
            seen.add(dep_id)
            if r["status"] != "active":
                continue
            conn.execute("UPDATE facts SET status = 'needs_review' WHERE id = ?", (dep_id,))
            reason = (f"Depends on {_fact_label(conn, fid)}, which {why}. "
                      f"Re-verify {_fact_label(conn, dep_id)}.")
            _log(conn, dep_id, fid, E.NEEDS_REVIEW, reason, method="cascade")
            flagged.append({"fact_id": dep_id, "because_of": fid, "reason": reason})
            queue.append((dep_id, "is now under review"))
    return flagged


def ingest_fact(conn: sqlite3.Connection, fact: E.NewFact, source_id: int,
                raw_text: str | None = None,
                depends_on: list[dict] | None = None) -> dict:
    """Run one structured fact through the engine and persist the outcome."""
    source = source_by_id(conn, source_id)
    if source is None:
        raise IngestError(f"Unknown source_id {source_id}")
    if not fact.subject.strip() or not fact.attribute.strip() or not fact.value.strip():
        raise IngestError("subject, attribute and value are required")
    _check_date(fact.valid_from, "valid_from")
    _check_date(fact.valid_until, "valid_until")

    f = fact.normalised()
    decision = E.decide(f, source["name"], source["trust"],
                        _existing(conn, f.subject, f.attribute))
    fact_id, flagged, warnings = None, [], []

    with conn:  # one transaction per fact
        a = decision.action
        if a in (E.NEW, E.COEXIST):
            fact_id = _insert_fact(conn, f, "active", source, raw_text)

        elif a == E.DUPLICATE:
            _add_evidence(conn, decision.target_id, source, f.valid_from, raw_text)
            conn.execute(
                "UPDATE facts SET confidence = MIN(1.0, confidence + 0.1) WHERE id = ?",
                (decision.target_id,),
            )

        elif a == E.SUPERSEDE:
            fact_id = _insert_fact(conn, f, "active", source, raw_text)
            _close(conn, decision.target_id, "historical", f.valid_from, fact_id)
            flagged = cascade(conn, decision.target_id,
                              f"was superseded by #{fact_id} ('{f.value}')")

        elif a == E.REFINE:
            fact_id = _insert_fact(conn, f, "active", source, raw_text)
            _close(conn, decision.target_id, "historical", f.valid_from, fact_id)
            # Dependents of the coarse fact now depend on the refined one.
            conn.execute(
                """UPDATE OR IGNORE dependencies SET depends_on_fact_id = ?
                   WHERE depends_on_fact_id = ?""",
                (fact_id, decision.target_id),
            )
            conn.execute("DELETE FROM dependencies WHERE depends_on_fact_id = ?",
                         (decision.target_id,))

        elif a == E.HISTORICAL:
            nxt = conn.execute(
                """SELECT MIN(valid_from) FROM facts
                   WHERE subject = ? AND attribute = ? AND context IS ?
                   AND status != 'disputed' AND valid_from > ?""",
                (f.subject, f.attribute, f.context, f.valid_from),
            ).fetchone()[0]
            fact_id = _insert_fact(conn, f, "historical", source, raw_text, valid_to=nxt)

        elif a == E.DISPUTED:
            if not f.is_retraction:
                fact_id = _insert_fact(conn, f, "disputed", source, raw_text)

        elif a == E.RETRACT:
            _close(conn, decision.target_id, "retracted", f.valid_from)
            flagged = cascade(conn, decision.target_id,
                              f"was retracted on {f.valid_from}")

        # IGNORED: nothing to persist except the log entry

        if fact_id is not None and a in (E.NEW, E.COEXIST, E.SUPERSEDE, E.REFINE):
            warnings = _resolve_dependencies(conn, fact_id, depends_on, f.context)

        _log(conn, fact_id, decision.target_id, a, decision.reason, source, raw_text)

    return {
        "action": decision.action,
        "fact_id": fact_id,
        "target_fact_id": decision.target_id,
        "reason": decision.reason,
        "cascade": flagged,
        "warnings": warnings,
    }


def review_fact(conn: sqlite3.Connection, fact_id: int, action: str,
                today: str | None = None) -> dict:
    """Human-in-the-loop decision on a DISPUTED or NEEDS_REVIEW fact.

    needs_review + accept -> still valid, back to active
    needs_review + reject -> retracted today (and its dependents are flagged)
    disputed     + accept -> becomes the current fact; the old one becomes history
    disputed     + reject -> rejected (kept for the audit trail, never current)
    """
    if action not in ("accept", "reject"):
        raise IngestError("action must be 'accept' or 'reject'")
    today = today or date.today().isoformat()
    _check_date(today, "today")
    row = conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Fact #{fact_id} not found")
    if row["status"] not in ("disputed", "needs_review"):
        raise IngestError(f"Fact #{fact_id} is '{row['status']}'; only disputed or "
                          f"needs_review facts can be reviewed")

    label = _fact_label(conn, fact_id)
    flagged, replaced = [], None
    with conn:
        if row["status"] == "needs_review":
            if action == "accept":
                conn.execute("UPDATE facts SET status = 'active' WHERE id = ?", (fact_id,))
                reason = f"Reviewer confirmed {label} is still valid."
            else:
                _close(conn, fact_id, "retracted", today)
                flagged = cascade(conn, fact_id, f"was rejected by a reviewer on {today}")
                reason = f"Reviewer rejected {label}; retracted as of {today}."
        else:  # disputed
            if action == "reject":
                conn.execute("UPDATE facts SET status = 'rejected' WHERE id = ?", (fact_id,))
                reason = f"Reviewer rejected disputed claim {label}. Kept for audit only."
            else:
                cur = conn.execute(
                    """SELECT id, valid_from FROM facts
                       WHERE subject = ? AND attribute = ? AND context IS ?
                       AND status IN (?, ?) ORDER BY valid_from DESC LIMIT 1""",
                    (row["subject"], row["attribute"], row["context"], *CURRENT_STATUSES),
                ).fetchone()
                boundary = row["valid_from"]
                if cur is not None:
                    replaced = cur["id"]
                    boundary = max(cur["valid_from"], row["valid_from"])
                    _close(conn, replaced, "historical", boundary, fact_id)
                conn.execute("UPDATE facts SET status = 'active', valid_from = ? WHERE id = ?",
                             (boundary, fact_id))
                if replaced is not None:
                    flagged = cascade(conn, replaced,
                                      f"was overridden by reviewer-accepted #{fact_id}")
                reason = (f"Reviewer accepted disputed claim {label}"
                          + (f"; it replaces #{replaced} from {boundary}." if replaced
                             else "."))
        _log(conn, fact_id, replaced, f"REVIEW_{action.upper()}", reason, method="user")

    return {"action": f"REVIEW_{action.upper()}", "fact_id": fact_id,
            "target_fact_id": replaced, "reason": reason, "cascade": flagged}
