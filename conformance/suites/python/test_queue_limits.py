from concurrent.futures import ThreadPoolExecutor

import pytest

from ozma_sdk.ozmaqueue import OzmaQueue


def test_configured_slots_and_held_progress(tmp_path):
    q = OzmaQueue(tmp_path / "q")
    q.configure("jobs", slots=2)
    for mid in "abcd":
        q.enqueue("jobs", mid.encode(), message_id=mid)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: q.claim("jobs"), range(8)))
    winners = [item for item in claims if item]
    assert len(winners) == 2
    held, other = winners
    q.pause("jobs", held.message_id)
    assert q.progress(held, 5) is False
    with pytest.raises(ValueError):
        q.progress(held, 6)
    assert q.claim("jobs").message_id in "cd"


def test_due_expiry_and_stale_running_lease(tmp_path):
    now = [100]
    q = OzmaQueue(tmp_path / "q", clock=lambda: now[0])
    q.enqueue("jobs", b"later", message_id="later", due_ns=200)
    q.enqueue("jobs", b"expires", message_id="expires", expires_ns=90)
    assert q.claim("jobs") is None
    now[0] = 200
    item = q.claim("jobs", seconds=1)
    assert item.message_id == "later"
    assert q.progress(item, 1, seconds=1)
    now[0] += 1_000_000_000
    with pytest.raises(ValueError):
        q.progress(item, 2)
    with pytest.raises(ValueError):
        q.settle(item, success=True)


def test_drain_retire_and_duplicate_admission(tmp_path):
    q = OzmaQueue(tmp_path / "q")
    q.enqueue("jobs", b"one", message_id="one")
    active = q.claim("jobs")
    q.drain("jobs")
    assert q.enqueue("jobs", b"one", message_id="one") == "one"
    with pytest.raises(ValueError):
        q.enqueue("jobs", b"two", message_id="two")
    with pytest.raises(ValueError):
        q.retire("jobs")
    q.settle(active, success=True)
    q.retire("jobs")
    assert q.claim("jobs") is None
    assert q.enqueue("jobs", b"one", message_id="one") == "one"


def test_dead_disposal_redrive_audit(tmp_path):
    q = OzmaQueue(tmp_path / "q", max_attempts=1)
    q.enqueue("jobs", b"payload", message_id="job")
    item = q.claim("jobs")
    q.settle(item, success=False)
    assert q.counts("jobs") == {"dead": 1}
    q.redrive("jobs", "job")
    assert q.inspect("jobs")["items"][0]["status"] == "ready"
    replacement = q.claim("jobs")
    q.settle(replacement, success=True)
    assert q.counts("jobs") == {"done": 1}


def test_byte_and_body_quotas_recovered_on_success(tmp_path):
    q = OzmaQueue(tmp_path / "q")
    q.configure("jobs", max_items=1, max_bytes=4)
    q.enqueue("jobs", b"four", message_id="first")
    with pytest.raises(ValueError):
        q.enqueue("jobs", b"x", message_id="second")
    q.settle(q.claim("jobs"), success=True)
    q.enqueue("jobs", b"next", message_id="second")
    assert q.claim("jobs").body == b"next"
