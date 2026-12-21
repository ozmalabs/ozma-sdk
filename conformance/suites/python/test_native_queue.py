"""Cross-language conformance checks for the native queue executable."""

import json
import os
import sqlite3
import subprocess

import pytest

from ozma_sdk.ozmaqueue import OzmaQueue


@pytest.fixture
def native(tmp_path):
    executable = os.environ.get("OZMA_NATIVE_QUEUE")
    if not executable:
        pytest.skip("OZMA_NATIVE_QUEUE is not set")
    path = tmp_path / "queue.sqlite"
    queue = OzmaQueue(path)

    def call(operation, **args):
        result = subprocess.run(
            [executable, str(path)],
            input=json.dumps({"operation": operation, "channel": "jobs", "args": args}),
            text=True,
            capture_output=True,
            timeout=5,
            check=True,
        )
        return json.loads(result.stdout)

    return queue, path, call


def _claim(call):
    result = call("claim")
    assert result["status"] == 200, result
    return result["body"]


def test_native_checkpoint_pause_resume(native):
    q, _, call = native
    q.enqueue("jobs", b"work", message_id="a")
    item = _claim(call)
    assert item["id"] == "a"
    assert call(
        "progress",
        id=item["id"],
        token=item["token"],
        completed=7,
        total=20,
        checkpoint={"page": "雪"},
    )["body"] == {"running": True}
    q.pause("jobs", "a")
    assert call("progress", id="a", token=item["token"], completed=8)["body"] == {
        "running": False
    }
    q.resume("jobs", "a")
    resumed = q.claim("jobs")
    assert resumed.message_id == "a"
    assert resumed.attempts == item["attempts"]
    assert resumed.completed == 8
    assert resumed.checkpoint == {"page": "雪"}
    assert q.progress(resumed, 20)
    q.settle(resumed, success=True)


def test_python_claim_native_reorder_and_cancel(native):
    q, _, call = native
    q.enqueue("jobs", b"a", message_id="a")
    q.enqueue("jobs", b"b", message_id="b")
    a = q.claim("jobs")
    assert call("reorder", order=["b", "a"], expected=["a", "b"], interrupt=True)[
        "body"
    ] == {"requested": ["a"]}
    assert not q.progress(a, 1)
    b = _claim(call)
    assert b["id"] == "b"
    q.cancel("jobs", "b")
    denied = call("settle", id="b", token=b["token"], success=True)
    assert denied["status"] == 409
    assert b["token"] not in json.dumps(denied)


def test_native_pause_and_expired_lease(native):
    q, path, call = native
    q.enqueue("jobs", b"work", message_id="a")
    q.pause("jobs")
    assert _claim(call) is None
    q.resume("jobs")
    python_worker = q.claim("jobs")
    assert python_worker
    with sqlite3.connect(path) as db:
        db.execute("UPDATE ozmaqueue SET ready=0 WHERE id='a'")
    reclaimed = _claim(call)
    assert reclaimed["id"] == "a"
    with pytest.raises(ValueError):
        q.settle(python_worker, success=True)


def test_native_retry_dead_progress_rules(native):
    q, _, call = native
    q.enqueue("jobs", b"work", message_id="a")
    item = _claim(call)
    for _ in range(5):
        assert (
            call("settle", id="a", token=item["token"], success=False)["status"] == 200
        )
        if _ < 4:
            item = _claim(call)
    assert _claim(call) is None
    assert q.counts("jobs") == {"dead": 1}
    assert call("redrive", id="a")["status"] == 200
    redriven = _claim(call)
    assert redriven["id"] == "a" and redriven["attempts"] == 1


def test_native_progress_requires_complete_and_monotonic(native):
    q, _, call = native
    q.enqueue("jobs", b"work", message_id="a")
    item = _claim(call)
    token_args = {"id": "a", "token": item["token"]}
    assert call("progress", **token_args, completed=4, total=10)["body"] == {
        "running": True
    }
    incomplete = call("settle", **token_args, success=True)
    assert incomplete["status"] == 409
    bad = call("progress", **token_args, completed=3)
    assert bad["status"] == 400
    assert item["token"] not in json.dumps(bad)


def test_native_reorder_interrupt_preserves_progress(native):
    q, _, call = native
    q.configure("jobs", slots=1)
    q.enqueue("jobs", b"a", message_id="a")
    q.enqueue("jobs", b"b", message_id="b")

    a = _claim(call)
    assert a["id"] == "a"
    assert call(
        "progress",
        id="a",
        token=a["token"],
        completed=1,
        total=3,
        checkpoint={"stage": "A"},
    )["body"] == {"running": True}
    assert _claim(call) is None

    reordered = call("reorder", order=["b", "a"], expected=["a", "b"], interrupt=True)
    assert reordered["body"] == {"requested": ["a"]}
    assert call("progress", id="a", token=a["token"], completed=2)["body"] == {
        "running": False
    }

    b = _claim(call)
    assert b["id"] == "b"
    assert call("settle", id="b", token=b["token"], success=True)["status"] == 200

    resumed_a = _claim(call)
    assert resumed_a["id"] == "a"
    assert resumed_a["attempts"] == 1
    assert resumed_a["completed"] == 2
    assert resumed_a["checkpoint"] == {"stage": "A"}
    assert call("settle", id="a", token=a["token"], success=True)["status"] == 409
    assert call("progress", id="a", token=resumed_a["token"], completed=3)["body"] == {
        "running": True
    }
    assert (
        call("settle", id="a", token=resumed_a["token"], success=True)["status"] == 200
    )
    assert q.counts("jobs") == {"done": 2}
