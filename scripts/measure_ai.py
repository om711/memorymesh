"""Token usage and end-to-end latency for three typical AI requests.

Run from the repo root (uses your .env; 9 real API calls, about a minute):

    python -m scripts.measure_ai
"""
from __future__ import annotations

import statistics
import sys
import time

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from backend import ask, db, extractor, service
from backend.llm import LLMClient, from_env

RUNS = 3
GAP = 6.0  # seconds between runs, to stay under free-tier per-minute limits

SCENARIOS = [
    ("Read a statement", "extract", "web-01 prod was bumped to Python 3.13 last night"),
    ("Ask, today", "ask", "What Python is web-01 prod on?"),
    ("Ask, past date", "ask", "What Python did web-01 prod run on 1 March 2026?"),
]

calls: list[dict] = []
_original_post = LLMClient._post


def _recording_post(self, system, user):
    start = time.perf_counter()
    r = _original_post(self, system, user)
    seconds = time.perf_counter() - start
    try:
        usage = r.json().get("usage", {}) or {}
    except Exception:
        usage = {}
    calls.append({"status": r.status_code, "seconds": seconds, "usage": usage})
    return r


LLMClient._post = _recording_post


def _tokens(usage: dict) -> tuple[int, int, int]:
    if "prompt_tokens" in usage:
        details = usage.get("completion_tokens_details") or {}
        return (usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                details.get("reasoning_tokens", 0) or 0)
    return (usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0),
            usage.get("thoughtsTokenCount", 0))


def run_once(conn, client, kind: str, text: str) -> dict:
    extractor.clear_cache()
    ask.clear_cache()
    calls.clear()
    start = time.perf_counter()
    error = None
    try:
        if kind == "extract":
            out = service.extract_preview(conn, text, llm=client)
            ok = bool(out.get("facts"))
        else:
            out = service.ask(conn, question=text, llm=client)
            ok = bool(out.get("answers"))
    except Exception as e:
        ok, error = False, f"{e.__class__.__name__}: {e}"
    total = time.perf_counter() - start
    tin = tout = treason = 0
    for c in calls:
        i, o, r = _tokens(c["usage"])
        tin, tout, treason = tin + i, tout + o, treason + r
    return {"ok": ok, "error": error, "end_to_end": total, "calls": len(calls),
            "llm": sum(c["seconds"] for c in calls),
            "in": tin, "out": tout, "reasoning": treason}


def main() -> int:
    client = from_env()
    if not client.enabled:
        print(f"LLM is {client.describe()}. Set LLM_PROVIDER, LLM_API_KEY, LLM_MODEL in .env")
        return 1
    client.min_interval = 0

    conn = db.connect(":memory:")
    db.init_db(conn)
    service.demo_load(conn)

    print(f"Model: {client.describe()}  (reasoning_effort={client.reasoning_effort or 'default'})")
    print(f"{RUNS} runs per scenario, cache cleared each time; medians shown.\n")

    rows = []
    for name, kind, text in SCENARIOS:
        runs = []
        for i in range(RUNS):
            if runs or rows:
                time.sleep(GAP)
            r = run_once(conn, client, kind, text)
            runs.append(r)
            flag = "ok" if r["ok"] else f"FAILED {r['error'] or ''}"
            print(f"  {name} #{i + 1}: {r['in']} in / {r['out']} out tokens, "
                  f"{r['calls']} call(s), LLM {r['llm']:.2f}s, end to end {r['end_to_end']:.2f}s  {flag}")
        med = {k: statistics.median(r[k] for r in runs)
               for k in ("in", "out", "reasoning", "llm", "end_to_end")}
        rows.append((name, med, sum(r["ok"] for r in runs)))

    t = time.perf_counter()
    for _ in range(100):
        service.ask(conn, subject="web-01", attribute="python_version", context="prod")
    rules_ms = (time.perf_counter() - t) * 10
    t = time.perf_counter()
    service.demo_load(conn)
    replay_ms = (time.perf_counter() - t) * 1000

    print("\nSUMMARY (paste this back)")
    print(f"Model: {client.describe()}")
    print("Scenario | input tokens | output tokens (reasoning) | total | LLM s | end-to-end s | ok")
    for name, m, ok in rows:
        print(f"{name} | {m['in']:.0f} | {m['out']:.0f} ({m['reasoning']:.0f}) | "
              f"{m['in'] + m['out']:.0f} | {m['llm']:.2f} | {m['end_to_end']:.2f} | {ok}/{RUNS}")
    print(f"Rules only, one lookup: {rules_ms:.2f} ms")
    print(f"Rules only, all 15 demo statements: {replay_ms:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())