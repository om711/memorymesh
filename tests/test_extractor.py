"""Extraction pipeline tests using a fake LLM (no network, no API key)."""
import json

import pytest

from backend import db, extractor, llm, service
from backend.extractor import ExtractionError
from backend.llm import LLMClient, LLMUnavailable


class FakeLLM(LLMClient):
    """Returns scripted replies; a reply that is an Exception gets raised."""

    def __init__(self, *replies):
        super().__init__("groq", api_key="test", model="fake-model", min_interval=0)
        self.replies = list(replies)
        self.prompts = []

    def complete_json(self, system, user):
        self.prompts.append(user)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture(autouse=True)
def _clear_cache():
    extractor.clear_cache()
    yield
    extractor.clear_cache()


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    yield c
    c.close()


def one_fact(**kw):
    f = {"subject": "web-01", "attribute": "python_version", "value": "3.12",
         "context": "prod", "valid_from": None, "valid_until": None,
         "is_retraction": False, "depends_on": []}
    f.update(kw)
    return {"facts": [f]}


VOCAB = {"web-01": ["python_version", "load_balancer"]}


# ---------- validation ----------

def test_valid_reply_is_normalised_and_dated():
    facts, notes = extractor.validate_facts(
        one_fact(subject="Web 01", context="PROD"), "2026-06-01", VOCAB)
    assert facts[0]["subject"] == "web-01" and facts[0]["context"] == "prod"
    assert facts[0]["valid_from"] == "2026-06-01"      # defaults to observed date
    assert notes == []


def test_attribute_mapped_to_existing_name():
    facts, notes = extractor.validate_facts(
        one_fact(attribute="python_versions"), "2026-06-01", VOCAB)
    assert facts[0]["attribute"] == "python_version"
    assert any("Mapped" in n for n in notes)


def test_attribute_with_different_digits_not_mapped():
    vocab = {"web-01": ["ipv4_address"]}
    assert extractor.canonical_attribute("ipv6_address", "web-01", vocab) == "ipv6_address"


def test_bad_dates_handled_with_notes():
    facts, notes = extractor.validate_facts(
        one_fact(valid_from="1st June", valid_until="soon"), "2026-06-01", VOCAB)
    assert facts[0]["valid_from"] == "2026-06-01" and facts[0]["valid_until"] is None
    assert len(notes) == 2


def test_invalid_fact_skipped_valid_kept():
    data = {"facts": [{"subject": "", "attribute": "x", "value": "y"},
                      one_fact()["facts"][0]]}
    facts, notes = extractor.validate_facts(data, "2026-06-01", VOCAB)
    assert len(facts) == 1 and "skipped" in notes[0]


def test_all_invalid_raises():
    with pytest.raises(ExtractionError):
        extractor.validate_facts({"facts": [{"value": "x"}]}, "2026-06-01", VOCAB)


def test_missing_facts_key_raises():
    with pytest.raises(ExtractionError):
        extractor.validate_facts({"answer": "hi"}, "2026-06-01", VOCAB)


def test_empty_facts_is_allowed_with_note():
    facts, notes = extractor.validate_facts({"facts": []}, "2026-06-01", VOCAB)
    assert facts == [] and notes


def test_retraction_must_be_literal_true():
    facts, _ = extractor.validate_facts(one_fact(is_retraction="yes"), "2026-06-01", VOCAB)
    assert facts[0]["is_retraction"] is False


def test_max_facts_enforced():
    data = {"facts": [one_fact(subject=f"s{i}")["facts"][0] for i in range(8)]}
    facts, notes = extractor.validate_facts(data, "2026-06-01", {})
    assert len(facts) == extractor.MAX_FACTS and any("first" in n for n in notes)


def test_dependencies_validated():
    f = one_fact(subject="billing-service", attribute="pandas_version", value="1.3",
                 depends_on=[{"subject": "web-01", "attribute": "python_versions",
                              "context": "prod"}, "junk"])
    facts, _ = extractor.validate_facts(f, "2026-06-01", VOCAB)
    assert facts[0]["depends_on"] == [{"subject": "web-01", "attribute": "python_version",
                                       "context": "prod"}]


# ---------- extract(): retries, cache, unavailable ----------

def test_extract_retries_once_after_bad_json():
    fake = FakeLLM(ValueError("bad json"), one_fact())
    out = extractor.extract("web-01 prod is on 3.12", "2026-06-01", fake, VOCAB, ["prod"])
    assert out["attempts"] == 2 and len(fake.prompts) == 2
    assert "previous reply was invalid" in fake.prompts[1]


def test_extract_gives_up_after_two_bad_replies():
    fake = FakeLLM({"nope": 1}, {"nope": 2})
    with pytest.raises(ExtractionError):
        extractor.extract("web-01 prod is on 3.12", "2026-06-01", fake, VOCAB, [])


