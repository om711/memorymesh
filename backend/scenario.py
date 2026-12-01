"""Loads a scripted scenario of structured facts (works with the LLM switched off)."""
from __future__ import annotations

import json
from pathlib import Path

from .db import source_by_name
from .engine import NewFact
from .memory import IngestError, ingest_fact

SCENARIO_DIR = Path(__file__).parent / "scenarios"


def load_file(name: str = "infra_demo.json") -> dict:
    path = (SCENARIO_DIR / name).resolve()
    if path.parent != SCENARIO_DIR.resolve():
        raise IngestError("Invalid scenario name")
    return json.loads(path.read_text(encoding="utf-8"))


def fact_from_dict(d: dict) -> NewFact:
    return NewFact(
        subject=d["subject"],
        attribute=d["attribute"],
        value=d["value"],
        valid_from=d["valid_from"],
        context=d.get("context"),
        valid_until=d.get("valid_until"),
        is_retraction=bool(d.get("is_retraction", False)),
    )


def run_scenario(conn, scenario: dict) -> list[dict]:
    results = []
    for i, step in enumerate(scenario["steps"], start=1):
        source = source_by_name(conn, step["source"])
        if source is None:
            raise IngestError(f"Step {i}: unknown source {step['source']!r}")
        for fd in step["facts"]:
            r = ingest_fact(conn, fact_from_dict(fd), source["id"],
                            raw_text=step.get("text"), depends_on=fd.get("depends_on"))
            r["step"] = i
            r["text"] = step.get("text")
            r["source"] = source["name"]
            results.append(r)
    return results
