"""Read side: what is true now, what was true on a date, per-subject history."""
from __future__ import annotations

import sqlite3
from datetime import date

from . import engine as E

_SELECT = """
SELECT f.*, s.name AS source_name, s.trust AS source_trust,
       (SELECT COUNT(*) FROM evidence ev WHERE ev.fact_id = f.id) AS evidence_count
FROM facts f JOIN sources s ON s.id = f.source_id
"""


def effective_status(row, on_date: str) -> str:
    """'expired' is computed at query time, never stored."""
    if row["status"] in ("active", "needs_review") and row["valid_until"] \
            and row["valid_until"] < on_date:
        return "expired"
    return row["status"]


def _to_dict(row, on_date: str) -> dict:
    d = dict(row)
    d["effective_status"] = effective_status(row, on_date)
    return d


def _filters(subject, attribute, context):
    sql, params = "", []
    if subject:
        sql += " AND f.subject = ?"
        params.append(E.norm_subject(subject))
    if attribute:
        sql += " AND f.attribute = ?"
        params.append(E.norm_attribute(attribute))
    if context is not None:
        sql += " AND f.context IS ?"
        params.append(E.norm_context(context))
    return sql, params


def facts_as_of(conn: sqlite3.Connection, on_date: str, subject=None,
                attribute=None, context=None) -> list[dict]:
    """Facts that were true in the real world on `on_date`.

    Disputed facts are excluded: they were never accepted as true.
    Passing context=None means 'any context'; pass '' for 'general only'.
    """
    date.fromisoformat(on_date)  # raises ValueError on bad input
    where, params = _filters(subject, attribute, context)
    rows = conn.execute(
        _SELECT + """
        WHERE f.status IN ('active', 'needs_review', 'historical', 'retracted')
          AND f.valid_from <= ?
          AND (f.valid_to IS NULL OR f.valid_to > ?)
          AND (f.valid_until IS NULL OR f.valid_until >= ?)""" + where +
        " ORDER BY f.subject, f.attribute, f.context",
        (on_date, on_date, on_date, *params),
    ).fetchall()
    return [_to_dict(r, on_date) for r in rows]


def current_facts(conn, today: str | None = None, **filters) -> list[dict]:
    return facts_as_of(conn, today or date.today().isoformat(), **filters)


def get_value(conn, subject, attribute, context=None, on_date=None) -> str | None:
    """Single answer helper (used by tests and the benchmark)."""
    rows = current_facts(conn, on_date, subject=subject, attribute=attribute,
                         context=context if context is not None else "")
    return rows[0]["value"] if rows else None


def all_facts(conn, today: str | None = None, status: str | None = None,
              subject: str | None = None) -> list[dict]:
    today = today or date.today().isoformat()
    sql, params = _SELECT + " WHERE 1=1", []
    if status:
        sql += " AND f.status = ?"
        params.append(status)
    if subject:
        sql += " AND f.subject = ?"
        params.append(E.norm_subject(subject))
    rows = conn.execute(sql + " ORDER BY f.id", params).fetchall()
    return [_to_dict(r, today) for r in rows]


def timeline(conn, subject: str, today: str | None = None) -> list[dict]:
    today = today or date.today().isoformat()
    rows = conn.execute(
        _SELECT + " WHERE f.subject = ? ORDER BY f.attribute, f.context, f.valid_from, f.id",
        (E.norm_subject(subject),),
    ).fetchall()
    return [_to_dict(r, today) for r in rows]


def review_queue(conn, today: str | None = None) -> list[dict]:
    today = today or date.today().isoformat()
    rows = conn.execute(
        _SELECT + " WHERE f.status IN ('disputed', 'needs_review') ORDER BY f.id"
    ).fetchall()
    return [_to_dict(r, today) for r in rows]


def decisions(conn, limit: int = 200) -> list[dict]:
    rows = conn.execute(
        """SELECT d.*, s.name AS source_name FROM decisions d
           LEFT JOIN sources s ON s.id = d.source_id
           ORDER BY d.id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]