def test_extract_uses_cache_for_identical_prompt():
    fake = FakeLLM(one_fact())
    a = extractor.extract("web-01 prod is on 3.12", "2026-06-01", fake, VOCAB, [])
    b = extractor.extract("web-01 prod is on 3.12", "2026-06-01", fake, VOCAB, [])
    assert len(fake.prompts) == 1 and b["cached"] and not a["cached"]


def test_extract_without_llm():
    with pytest.raises(LLMUnavailable):
        extractor.extract("text", "2026-06-01", LLMClient("none"), {}, [])
    with pytest.raises(LLMUnavailable):
        extractor.extract("text", "2026-06-01", None, {}, [])


def test_rate_limit_error_propagates():
    fake = FakeLLM(LLMUnavailable("429"))
    with pytest.raises(LLMUnavailable):
        extractor.extract("text", "2026-06-01", fake, {}, [])


def test_prompt_contains_vocab_dates_and_statement():
    p = extractor.build_user_prompt("web-01 is fine", "2026-06-01", VOCAB, ["prod"])
    assert "2026-06-01" in p and "python_version" in p and "web-01 is fine" in p


# ---------- service integration ----------

def test_ingest_from_text_runs_through_engine(conn):
    service.demo_load(conn)
    fake = FakeLLM(one_fact(value="3.13", valid_from="2026-10-01"))
    out = service.ingest(conn, 1, text="web-01 prod upgraded to 3.13 on 1 Oct",
                         observed_at="2026-10-02", llm=fake)
    assert out["results"][0]["action"] == "SUPERSEDE"
    assert out["extraction"]["model"] == "groq/fake-model"
    assert "python_version" in fake.prompts[0]          # vocabulary from memory was sent


def test_ingest_text_without_llm_says_use_structured(conn):
    with pytest.raises(LLMUnavailable, match="structured"):
        service.ingest(conn, 1, text="web-01 prod runs 3.8")


def test_ingest_text_with_no_facts(conn):
    from backend.memory import IngestError
    with pytest.raises(IngestError, match="No facts"):
        service.ingest(conn, 1, text="hello there", llm=FakeLLM({"facts": []}))


def test_unknown_source_checked_before_llm_call(conn):
    from backend.memory import IngestError
    fake = FakeLLM(one_fact())
    with pytest.raises(IngestError):
        service.ingest(conn, 999, text="web-01 prod is on 3.12", llm=fake)
    assert fake.prompts == []


def test_extract_preview_saves_nothing(conn):
    service.extract_preview(conn, "web-01 prod is on 3.12", "2026-06-01",
                            FakeLLM(one_fact()))
    assert service.list_facts(conn) == []


def test_health_reports_llm(conn):
    assert service.health(conn, FakeLLM())["llm"] == "groq/fake-model"
    assert service.health(conn, LLMClient("none"))["llm_enabled"] is False


# ---------- provider request/response helpers ----------

def test_groq_body_and_parse():
    body = llm.groq_body("m", "sys", "usr")
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["role"] == "system"
    payload = {"choices": [{"message": {"content": '{"facts": []}'}}]}
    assert llm.parse_json_text(llm.parse_groq(payload)) == {"facts": []}


def test_gemini_body_and_parse():
    body = llm.gemini_body("sys", "usr")
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    payload = {"candidates": [{"content": {"parts": [{"text": '{"facts":'}, {"text": " []}"}]}}]}
    assert llm.parse_json_text(llm.parse_gemini(payload)) == {"facts": []}


def test_parse_json_strips_code_fences_and_rejects_non_objects():
    assert llm.parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        llm.parse_json_text("[1, 2]")
    with pytest.raises(ValueError):
        llm.parse_json_text("not json")


def test_client_config_validation():
    assert not LLMClient("groq", api_key="k").enabled          # no model
    assert "missing" in LLMClient("gemini", model="m").describe()
    with pytest.raises(ValueError):
        LLMClient("openai")
    with pytest.raises(LLMUnavailable):
        LLMClient("none").complete_json("s", "u")


def test_key_never_appears_in_describe():
    c = LLMClient("groq", api_key="secret-key-123", model="m")
    assert "secret" not in c.describe()


def test_scenario_texts_are_json_serialisable_for_prompts():
    # Guard: prompt building must not crash on any scenario statement.
    from backend.scenario import load_file
    for step in load_file()["steps"]:
        json.dumps(extractor.build_user_prompt(step["text"], "2026-01-01", VOCAB, []))


def test_placeholder_config_is_not_enabled():
    c = LLMClient("groq", api_key="paste-your-groq-key-here", model="paste-model-id-here")
    assert not c.enabled and "placeholder" in c.describe()


# ---------- Milestone 3.2: dependency fallback, 429 retry, reasoning effort ----------

