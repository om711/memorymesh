"""Private memory per visitor."""
import pytest

from backend import service
from backend.sessions import SessionStore, new_id, valid_id


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_ids_are_random_and_valid():
    a, b = new_id(), new_id()
    assert a != b and valid_id(a) and len(a) >= 32


@pytest.mark.parametrize("sid", [None, "", "short", "has space in it 1234567890", "x" * 65, "../../etc/passwd-aaaaaaaaaa"])
def test_invalid_ids_rejected(sid):
    assert not valid_id(sid)
    with pytest.raises(ValueError):
        SessionStore().get(sid)


def test_each_visitor_has_separate_memory():
    store = SessionStore()
    a, b = new_id(), new_id()
    conn_a, _ = store.get(a)
    service.demo_load(conn_a)
    conn_b, _ = store.get(b)
    assert service.list_facts(conn_b) == []
    assert len(service.list_facts(store.get(a)[0])) > 0      # same id, same memory


def test_least_recently_used_dropped_when_full():
    store = SessionStore(max_sessions=2)
    a, b, c = new_id(), new_id(), new_id()
    conn_a, _ = store.get(a)
    service.demo_step(conn_a, 1)
    store.get(b)
    store.get(a)              # a used again, so b is now the oldest
    store.get(c)              # over the limit: b dropped
    assert len(store) == 2
    assert service.list_facts(store.get(a)[0])                 # a survived


def test_idle_sessions_expire():
    clock = Clock()
    store = SessionStore(idle_seconds=60, clock=clock)
    a = new_id()
    service.demo_step(store.get(a)[0], 1)
    clock.t = 61
    store.get(new_id())       # any access cleans up idle ones
    assert service.list_facts(store.get(a)[0]) == []           # a came back empty


def test_close_all():
    store = SessionStore()
    store.get(new_id())
    store.close_all()
    assert len(store) == 0
