"""Tests for the service layer behind the API (no web server needed)."""
import pytest

from backend import db, service
from backend.memory import IngestError, NotFoundError


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    yield c
    c.close()


def cmdb(conn):
    return db.source_by_name(conn, "CMDB")["id"]


def fact_id_of(conn, value, attribute="python_version"):
    return next(f["id"] for f in service.list_facts(conn)
                if f["attribute"] == attribute and f["value"] == value)


def test_health(conn):
    h = service.health(conn)
    assert h["status"] == "ok" and h["facts"] == 0


def test_sources_sorted_by_trust(conn):
    trusts = [s["trust"] for s in service.list_sources(conn)]
    assert trusts == sorted(trusts, reverse=True) and len(trusts) == 5


def test_ingest_structured_and_default_date(conn):
    out = service.ingest(conn, cmdb(conn), text="web-01 runs 3.8",
                         facts=[{"subject": "web-01", "attribute": "python_version",
                                 "value": "3.8", "context": "prod"}],
                         observed_at="2026-01-10")
    assert out["results"][0]["action"] == "NEW"
    assert service.list_facts(conn)[0]["valid_from"] == "2026-01-10"


def test_ingest_text_only_without_llm(conn):
    from backend.llm import LLMUnavailable
    with pytest.raises(LLMUnavailable):
        service.ingest(conn, cmdb(conn), text="web-01 runs Python 3.8")


def test_ingest_nothing(conn):
    with pytest.raises(IngestError):
        service.ingest(conn, cmdb(conn))


def test_ingest_too_many_facts(conn):
    facts = [{"subject": f"s{i}", "attribute": "a", "value": "v"} for i in range(21)]
    with pytest.raises(IngestError):
        service.ingest(conn, cmdb(conn), facts=facts)


def test_demo_load_is_repeatable(conn):
    first = service.demo_load(conn)
    second = service.demo_load(conn)
    assert [r["action"] for r in first["results"]] == [r["action"] for r in second["results"]]
    assert first["summary"] == second["summary"]
    assert first["summary"]["NEEDS_REVIEW"] == 2


def test_demo_reset_clears_memory(conn):
    service.demo_load(conn)
    service.demo_reset(conn)
    assert service.list_facts(conn) == [] and service.list_decisions(conn) == []
    assert len(service.list_sources(conn)) == 5


def test_subjects_and_attention_counts(conn):
    service.demo_load(conn)
    subj = {s["subject"]: s for s in service.list_subjects(conn)}
    assert subj["web-01"]["needs_attention"] == 1        # disputed 3.9
    assert subj["billing-service"]["needs_attention"] == 1


def test_timeline_unknown_subject(conn):
    with pytest.raises(NotFoundError):
        service.subject_timeline(conn, "nope")


def test_as_of(conn):
    service.demo_load(conn)
    rows = service.facts_as_of(conn, "2026-03-01", subject="web-01",
                               attribute="python_version", context="prod")
    assert [r["value"] for r in rows] == ["3.8"]


def test_review_accept_disputed_replaces_current(conn):
    service.demo_load(conn)
    out = service.review(conn, fact_id_of(conn, "3.9"), "accept", today="2026-09-01")
    assert out["action"] == "REVIEW_ACCEPT"
    current = service.facts_as_of(conn, "2026-09-01", subject="web-01",
                                  attribute="python_version", context="prod")
    assert [r["value"] for r in current] == ["3.9"]


def test_review_reject_disputed(conn):
    service.demo_load(conn)
    fid = fact_id_of(conn, "3.9")
    service.review(conn, fid, "reject")
    assert service.list_facts(conn, status="rejected")[0]["id"] == fid
    assert all(r["id"] != fid for r in service.get_review_queue(conn))


def test_review_accept_needs_review(conn):
    service.demo_load(conn)
    fid = fact_id_of(conn, "1.3", attribute="pandas_version")
    service.review(conn, fid, "accept")
    assert next(f for f in service.list_facts(conn) if f["id"] == fid)["status"] == "active"


def test_review_reject_needs_review_retracts(conn):
    service.demo_load(conn)
    fid = fact_id_of(conn, "1.3", attribute="pandas_version")
    service.review(conn, fid, "reject", today="2026-09-01")
    f = next(f for f in service.list_facts(conn) if f["id"] == fid)
    assert f["status"] == "retracted" and f["valid_to"] == "2026-09-01"


def test_review_rules(conn):
    service.demo_load(conn)
    active_id = fact_id_of(conn, "3.12.4")
    with pytest.raises(IngestError):
        service.review(conn, active_id, "accept")
    with pytest.raises(IngestError):
        service.review(conn, fact_id_of(conn, "3.9"), "maybe")
    with pytest.raises(NotFoundError):
        service.review(conn, 9999, "accept")


def test_review_is_logged(conn):
    service.demo_load(conn)
    service.review(conn, fact_id_of(conn, "3.9"), "reject")
    last = service.list_decisions(conn, limit=1)[0]
    assert last["action"] == "REVIEW_REJECT" and last["method"] == "user"


def test_demo_scenario_lists_steps():
    sc = service.demo_scenario()
    assert len(sc["steps"]) == 15 and sc["steps"][0]["index"] == 1


def test_demo_steps_match_full_load(conn):
    full = service.demo_load(conn)
    stepped = []
    for i in range(1, 16):
        stepped += service.demo_step(conn, i)["results"]
    assert [r["action"] for r in stepped] == [r["action"] for r in full["results"]]
    assert sum(len(r["cascade"]) for r in stepped) == 2


def test_demo_step_one_resets(conn):
    service.demo_load(conn)
    out = service.demo_step(conn, 1)
    assert out["total"] == 15 and len(service.list_facts(conn)) == 1


def test_demo_step_out_of_range(conn):
    with pytest.raises(NotFoundError):
        service.demo_step(conn, 0)
    with pytest.raises(NotFoundError):
        service.demo_step(conn, 16)


def test_memory_graph_after_demo(conn):
    service.demo_load(conn)
    g = service.memory_graph(conn)
    deps = [e for e in g["edges"] if e["type"] == "depends_on"]
    repl = [e for e in g["edges"] if e["type"] == "replaced_by"]
    assert len(deps) == 2 and len(repl) == 3
    order = [s["subject"] for s in g["subjects"]]
    assert order.index("web-01") < order.index("billing-service") < order.index("invoice-job")
    ids = {n["id"] for n in g["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in g["edges"])


def test_memory_graph_provenance_lists_every_source(conn):
    service.demo_load(conn)
    g = service.memory_graph(conn)
    py38 = next(n for n in g["nodes"] if n["attribute"] == "python_version" and n["value"] == "3.8")
    assert [e["source"] for e in py38["evidence"]] == ["CMDB", "Monitoring"]


def test_memory_graph_empty_and_cyclic(conn):
    assert service.memory_graph(conn) == {"nodes": [], "edges": [], "subjects": []}
    from backend.engine import NewFact
    from backend.memory import ingest_fact
    a = ingest_fact(conn, NewFact("a", "v", "1", "2026-01-01"), 1)
    b = ingest_fact(conn, NewFact("b", "v", "1", "2026-01-02"), 1,
                    depends_on=[{"subject": "a", "attribute": "v"}])
    conn.execute("INSERT INTO dependencies VALUES (?, ?)", (a["fact_id"], b["fact_id"]))
    g = service.memory_graph(conn)            # subject cycle must not recurse forever
    assert {s["subject"] for s in g["subjects"]} == {"a", "b"}
