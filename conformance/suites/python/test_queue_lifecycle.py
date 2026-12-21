import pytest

from ozma_sdk.ozmaqueue import OzmaQueue


def test_queue_lifecycle_fence_and_restart(tmp_path):
    now = [100]
    queue = OzmaQueue(tmp_path / "queue.db", clock=lambda: now[0])
    queue.enqueue("work", b"payload", message_id="stable")
    item = queue.claim("work", seconds=1)
    assert item.message_id == "stable"
    now[0] += 2_000_000_000
    replacement = OzmaQueue(tmp_path / "queue.db", clock=lambda: now[0]).claim("work")
    assert replacement.message_id == "stable"
    with pytest.raises(ValueError):
        queue.settle(item, success=True)


def test_duplicate_identity_is_deduplicated(tmp_path):
    queue = OzmaQueue(tmp_path / "queue.db")
    queue.enqueue("work", b"x", message_id="same")
    queue.enqueue("work", b"x", message_id="same")
    assert queue.counts("work") == {"ready": 1}


def test_forward_audit_timeout_retry_and_expired_quota(tmp_path):
    now = [100]
    queue = OzmaQueue(tmp_path / "forward.db", clock=lambda: now[0])

    class Broker:
        def __init__(self):
            self.calls = 0

        def publish(self, body, message_id):
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("uncertain publication")
            return True

    broker = Broker()
    queue.enqueue("out", b"payload", message_id="forward")
    with pytest.raises(TimeoutError):
        queue.forward("out", broker)
    assert [entry["outcome"] for entry in queue.history("out", "forward")] == [
        "publishing",
        "unknown",
    ]
    now[0] += 3_000_000_000
    assert queue.forward("out", broker) == "forward"
    assert [entry["outcome"] for entry in queue.history("out", "forward")] == [
        "publishing",
        "unknown",
        "publishing",
        "confirmed",
    ]

    queue.configure("quota", max_items=1)
    queue.enqueue("quota", b"old", message_id="old", expires_ns=now[0] + 1)
    now[0] += 1
    assert queue.inspect("quota")["items"][0]["status"] == "expired"
    queue.enqueue("quota", b"new", message_id="new")


def test_policy_retirement_and_cancel(tmp_path):
    queue = OzmaQueue(tmp_path / "policy.db")
    queue.configure("work", max_items=1, max_bytes=10, slots=1)
    queue.enqueue("work", b"x", message_id="one")
    with pytest.raises(ValueError):
        queue.enqueue("work", b"y", message_id="two")
    queue.cancel("work", "one")
    assert queue.counts("work") == {"cancelled": 1}
    assert queue.history("work", "one")[-1]["outcome"] == "cancelled"
    queue.retire("work")
    with pytest.raises(ValueError):
        queue.enqueue("work", b"z")
    with pytest.raises(ValueError):
        queue.configure("work", max_items=2)
