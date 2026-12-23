import sqlite3
from copy import deepcopy

import pytest
from ozma_sdk.program_transition import SCHEMA, TransitionOwner
from ozma_sdk.widget_intent import compile_tree, validate_records


def generate(name):
    keys = ["reserve", "ship", "reset", "invalid"]
    nodes = [
        dict(
            id=k,
            parent=None if k == "root" else "root",
            role="window" if k == "root" else "button",
            label=k,
            visible=True,
            enabled=True,
        )
        for k in ["root", *keys]
    ]
    tasks = {
        k: dict(
            contract="org.example.order",
            operation=k,
            permissions=["order.write"],
            revision="1",
            confirmation=False,
        )
        for k in keys
    }

    def action(before, after, reset=None):
        return {"when": before, "set": after, "invalidate": reset or []}

    return compile_tree(
        name,
        nodes,
        tasks,
        resources={
            "reservation": dict(domain="Stock", producer="reserve", consumers=["ship"])
        },
        transitions=dict(
            schema=SCHEMA,
            domains=dict(order=["open", "done"], stock=["free", "held", "gone"]),
            initial=dict(order="open", stock="free"),
            forbidden=[dict(stock="free", order="done")],
            transitions={
                "reserve": action(dict(stock="free"), dict(stock="held")),
                "ship": action(dict(stock="held"), dict(stock="gone", order="done")),
                "reset": action(
                    dict(stock="gone"), dict(order="open", stock="free"), ["reserve"]
                ),
                "invalid": action(dict(order="open"), dict(order="done")),
            },
        ),
    )


@pytest.mark.parametrize("name", ["orders", "rentals"])
def test_generated_program(tmp_path, name):
    records = generate(name)
    app = records["application"]
    path = tmp_path / "orders.sqlite"

    def request(key):
        return dict(
            appId=name,
            revision=app["revision"],
            control=key,
            target="invoke." + key,
            task=app["tasks"]["invoke." + key],
            arguments={},
        )

    def owner(db):
        return TransitionOwner(
            db, records, lambda s: s, lambda actor, op: actor != "denied"
        )

    db = sqlite3.connect(path)
    other = sqlite3.connect(path)
    a = owner(db)
    b = owner(other)
    try:
        with pytest.raises(PermissionError):
            a.execute("denied", request("reserve"), expected_version=0)
        assert not a.execute("alice", request("invalid"), expected_version=0)
        assert not a.execute("alice", request("ship"), expected_version=0)
        offline = request("reserve")
        assert a.execute("alice", offline, expected_version=0)
        assert not b.execute("alice", offline, expected_version=0)
        assert b.read("bob")["version"] == 0
        db.execute(
            "CREATE TRIGGER block BEFORE INSERT ON program_receipts BEGIN SELECT RAISE(ABORT,'test'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            a.execute("alice", request("ship"), expected_version=1)
        assert (
            b.read("alice")["state"] == {"order": "open", "stock": "held"}
            and b.receipt_count("alice") == 1
        )
        db.execute("DROP TRIGGER block")
        assert b.execute("alice", request("ship"), expected_version=1)
        assert a.read("alice")["state"] == dict(order="done", stock="gone")
        assert a.execute("alice", request("reset"), expected_version=2)
        assert not any(
            k.startswith("completed.") and k != "completed.reset"
            for k in b.read("alice")["facts"]
        )
        tampered = deepcopy(records)
        tampered["application"]["transitions"]["forbidden"] = []
        with pytest.raises(ValueError):
            validate_records(tampered)
    finally:
        db.close()
        other.close()


def test_typed_model_contract():
    from ozma_sdk.program_contract import edit

    nodes = [
        dict(id=k, parent=p, role=r, label=k, visible=True, enabled=True)
        for k, p, r in [("root", None, "window"), ("stock", "root", "table")]
    ]
    spec = dict(
        permission="stock.write",
        maxLength=12,
        required=True,
        columns=[0, 1],
        fields={"0": dict(type="decimal", min="0", max="10"), "1": dict(type="date")},
    )
    records = compile_tree("stock", nodes, model_contracts={"stock": spec})
    model = dict(
        type="table", revision=1, columns=["Price", "Date"], rows=[["2", "2024-02-29"]]
    )

    def update(c, value):
        return edit(
            records,
            "stock",
            model,
            dict(
                op="cell",
                revision=1,
                row=0,
                column=c,
                before=model["rows"][0][c],
                value=value,
            ),
            revision=records["application"]["revision"],
            authorize=lambda _: True,
        )

    assert update(0, "9.99")["rows"][0][0] == "9.99"
    with pytest.raises(ValueError):
        update(0, "10.01")
    with pytest.raises(ValueError):
        update(1, "2025-02-29")
