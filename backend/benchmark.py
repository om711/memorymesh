"""Same statements, three memory designs, same questions.

Every design receives the SAME structured facts (so extraction quality is
not part of this comparison). Only the memory logic differs.

The two baselines are deliberately simple designs written for this
comparison. They are NOT Mem0, Zep or any other product.
"""
from __future__ import annotations

from . import db, retrieval
from .engine import norm_attribute, norm_context, norm_subject, norm_value
from .scenario import load_file, run_scenario

CAVEAT = ("Small hand-written scenario: 15 statements, 10 questions we wrote to cover each "
          "situation in the problem statement, so this shows which situations each design "
          "handles, not general accuracy. The baselines are simplified designs written for "
          "this comparison, not real products. All three get identical structured facts, so "
          "only the memory logic is compared. Some baseline answers are right by coincidence.")


def _key(f: dict) -> tuple:
    return (norm_subject(f["subject"]), norm_attribute(f["attribute"]),
            norm_context(f.get("context")))


class AppendOnlyLog:
    id = "append_only"
    name = "Append-only log"
    description = ("Saves every statement as it arrives and answers with the most recently "
                   "saved matching fact. No dates, trust, expiry or retractions.")

    def __init__(self):
        self.rows: list[dict] = []

    def add(self, fact: dict, source: str) -> None:
        self.rows.append(fact)            # a "no longer" statement is stored like any other

    def answer(self, q: dict) -> str | None:
        matches = [r for r in self.rows if _key(r) == _key(q)]
        return matches[-1]["value"] if matches else None


class OverwriteStore:
    id = "overwrite"
    name = "Overwrite store"
    description = ("Keeps one value per subject, property and environment. A new statement "
                   "overwrites it; 'no longer' deletes it. No history, dates, trust or expiry.")

    def __init__(self):
        self.kv: dict[tuple, str] = {}

    def add(self, fact: dict, source: str) -> None:
        k = _key(fact)
        if fact.get("is_retraction"):
            if k in self.kv and norm_value(self.kv[k]) == norm_value(fact["value"]):
                del self.kv[k]
        else:
            self.kv[k] = fact["value"]

    def answer(self, q: dict) -> str | None:
        return self.kv.get(_key(q))


def _same(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return norm_value(a) == norm_value(b)


def run(name: str = "infra_demo.json") -> dict:
    """Run the comparison in a fresh in-memory database (never touches real memory)."""
    scenario = load_file(name)

    baselines = [AppendOnlyLog(), OverwriteStore()]
    for step in scenario["steps"]:
        for fact in step["facts"]:
            for b in baselines:
                b.add(fact, step["source"])

    conn = db.connect(":memory:")
    db.init_db(conn)
    results = run_scenario(conn, scenario)
    flagged = sum(len(r["cascade"]) for r in results)

    systems = [{"id": b.id, "name": b.name, "description": b.description} for b in baselines]
    systems.append({"id": "memorymesh", "name": "MemoryMesh",
                    "description": "Decision rules, validity dates, source trust, "
                                   "expiry, retractions and dependency cascade."})

    rows = []
    for q in scenario["questions"]:
        answers = {b.id: b.answer(q) for b in baselines}
        answers["memorymesh"] = retrieval.get_value(
            conn, q["subject"], q["attribute"], context=q["context"], on_date=q["on_date"])
        rows.append({
            "question": q["question"],
            "expected": q["expected"],
            "answers": answers,
            "correct": {k: _same(v, q["expected"]) for k, v in answers.items()},
        })
    conn.close()

    for s in systems:
        s["score"] = sum(r["correct"][s["id"]] for r in rows)
        s["total"] = len(rows)

    return {
        "systems": systems,
        "questions": rows,
        "cascade": {"expected": 2, "append_only": 0, "overwrite": 0, "memorymesh": flagged,
                    "label": "Dependent facts flagged for re-checking after the Python upgrade"},
        "caveat": CAVEAT,
    }
