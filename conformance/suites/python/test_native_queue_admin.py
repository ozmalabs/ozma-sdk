import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozma_sdk.ozmaqueue import OzmaQueue


@pytest.fixture
def native_queue():
    binary = os.environ.get("OZMA_NATIVE_QUEUE")
    if not binary or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        pytest.skip("OZMA_NATIVE_QUEUE must name an executable")
    return binary


def invoke(binary, database, operation=None, args=None):
    command = [binary, str(database)]
    payload = None
    if operation is not None:
        payload = json.dumps(
            {"channel": "jobs", "operation": operation, "args": args or {}}
        ).encode()
    result = subprocess.run(
        command,
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def test_native_queue_admin_lifecycle(native_queue, tmp_path):
    database = tmp_path / "queue.db"
    init = subprocess.run(
        [native_queue, str(database), "--init"],
        input=None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert json.loads(init.stdout)["status"] == 200
    invoke(native_queue, database, "configure", {"max_items": 1, "slots": 1})
    assert (
        invoke(native_queue, database, "enqueue", {"id": "a", "body": [0, 255]})[
            "status"
        ]
        == 200
    )
    assert (
        invoke(native_queue, database, "enqueue", {"id": "a", "body": [0, 255]})[
            "status"
        ]
        == 200
    )
    assert (
        invoke(native_queue, database, "enqueue", {"id": "a", "body": [1]})["status"]
        == 409
    )
    assert (
        invoke(native_queue, database, "enqueue", {"id": "b", "body": [2]})["status"]
        == 503
    )
    assert invoke(native_queue, database, "drain", {})["status"] == 200
    assert invoke(native_queue, database, "retire", {})["status"] == 409
    claimed = invoke(native_queue, database, "claim", {})
    assert claimed["status"] == 200
    item = claimed["body"]
    assert (
        invoke(
            native_queue,
            database,
            "settle",
            {"id": "a", "token": item["token"], "success": True},
        )["status"]
        == 200
    )
    assert invoke(native_queue, database, "retire", {})["status"] == 200
    assert (
        invoke(native_queue, database, "enqueue", {"id": "c", "body": []})["status"]
        == 503
    )
    assert (
        json.loads(subprocess.check_output([native_queue, str(database), "--init"]))[
            "status"
        ]
        == 200
    )
    assert OzmaQueue(database).counts("jobs") == {"done": 1}


def test_native_queue_claim_concurrency_and_cancel(native_queue, tmp_path):
    database = tmp_path / "race.db"
    subprocess.run(
        [native_queue, str(database), "--init"],
        input=None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    assert (
        invoke(native_queue, database, "enqueue", {"id": "race", "body": [7]})["status"]
        == 200
    )
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: invoke(native_queue, database, "claim", {}), range(6))
        )
    assert all(result["status"] == 200 for result in results)
    winners = [result["body"] for result in results if result.get("body")]
    assert len(winners) == 1
    token = winners[0]["token"]
    assert invoke(native_queue, database, "cancel", {"id": "race"})["status"] == 200
    assert (
        invoke(
            native_queue,
            database,
            "settle",
            {"id": "race", "token": token, "success": True},
        )["status"]
        == 409
    )
    assert invoke(native_queue, database, "cancel", {"id": "race"})["status"] == 409
    history = OzmaQueue(database).history("jobs", "race")
    assert sum(entry["outcome"] == "cancelled" for entry in history) == 1
