import pytest

from backend.ratelimit import AIGate, RateLimited, SlidingWindow, parse_rule


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_window_allows_then_blocks_then_recovers():
    c = Clock()
    w = SlidingWindow(2, 60, clock=c)
    assert w.allow("a") and w.allow("a") and not w.allow("a")
    assert w.allow("b")                      # other visitors unaffected
    c.t = 60
    assert w.allow("a")


def test_gate_per_visitor_and_overall():
    c = Clock()
    g = AIGate("2/60", "3/60", clock=c)
    g.check("a"); g.check("a")
    with pytest.raises(RateLimited, match="by hand"):
        g.check("a")
    g.check("b")
    with pytest.raises(RateLimited, match="busy"):
        g.check("c")                          # overall limit of 3 reached


@pytest.mark.parametrize("rule,expected", [("8/60", (8, 60.0)), ("bad", (1, 1.0)),
                                           ("0/60", (1, 1.0)), (None, (1, 1.0))])
def test_parse_rule(rule, expected):
    assert parse_rule(rule, (1, 1.0)) == expected
