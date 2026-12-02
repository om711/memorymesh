"""The comparison must be computed, repeatable, and must not touch real memory."""
import pytest

from backend import benchmark, db, service
from backend.benchmark import AppendOnlyLog, OverwriteStore


def test_scores_are_computed_from_answers():
    r = benchmark.run()
    for s in r["systems"]:
        assert s["score"] == sum(q["correct"][s["id"]] for q in r["questions"])
        assert s["total"] == len(r["questions"]) == 10


def test_memorymesh_answers_every_scenario_question():
    r = benchmark.run()
    mm = next(s for s in r["systems"] if s["id"] == "memorymesh")
    assert mm["score"] == mm["total"]
    assert r["cascade"]["memorymesh"] == r["cascade"]["expected"] == 2


def test_run_is_repeatable():
    assert benchmark.run() == benchmark.run()


def test_benchmark_does_not_touch_real_memory():
    c = db.connect(":memory:")
    db.init_db(c)
    service.demo_step(c, 1)
    before = service.list_facts(c)
    service.run_benchmark()
    assert service.list_facts(c) == before


def test_append_only_returns_latest_saved():
    b = AppendOnlyLog()
    b.add({"subject": "a", "attribute": "v", "value": "1"}, "x")
    b.add({"subject": "a", "attribute": "v", "value": "2"}, "x")
    assert b.answer({"subject": "a", "attribute": "v", "context": ""}) == "2"


def test_overwrite_store_deletes_on_matching_retraction_only():
    b = OverwriteStore()
    b.add({"subject": "a", "attribute": "lb", "value": "old"}, "x")
    b.add({"subject": "a", "attribute": "lb", "value": "other", "is_retraction": True}, "x")
    assert b.answer({"subject": "a", "attribute": "lb", "context": None}) == "old"
    b.add({"subject": "a", "attribute": "lb", "value": "old", "is_retraction": True}, "x")
    assert b.answer({"subject": "a", "attribute": "lb", "context": None}) is None


@pytest.mark.parametrize("a,b,same", [("3.8", " 3.8", True), (None, None, True),
                                      ("x", None, False), (None, "x", False)])
def test_answer_comparison(a, b, same):
    assert benchmark._same(a, b) is same