def test_dependency_without_context_uses_own_context(conn):
    from backend.engine import NewFact
    from backend.memory import ingest_fact
    ingest_fact(conn, NewFact("web-01", "python_version", "3.8", "2026-01-10", context="prod"), 1)
    ingest_fact(conn, NewFact("web-01", "python_version", "3.11", "2026-01-10", context="staging"), 1)
    r = ingest_fact(conn, NewFact("billing", "pandas_version", "1.3", "2026-01-12", context="prod"), 1,
                    depends_on=[{"subject": "web-01", "attribute": "python_version"}])
    assert r["warnings"] == []
    sup = ingest_fact(conn, NewFact("web-01", "python_version", "3.12", "2026-06-01", context="prod"), 1)
    assert [f["fact_id"] for f in sup["cascade"]] == [r["fact_id"]]


def test_dependency_without_context_uses_only_current_fact(conn):
    from backend.engine import NewFact
    from backend.memory import ingest_fact
    ingest_fact(conn, NewFact("db-03", "postgres_version", "15", "2026-01-01", context="prod"), 1)
    r = ingest_fact(conn, NewFact("report-job", "runs_on", "db-03", "2026-01-02"), 1,
                    depends_on=[{"subject": "db-03", "attribute": "postgres_version"}])
    assert r["warnings"] == []


def test_dependency_ambiguous_is_warned(conn):
    from backend.engine import NewFact
    from backend.memory import ingest_fact
    ingest_fact(conn, NewFact("web-01", "python_version", "3.8", "2026-01-10", context="prod"), 1)
    ingest_fact(conn, NewFact("web-01", "python_version", "3.11", "2026-01-10", context="staging"), 1)
    r = ingest_fact(conn, NewFact("tool", "needs", "py", "2026-01-12"), 1,
                    depends_on=[{"subject": "web-01", "attribute": "python_version"}])
    assert r["warnings"]          # two candidates, no context -> don't guess


def test_groq_body_reasoning_effort():
    assert "reasoning_effort" not in llm.groq_body("m", "s", "u")
    assert llm.groq_body("m", "s", "u", "low")["reasoning_effort"] == "low"


class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}
        self.text = ""

    def json(self):
        return self._payload


def _fake_httpx(monkeypatch, responses, calls):
    import sys
    import types
    mod = types.ModuleType("httpx")

    class HTTPError(Exception):
        pass

    def post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        return responses.pop(0)

    mod.HTTPError, mod.post = HTTPError, post
    monkeypatch.setitem(sys.modules, "httpx", mod)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


OK_PAYLOAD = {"choices": [{"message": {"content": '{"facts": []}'}}]}


def test_429_waits_and_retries_once(monkeypatch):
    calls = []
    _fake_httpx(monkeypatch, [_Resp(429, headers={"retry-after": "3"}), _Resp(200, OK_PAYLOAD)], calls)
    c = LLMClient("groq", api_key="k", model="m", min_interval=0, reasoning_effort="low")
    assert c.complete_json("s", "u") == {"facts": []}
    assert len(calls) == 2 and calls[0]["reasoning_effort"] == "low"


def test_429_twice_raises(monkeypatch):
    calls = []
    _fake_httpx(monkeypatch, [_Resp(429), _Resp(429)], calls)
    c = LLMClient("groq", api_key="k", model="m", min_interval=0)
    with pytest.raises(LLMUnavailable, match="rate limit"):
        c.complete_json("s", "u")


def test_429_with_long_wait_does_not_block(monkeypatch):
    calls = []
    _fake_httpx(monkeypatch, [_Resp(429, headers={"retry-after": "600"})], calls)
    c = LLMClient("groq", api_key="k", model="m", min_interval=0)
    with pytest.raises(LLMUnavailable):
        c.complete_json("s", "u")
    assert len(calls) == 1


@pytest.mark.parametrize("status,needle", [(401, "LLM_API_KEY"), (404, "LLM_MODEL")])
def test_config_errors_are_clear(monkeypatch, status, needle):
    _fake_httpx(monkeypatch, [_Resp(status)], [])
    with pytest.raises(LLMUnavailable, match=needle):
        LLMClient("groq", api_key="k", model="m", min_interval=0).complete_json("s", "u")


def test_gemini_request_shape(monkeypatch):
    calls = []
    payload = {"candidates": [{"content": {"parts": [{"text": '{"facts": []}'}]}}]}
    _fake_httpx(monkeypatch, [_Resp(200, payload)], calls)
    assert LLMClient("gemini", api_key="k", model="m", min_interval=0).complete_json("s", "u") == {"facts": []}
    assert calls[0]["systemInstruction"]["parts"][0]["text"] == "s"


def test_prompt_examples_do_not_reuse_demo_hosts():
    # Guard against tuning the prompt to the test scenario.
    examples = extractor.SYSTEM_PROMPT.split("Examples", 1)[1]
    for host in ("web-01", "billing-service", "invoice-job", "lb-legacy"):
        assert host not in examples
