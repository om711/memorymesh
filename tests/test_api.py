"""HTTP-level tests. Need FastAPI + httpx installed (pip install -r requirements.txt).

Skipped automatically where FastAPI isn't installed.
"""
import importlib

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_PROVIDER", "none")   # never call a real LLM in tests
    import backend.app as appmod
    importlib.reload(appmod)
    with TestClient(appmod.app) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_frontend_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "MemoryMesh" in r.text


def test_demo_load_and_as_of(client):
    r = client.post("/api/demo/load")
    assert r.status_code == 200
    assert r.json()["summary"]["NEEDS_REVIEW"] == 2
    r = client.get("/api/facts/as-of", params={"date": "2026-03-01", "subject": "web-01",
                                                "attribute": "python_version",
                                                "context": "prod"})
    assert [f["value"] for f in r.json()] == ["3.8"]


def test_ingest_structured(client):
    r = client.post("/api/ingest", json={
        "source_id": 1, "text": "db-01 runs Postgres 16",
        "facts": [{"subject": "db-01", "attribute": "postgres_version", "value": "16",
                   "valid_from": "2026-05-01"}]})
    assert r.status_code == 200
    assert r.json()["results"][0]["action"] == "NEW"


def test_ingest_validation_errors(client):
    bad_date = {"source_id": 1, "facts": [{"subject": "a", "attribute": "b", "value": "c",
                                           "valid_from": "01-05-2026"}]}
    assert client.post("/api/ingest", json=bad_date).status_code == 422
    unknown_source = {"source_id": 99, "facts": [{"subject": "a", "attribute": "b",
                                                  "value": "c"}]}
    assert client.post("/api/ingest", json=unknown_source).status_code == 400
    text_only = {"source_id": 1, "text": "web-01 runs 3.8"}
    r = client.post("/api/ingest", json=text_only)
    assert r.status_code == 503 and "structured" in r.json()["detail"]


def test_extract_endpoint_without_llm(client):
    r = client.post("/api/extract", json={"text": "web-01 prod runs 3.8"})
    assert r.status_code == 503
    assert client.post("/api/extract", json={"text": ""}).status_code == 422
    assert client.get("/api/health").json()["llm_enabled"] is False


def test_review_flow(client):
    client.post("/api/demo/load")
    queue = client.get("/api/review").json()
    disputed = next(f for f in queue if f["value"] == "3.9")
    r = client.post(f"/api/review/{disputed['id']}", json={"action": "reject"})
    assert r.status_code == 200 and r.json()["action"] == "REVIEW_REJECT"
    r = client.post(f"/api/review/{disputed['id']}", json={"action": "reject"})
    assert r.status_code == 400          # already reviewed
    assert client.post("/api/review/9999", json={"action": "accept"}).status_code == 404
    assert client.post(f"/api/review/{disputed['id']}",
                       json={"action": "maybe"}).status_code == 422


def test_timeline_and_subjects(client):
    client.post("/api/demo/load")
    assert client.get("/api/subjects/web-01/timeline").status_code == 200
    assert client.get("/api/subjects/ghost/timeline").status_code == 404
    names = [s["subject"] for s in client.get("/api/subjects").json()]
    assert "web-01" in names


def test_decisions_and_reset(client):
    client.post("/api/demo/load")
    assert len(client.get("/api/decisions", params={"limit": 5}).json()) == 5
    client.post("/api/demo/reset")
    assert client.get("/api/facts").json() == []


def test_demo_step_endpoints(client):
    sc = client.get("/api/demo/scenario").json()
    assert len(sc["steps"]) == 15
    for i in range(1, 9):
        r = client.post(f"/api/demo/step/{i}")
        assert r.status_code == 200
    assert r.json()["results"][0]["action"] == "SUPERSEDE"
    assert len(r.json()["results"][0]["cascade"]) == 2
    assert client.post("/api/demo/step/99").status_code == 404


def test_benchmark_endpoint(client):
    r = client.post("/api/benchmark/run")
    assert r.status_code == 200
    names = [s["name"] for s in r.json()["systems"]]
    assert names == ["Append-only log", "Overwrite store", "MemoryMesh"]


def test_ai_gate_returns_429(monkeypatch, tmp_path):
    import importlib

    from fastapi.testclient import TestClient

    import backend.app as appmod
    from tests.test_extractor import FakeLLM, one_fact
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("AI_LIMIT_PER_VISITOR", "1/60")
    importlib.reload(appmod)
    with TestClient(appmod.app) as c:
        appmod._State.llm = FakeLLM(one_fact(), one_fact())
        assert c.post("/api/extract", json={"text": "web-01 prod is on 3.12"}).status_code == 200
        r = c.post("/api/extract", json={"text": "web-01 prod is on 3.13"})
        assert r.status_code == 429 and "by hand" in r.json()["detail"]
        # structured facts never touch the AI, so they are not limited
        ok = c.post("/api/ingest", json={"source_id": 1, "facts": [
            {"subject": "a", "attribute": "b", "value": "c"}]})
        assert ok.status_code == 200


def test_graph_endpoint(client):
    client.post("/api/demo/load")
    g = client.get("/api/graph").json()
    assert len(g["edges"]) == 5 and g["subjects"][0]["subject"] == "web-01"


def test_ask_endpoints(client):
    client.post("/api/demo/load")
    r = client.post("/api/ask", json={"subject": "web-01", "attribute": "python_version",
                                      "context": "prod", "as_of": "2026-03-01"})
    assert r.status_code == 200 and r.json()["answers"][0]["value"] == "3.8"
    assert client.post("/api/ask", json={"question": "what python is prod on?"}).status_code == 503
    assert client.post("/api/ask", json={"subject": "web-01"}).status_code == 400
    assert client.post("/api/ask", json={"subject": "web-01", "attribute": "x", "as_of": "March"}).status_code == 422
    assert "web-01" in client.get("/api/vocabulary").json()["subjects"]



def test_each_visitor_gets_private_memory(client):
    from backend.sessions import COOKIE
    client.post("/api/demo/load")
    visitor_a = client.cookies.get(COOKIE)
    assert visitor_a and len(client.get("/api/facts").json()) > 0

    client.cookies.clear()                                   # a different browser
    assert client.get("/api/facts").json() == []
    client.post("/api/demo/reset")                           # B clears only B's memory
    visitor_b = client.cookies.get(COOKIE)
    assert visitor_b and visitor_b != visitor_a

    client.cookies.clear()
    client.cookies.set(COOKIE, visitor_a)                    # back to A
    assert len(client.get("/api/facts").json()) > 0


def test_session_cookie_is_httponly_and_forged_ids_replaced(client):
    r = client.get("/api/health")
    cookie = r.headers.get("set-cookie", "").lower()
    assert "mm_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    client.cookies.clear()
    client.cookies.set("mm_session", "not valid!")
    r = client.get("/api/health")
    assert "mm_session=" in r.headers.get("set-cookie", "")     # replaced with a fresh id
