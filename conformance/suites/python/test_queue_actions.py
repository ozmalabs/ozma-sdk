import threading
import pytest
from ozma_sdk.ozmaqueue import OzmaQueue
from ozma_sdk.ozmaqueue_actions import OzmaQueueActions, ActionLease


def setup(tmp_path, handler=lambda p: p):
    q = OzmaQueue(tmp_path / "q.db")
    a = OzmaQueueActions(q)
    g = a.bind(
        "r",
        tenant="t",
        principal="p",
        operation="o",
        version="1",
        package="pkg",
        capability="c",
        resource="x",
        validator=lambda p: None,
        handler=handler,
    )
    return q, a, g


def test_generation_restart_and_forged_lease(tmp_path):
    q, a, g = setup(tmp_path)
    assert (
        a.bind(
            "r",
            tenant="t",
            principal="p",
            operation="o",
            version="1",
            package="pkg",
            capability="c",
            resource="x",
            validator=lambda p: None,
            handler=lambda p: p,
        )
        == g
    )
    q.enqueue("c", a.envelope("id", "r", {"x": 1}, generation=g))
    assert a.admit("c", route="r", generation=g) == "id"
    lease = a.start("id")
    forged = ActionLease(lease.action_id, lease.token, lease.expires, "evil")
    with pytest.raises(ValueError):
        a.execute(forged)
    assert a.execute(lease) == {"x": 1}


def test_same_lease_only_once_and_exception_uncertain(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def handler(p):
        calls.append(p)
        entered.set()
        release.wait(2)
        return "ok"

    q, a, g = setup(tmp_path, handler)
    q.enqueue("c", a.envelope("id", "r", 1, generation=g))
    a.admit("c", route="r", generation=g)
    lease = a.start("id")
    results = []
    t = threading.Thread(target=lambda: results.append(a.execute(lease)))
    t.start()
    assert entered.wait(2)
    with pytest.raises(ValueError):
        a.execute(lease)
    release.set()
    t.join()
    assert calls == [1] and results == ["ok"]
    q.enqueue("c", a.envelope("bad", "r", 2, generation=g))
    a.admit("c", route="r", generation=g)
    a._handlers[("r", g)] = (
        lambda _: None,
        lambda _: (_ for _ in ()).throw(RuntimeError()),
    )
    assert a.execute(a.start("bad"))["classification"] == "uncertain"
    assert a.state("bad") == ("uncertain",)


def test_revoke_fences_old_work_and_cancel(tmp_path):
    q, a, g = setup(tmp_path)
    q.enqueue("c", a.envelope("old", "r", 1, generation=g))
    a.admit("c", route="r", generation=g)
    a.revoke("r")
    g2 = a.bind(
        "r",
        tenant="t",
        principal="p",
        operation="o",
        version="1",
        package="pkg",
        capability="c",
        resource="x",
        validator=lambda p: None,
        handler=lambda p: p,
    )
    assert g2 > g and a.start("old") is None
    q.enqueue("c", a.envelope("new", "r", 1, generation=g2))
    a.admit("c", route="r", generation=g2)
    a.cancel("new", actor="tester")
    assert a.state("new") == ("cancelled",)
    assert a.receipts("new")
