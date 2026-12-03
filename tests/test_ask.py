"""Ask MemoryMesh: rule-based answers with context, and question parsing via a fake LLM."""
import pytest

from backend import ask, db, service
from backend.ask import AskError
from backend.llm import LLMClient, LLMUnavailable
from backend.memory import IngestError

TODAY = "2026-12-03"


class FakeLLM(LLMClient):
    def __init__(self, *replies):
        super().__init__("groq", api_key="k", model="fake", min_interval=0)
        self.replies, self.prompts = list(replies), []

    def complete_json(self, system, user):
        self.prompts.append(user)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture(autouse=True)
def _clear():
    ask.clear_cache()
    yield
    ask.clear_cache()


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    service.demo_load(c)
    yield c
    c.close()


def kinds(r):
    return [w["kind"] for w in r["warnings"]]


def values(r):
    return [(a["value"], a["context"]) for a in r["answers"]]


# ---------- answers ----------

def test_current_prod_with_disputed_claim_and_flagged_dependents(conn):
    r = ask.answer(conn, "web-01", "python_version", "prod", today=TODAY)
    assert values(r) == [("3.12.4", "prod")]
    assert r["answers"][0]["source"] == "Monitoring"
    assert "disputed" in kinds(r) and "review" in kinds(r)
    assert any("billing-service" in w["text"] and "invoice-job" in w["text"] for w in r["warnings"])


def test_past_date_says_what_changed(conn):
    r = ask.answer(conn, "web-01", "python_version", "prod", "2026-03-01", today=TODAY)
    assert values(r) == [("3.8", "prod")]
    assert any(w["kind"] == "changed" and "3.12.4" in w["text"] for w in r["warnings"])
    assert "disputed" not in kinds(r)        # the 3.9 claim came later


def test_no_environment_answers_each_environment(conn):
    r = ask.answer(conn, "web-01", "python_version", today=TODAY)
    assert sorted(values(r)) == [("3.11", "staging"), ("3.12.4", "prod")]


def test_expired_access_explained(conn):
    r = ask.answer(conn, "web-01", "temp_admin_access", None, "2026-06-20", today=TODAY)
    assert r["answers"] == [] and kinds(r) == ["expired"]


def test_retracted_fact_explained(conn):
    r = ask.answer(conn, "web-01", "load_balancer", today=TODAY)
    assert r["answers"] == [] and kinds(r) == ["retracted"]


def test_before_first_record(conn):
    r = ask.answer(conn, "web-01", "python_version", "prod", "2025-01-01", today=TODAY)
    assert r["answers"] == [] and any("first record" in w["text"] for w in r["warnings"])


def test_unknown_property(conn):
    r = ask.answer(conn, "web-01", "colour", today=TODAY)
    assert r["answers"] == [] and "nothing" in r["warnings"][0]["text"]


def test_answers_match_the_scenario_questions(conn):
    from backend.scenario import load_file
    for q in load_file()["questions"]:
        r = ask.answer(conn, q["subject"], q["attribute"], q["context"] or None, q["on_date"], today=TODAY)
        got = [a["value"] for a in r["answers"] if a["context"] == (q["context"] or None)]
        assert (got[0] if got else None) == q["expected"], q["question"]


# ---------- parsing ----------

VOCAB = {"web-01": ["python_version", "load_balancer"], "billing-service": ["pandas_version"]}


def test_parse_valid_lookup():
    fake = FakeLLM({"subject": "web-01", "attribute": "python_version", "context": "prod", "date": "2026-03-01"})
    out = ask.parse_question("python on prod in March?", TODAY, fake, VOCAB, ["prod", "staging"])
    assert out["lookup"] == {"subject": "web-01", "attribute": "python_version", "context": "prod", "date": "2026-03-01"}
    assert "TODAY: 2026-12-03" in fake.prompts[0] and "python_version" in fake.prompts[0]


def test_parse_maps_near_names_but_not_other_hosts():
    fake = FakeLLM({"subject": "Web 01", "attribute": "python_versions", "context": None, "date": None})
    out = ask.parse_question("q", TODAY, fake, VOCAB, [])
    assert out["lookup"]["subject"] == "web-01" and out["lookup"]["attribute"] == "python_version"
    with pytest.raises(AskError, match="web-02"):
        ask.parse_question("q2", TODAY, FakeLLM({"subject": "web-02", "attribute": "python_version"}), VOCAB, [])


def test_parse_unknown_property_lists_what_is_known():
    with pytest.raises(AskError, match="python_version"):
        ask.parse_question("q", TODAY, FakeLLM({"subject": "web-01", "attribute": "colour"}), VOCAB, [])


def test_parse_not_about_memory():
    with pytest.raises(AskError, match="couldn't match"):
        ask.parse_question("q", TODAY, FakeLLM({"subject": None, "attribute": None}), VOCAB, [])


def test_parse_retries_once_on_bad_reply_then_gives_up():
    good = {"subject": "web-01", "attribute": "python_version", "context": None, "date": None}
    assert ask.parse_question("q", TODAY, FakeLLM(ValueError("bad"), good), VOCAB, [])["attempts"] == 2
    with pytest.raises(AskError, match="rephrasing"):
        ask.parse_question("q3", TODAY, FakeLLM({"x": 1}, {"y": 2}), VOCAB, [])


def test_parse_unknown_environment_and_bad_date_become_notes():
    fake = FakeLLM({"subject": "web-01", "attribute": "python_version", "context": "qa", "date": "March"})
    out = ask.parse_question("q", TODAY, fake, VOCAB, ["prod"])
    assert out["lookup"]["context"] is None and out["lookup"]["date"] is None and len(out["notes"]) == 2


def test_parse_without_llm():
    with pytest.raises(LLMUnavailable, match="lookup form"):
        ask.parse_question("q", TODAY, LLMClient("none"), VOCAB, [])


# ---------- service ----------

def test_service_question_uses_ai_and_date_field_wins(conn):
    fake = FakeLLM({"subject": "web-01", "attribute": "python_version", "context": "prod", "date": None})
    r = service.ask(conn, question="what python is prod on?", on_date="2026-03-01", llm=fake, today=TODAY)
    assert r["method"] == "ai" and values(r) == [("3.8", "prod")] and r["model"] == "groq/fake"


def test_service_form_skips_ai(conn):
    r = service.ask(conn, subject="web-01", attribute="on_call_owner", today=TODAY)
    assert r["method"] == "form" and values(r) == [("team-beta", None)]


def test_service_needs_question_or_lookup(conn):
    with pytest.raises(IngestError):
        service.ask(conn, subject="web-01")


def test_service_empty_memory():
    c = db.connect(":memory:")
    db.init_db(c)
    with pytest.raises(IngestError, match="empty"):
        service.ask(c, question="anything?", llm=FakeLLM())


def test_vocabulary_info(conn):
    v = service.vocabulary_info(conn)
    assert "python_version" in v["subjects"]["web-01"] and v["contexts"] == ["prod", "staging"]
