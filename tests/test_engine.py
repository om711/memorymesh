"""Unit tests for the pure decision rules (no database, no LLM)."""
import pytest

from backend import engine as E


def nf(value, valid_from="2026-06-01", context="prod", retraction=False):
    return E.NewFact("web-01", "python_version", value, valid_from,
                     context=context, is_retraction=retraction).normalised()


def ex(id, value, valid_from="2026-01-10", context="prod", trust=0.9, name="CMDB"):
    return E.ExistingFact(id, value, context, valid_from, name, trust)


def test_new_when_nothing_known():
    assert E.decide(nf("3.8"), "CMDB", 0.9, []).action == E.NEW


def test_coexist_when_only_other_context():
    d = E.decide(nf("3.11", context="staging"), "Slack", 0.5, [ex(1, "3.8")])
    assert d.action == E.COEXIST and d.target_id is None


def test_duplicate_same_value_ignores_case_and_spaces():
    d = E.decide(nf(" 3.8 "), "Monitoring", 0.8, [ex(1, "3.8")])
    assert (d.action, d.target_id) == (E.DUPLICATE, 1)


def test_supersede_newer_equal_trust():
    d = E.decide(nf("3.12"), "CMDB", 0.9, [ex(1, "3.8")])
    assert (d.action, d.target_id) == (E.SUPERSEDE, 1)


def test_refine_more_specific_value_even_from_lower_trust():
    d = E.decide(nf("3.12.4"), "Monitoring", 0.8, [ex(2, "3.12")])
    assert (d.action, d.target_id) == (E.REFINE, 2)


def test_less_specific_value_counts_as_duplicate():
    d = E.decide(nf("3.12"), "CMDB", 0.9, [ex(3, "3.12.4")])
    assert d.action == E.DUPLICATE


def test_disputed_when_less_trusted_source_contradicts():
    d = E.decide(nf("3.9"), "Intern note", 0.3, [ex(1, "3.12")])
    assert (d.action, d.target_id) == (E.DISPUTED, 1)


def test_historical_when_observation_is_older():
    d = E.decide(nf("3.6", valid_from="2025-11-01"), "Monitoring", 0.8, [ex(1, "3.12")])
    assert d.action == E.HISTORICAL


def test_uses_latest_fact_when_several_in_same_context():
    d = E.decide(nf("3.13", valid_from="2026-09-01"), "CMDB", 0.9,
                 [ex(1, "3.8", "2026-01-10"), ex(2, "3.12", "2026-06-01")])
    assert d.target_id == 2


def test_retract_by_trusted_source():
    d = E.decide(nf("3.8", retraction=True), "CMDB", 0.9, [ex(1, "3.8")])
    assert (d.action, d.target_id) == (E.RETRACT, 1)


def test_retract_by_less_trusted_source_is_disputed():
    d = E.decide(nf("3.8", retraction=True), "Slack", 0.5, [ex(1, "3.8")])
    assert d.action == E.DISPUTED


def test_retract_nothing_is_ignored():
    d = E.decide(nf("3.7", retraction=True), "CMDB", 0.9, [ex(1, "3.8")])
    assert d.action == E.IGNORED


@pytest.mark.parametrize("old,new,expected", [
    ("3.12", "3.12.4", True),
    ("3.1", "3.12", False),       # not a refinement: different version
    ("3.12", "3.12", False),
    ("ubuntu", "ubuntu 22.04", True),
])
def test_is_refinement(old, new, expected):
    assert E.is_refinement(old, new) is expected


def test_normalisation():
    f = E.NewFact("  Web 01 ", "Python Version", "3.8", "2026-01-01", context=" PROD ").normalised()
    assert (f.subject, f.attribute, f.context) == ("web-01", "python_version", "prod")
    assert E.norm_context("  ") is None


def test_every_decision_has_a_reason():
    d = E.decide(nf("3.12"), "CMDB", 0.9, [ex(1, "3.8")])
    assert "#1" in d.reason and "3.8" in d.reason
