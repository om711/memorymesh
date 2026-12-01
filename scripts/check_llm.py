"""Measure real LLM extraction on the demo scenario, end to end.

Run from the repo root (uses your .env, calls the real API ~15 times, ~2 min):

    python -m scripts.check_llm

Two scores, both measured in this run:
1. Exact facts: subject/attribute/value/context/retraction equal to the
   hand-written expected facts. Strict: a different but sensible attribute
   name on first mention counts as a miss.
2. Memory decisions: the LLM's facts are fed into a fresh in-memory
   MemoryMesh, step by step, using the LLM's OWN earlier names as vocabulary
   (like real use). Checks whether each step gets the expected decision
   (NEW / SUPERSEDE / DISPUTED ...) and whether the cascade fires.

Caveats: 15 hand-written statements; each OBSERVED DATE is set to the
expected valid_from, so date handling is easier than in real use. Report the
printed numbers as they are.
"""
from __future__ import annotations

import sys

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from backend import db, extractor, service
from backend.engine import norm_attribute, norm_context, norm_subject, norm_value
from backend.llm import LLMError, LLMUnavailable, from_env
from backend.memory import IngestError
from backend.scenario import load_file

KEYS = ("subject", "attribute", "value", "context", "is_retraction")
CHECK_INTERVAL = 6.0   # seconds between calls; free tiers limit tokens per minute


def key(f: dict) -> tuple:
    return (norm_subject(f["subject"]), norm_attribute(f["attribute"]),
            norm_value(f["value"]), norm_context(f.get("context")),
            bool(f.get("is_retraction", False)))


def main() -> int:
    client = from_env()
    if not client.enabled:
        print(f"LLM is {client.describe()}. Set LLM_PROVIDER, LLM_API_KEY, LLM_MODEL in .env")
        return 1
    client.min_interval = max(client.min_interval, CHECK_INTERVAL)
    extractor.clear_cache()
    print(f"Model: {client.describe()}  (reasoning_effort={client.reasoning_effort or 'default'})")
    print(f"Pacing: one call every {client.min_interval:.0f}s\n")

    conn = db.connect(":memory:")
    db.init_db(conn)
    scenario = load_file()
    n = len(scenario["steps"])
    exact = extra = decisions_ok = flagged = 0

    for i, step in enumerate(scenario["steps"], start=1):
        expected = step["facts"]
        observed = expected[0]["valid_from"]
        vocab, contexts = service.vocabulary(conn)          # LLM's own names so far
        try:
            got = extractor.extract(step["text"], observed, client, vocab, contexts)["facts"]
        except LLMUnavailable as e:
            print(f"\nStopped at statement {i}: {e}")
            print("Fix .env (or wait a minute for the rate limit) and run again.")
            return 1
        except (LLMError, ValueError) as e:
            print(f"{i:>2} ERROR {step['text']}\n     {e}")
            got = []

        got_keys = {key(g) for g in got}
        hits = sum(key(e) in got_keys for e in expected)
        exact += hits
        extra += max(len(got) - hits, 0)

        actions, step_flags = [], 0
        if got:
            src = db.source_by_name(conn, step["source"])["id"]
            try:
                res = service.ingest(conn, src, text=step["text"], facts=got,
                                     observed_at=observed)
                actions = [r["action"] for r in res["results"]]
                step_flags = sum(len(r["cascade"]) for r in res["results"])
            except IngestError as e:
                actions = [f"error: {e}"]
        flagged += step_flags
        want = step["expect"][0]
        ok = want in actions
        decisions_ok += ok

        print(f"{i:>2} fact {'OK ' if hits == len(expected) else 'MISS'} | "
              f"decision {'OK ' if ok else 'MISS'} want {want:<10} got {', '.join(actions) or '-'}"
              + (f"  (+{step_flags} flagged for review)" if step_flags else ""))
        print(f"     \"{step['text']}\"")
        for e in expected:
            if key(e) not in got_keys:
                print(f"     expected: {dict(zip(KEYS, key(e)))}")
        for g in got:
            if key(g) not in {key(e) for e in expected}:
                print(f"     got:      {dict(zip(KEYS, key(g)))}")

    print("\n--- Result (measured, this run) ---")
    print(f"Exact facts matched     : {exact}/{sum(len(s['facts']) for s in scenario['steps'])}")
    print(f"Extra facts extracted   : {extra}")
    print(f"Memory decisions correct: {decisions_ok}/{n}")
    print(f"Cascade flags raised    : {flagged} (expected 2: billing-service, invoice-job)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
