import sqlite3
from copy import deepcopy

import pytest
from ozma_sdk.widget_intent import PROFILE, compile_tree, validate_records
from test_program_transfer import records, owner, request


def revision(data, **changes):
    app = data["application"]
    return compile_tree(
        "stock",
        data["intent"]["extensions"][PROFILE]["nodes"],
        {k[7:]: v for k, v in app["tasks"].items() if k.startswith("invoke.")},
        transitions=app["transitions"] | changes,
    )


def test_migration_admission(tmp_path):
    db = sqlite3.connect(tmp_path / "db")
    data = records()
    source = owner(db, data, "a")
    prior = data["application"]["revision"]
    assert source.execute("u", request(data, "check"), expected_version=0)

    def destination(field):
        return revision(
            data,
            domains={"status": ["open"], "phase": ["ready"]},
            initial={"status": "open", "phase": "ready"},
            migrations={
                prior: {
                    "status": {"from": field, "values": {"open": "open"}},
                    "phase": {"constant": "ready"},
                }
            },
        )

    bad = owner(db, destination("unknown"), "a")
    with pytest.raises(ValueError):
        bad.migrate("u", source, expected_version=1)
    data2 = destination("status")
    dest = owner(db, data2, "a")
    with pytest.raises(ValueError):
        dest.migrate("u", source, expected_version=1, map_state=lambda _: {})
    assert dest.migrate("u", source, expected_version=1)
    assert dest.read("u")["state"] == dict(status="open", phase="ready")
    tampered = deepcopy(data2)
    tampered["application"]["transitions"]["migrations"].clear()
    with pytest.raises(ValueError):
        validate_records(tampered)
    db.close()


def test_batch_checkpoint_and_replay(tmp_path):
    path = tmp_path / "db"
    db = sqlite3.connect(path)
    data = revision(records(), history_limit=2)
    a = owner(db, data, "a")
    b = owner(db, data, "b")

    def steps(i):
        return [
            (item, request(data, k), i)
            for item, k in zip(
                "ab", ("send", "receive") if i % 2 == 0 else ("receive", "send")
            )
        ]

    for i in range(2):
        assert a.execute_many("u", steps(i), request_id=str(i))
    assert not a.execute_many("u", [steps(2)[0], steps(0)[1]])
    assert a.checkpoint("u") is None
    for i in range(2, 10):
        assert a.execute_many("u", steps(i), request_id=str(i))
    assert b.receipt_count("u") == 2
    db.close()
    db = sqlite3.connect(path)
    a = owner(db, data, "a")
    assert a.checkpoint("u") == dict(
        version=8, command="receive", state={"status": "open"}, balances={"units": 5}
    )
    assert [r["version"] for r in a.history("u")] == [9, 10]
    assert a.checkpoint("other") is None
    assert (
        a.execute_many("u", steps(0), request_id="0") and a.read("u")["version"] == 10
    )
    assert db.execute("SELECT count(*) FROM program_balance_history").fetchone() == (4,)
    db.close()


@pytest.mark.parametrize("limit", [0, True, 4097])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        revision(records(), history_limit=limit)
