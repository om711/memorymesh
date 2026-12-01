"""Integration tests: the full demo scenario on an in-memory SQLite database."""
import pytest

from backend import db, retrieval
from backend.engine import NewFact
from backend.memory import IngestError, ingest_fact
from backend.scenario import load_file, run_scenario


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    yield c
    c.close()


@pytest.fixture
def scenario():
    return load_file("infra_demo.json")


@pytest.fixture
def loaded(conn, scenario):
    results = run_scenario(conn, scenario)
    return conn, results


def test_every_step_gets_the_expected_decision(loaded, scenario):
    _, results = loaded
    expected = [a for step in scenario["steps"] for a in step["expect"]]
    actual = [r["action"] for r in results]
    assert actual == expected


@pytest.mark.parametrize("q", load_file("infra_demo.json")["questions"],
                         ids=lambda q: q["question"])
def test_questions_answered_correctly(loaded, q):
    conn, _ = loaded
    got = retrieval.get_value(conn, q["subject"], q["attribute"],
                              context=q["context"], on_date=q["on_date"])
    assert got == q["expected"]


def test_supersede_cascades_transitively(loaded):
    conn, results = loaded
    sup = next(r for r in results if r["action"] == "SUPERSEDE"
               and "'3.8'" in r["reason"])
    flagged = {f["fact_id"] for f in sup["cascade"]}
    rows = {r["subject"]: r for r in retrieval.all_facts(conn)}
    assert rows["billing-service"]["id"] in flagged      # direct dependent
    assert rows["invoice-job"]["id"] in flagged          # dependent of a dependent
    assert rows["billing-service"]["status"] == "needs_review"
    assert rows["invoice-job"]["status"] == "needs_review"


def test_history_is_kept_not_deleted(loaded):
    conn, _ = loaded
    versions = [r["value"] for r in retrieval.timeline(conn, "web-01")
                if r["attribute"] == "python_version" and r["context"] == "prod"]
    assert versions == ["3.6", "3.8", "3.12", "3.9", "3.12.4"]


def test_disputed_fact_is_in_review_queue_and_not_current(loaded):
    conn, _ = loaded
    queue = retrieval.review_queue(conn)
    assert any(r["value"] == "3.9" and r["status"] == "disputed" for r in queue)
    current = retrieval.current_facts(conn, "2026-09-01", subject="web-01",
                                      attribute="python_version", context="prod")
    assert [r["value"] for r in current] == ["3.12.4"]


def test_duplicate_adds_evidence_and_confidence(loaded):
    conn, _ = loaded
    row = next(r for r in retrieval.all_facts(conn)
               if r["attribute"] == "python_version" and r["value"] == "3.8")
    assert row["evidence_count"] == 2
    assert row["confidence"] == pytest.approx(1.0)


def test_expired_fact_shows_expired_status(loaded):
    conn, _ = loaded
    row = next(r for r in retrieval.all_facts(conn, today="2026-09-01")
               if r["attribute"] == "temp_admin_access")
    assert row["status"] == "active" and row["effective_status"] == "expired"


def test_every_decision_is_logged_with_reason(loaded):
    conn, results = loaded
    log = retrieval.decisions(conn)
    cascades = sum(len(r["cascade"]) for r in results)
    assert len(log) == len(results) + cascades
    assert all(d["reason"] for d in log)


def test_refine_moves_dependencies(conn):
    cmdb = db.source_by_name(conn, "CMDB")["id"]
    mon = db.source_by_name(conn, "Monitoring")["id"]
    ingest_fact(conn, NewFact("db-01", "os", "ubuntu", "2026-01-01"), cmdb)
    app = ingest_fact(conn, NewFact("app-x", "installed_on", "db-01", "2026-01-02"), cmdb,
                      depends_on=[{"subject": "db-01", "attribute": "os"}])
    ref = ingest_fact(conn, NewFact("db-01", "os", "ubuntu 22.04", "2026-02-01"), mon)
    assert ref["action"] == "REFINE"
    dep = conn.execute("SELECT depends_on_fact_id FROM dependencies WHERE fact_id = ?",
                       (app["fact_id"],)).fetchone()[0]
    assert dep == ref["fact_id"]


def test_missing_dependency_is_reported_not_crashing(conn):
    cmdb = db.source_by_name(conn, "CMDB")["id"]
    r = ingest_fact(conn, NewFact("app-y", "port", "8080", "2026-01-01"), cmdb,
                    depends_on=[{"subject": "ghost", "attribute": "os"}])
    assert r["action"] == "NEW" and r["warnings"]


def test_cascade_survives_dependency_cycle(conn):
    cmdb = db.source_by_name(conn, "CMDB")["id"]
    a = ingest_fact(conn, NewFact("a", "v", "1", "2026-01-01"), cmdb)
    b = ingest_fact(conn, NewFact("b", "v", "1", "2026-01-02"), cmdb,
                    depends_on=[{"subject": "a", "attribute": "v"}])
    conn.execute("INSERT INTO dependencies VALUES (?, ?)", (a["fact_id"], b["fact_id"]))
    r = ingest_fact(conn, NewFact("a", "v", "2", "2026-02-01"), cmdb)
    assert r["action"] == "SUPERSEDE"
    assert [f["fact_id"] for f in r["cascade"]] == [b["fact_id"]]


@pytest.mark.parametrize("fact,source_id", [
    (NewFact("x", "y", "z", "01-06-2026"), 1),    # bad date format
    (NewFact("x", "y", "  ", "2026-06-01"), 1),   # empty value
    (NewFact("x", "y", "z", "2026-06-01"), 999),  # unknown source
])
def test_bad_input_rejected(conn, fact, source_id):
    with pytest.raises(IngestError):
        ingest_fact(conn, fact, source_id)


def test_sql_injection_text_is_stored_as_data(conn):
    cmdb = db.source_by_name(conn, "CMDB")["id"]
    evil = "x'); DROP TABLE facts; --"
    ingest_fact(conn, NewFact("web-01", "note", evil, "2026-01-01"), cmdb, raw_text=evil)
    assert retrieval.all_facts(conn)[0]["value"] == evil
