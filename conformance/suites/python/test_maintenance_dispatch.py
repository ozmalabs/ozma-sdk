import json, time, sqlite3
from pathlib import Path
import pytest
from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk.maintenance_dispatch import grant, run
from ozma_sdk.maintenance_provider import LocalLedger
from ozma_sdk.incidents import set_response
from ozma_sdk.maintenance import claim, jobs
from ozma_sdk.workspace_access import issue
from test_document_composition import call, serve
from test_maintenance_queue import publish_cycle


def prepare(tmp_path, cycles=1, **options):
    app = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "examples/delivery/temperature-dispatch.json"
        ).read_text()
    )[0]
    root = tmp_path / "owner"
    image = tmp_path / "dispatch.ozro"
    app["bindings"][-1]["incident"]["response"]["queue"]["dispatch"].update(options)
    pin = bundle(image, [app])["pin"]
    init(root, 10)
    admit(
        root, image, pin, [app["id"]], ["alice"], capabilities=["workspace", "document"]
    )
    scope = (root, "alice", app["id"], "excursion")
    set_response(*scope, True)
    _, token = issue(root, "alice", app["id"], "overview", "air", 120, publish=True)
    from unittest.mock import patch

    start = time.time_ns() // 1000000
    for i in range(cycles):
        now = start + i * 120000
        with patch("time.time_ns", return_value=now * 1000000):
            publish_cycle(root, app["bindings"][-1], token, now)
    return (
        scope,
        pin,
        LocalLedger(tmp_path / "ledger", options.get("receiptCapacity", 64)),
    )


def test_resource_limits(tmp_path):
    scope, _, provider = prepare(tmp_path, cycles=4, maxPerRun=2, receiptCapacity=3)
    grant(*scope, "execute", True)
    assert [item["state"] for item in run(*scope, provider)] == [
        "completed",
        "completed",
    ]
    assert [item["state"] for item in run(*scope, provider)] == ["completed", "failed"]
    assert run(*scope, provider) == []
    with sqlite3.connect(provider.path) as db:
        assert db.execute("SELECT count(*) FROM maintenance_requests").fetchone() == (
            3,
        )


def test_control_does_not_interrupt_running_work(tmp_path):
    from ozma_sdk.maintenance_dispatch import control
    from ozma_sdk.observations import PublicationError

    scope, pin, provider = prepare(tmp_path, cycles=2, maxConcurrent=1)
    for role in ["execute", "control"]:
        grant(*scope, role, True)
    submit = provider.submit

    def during(desc):
        assert run(*scope, provider) == []
        with sqlite3.connect(scope[0] / "host.sqlite") as db:
            with pytest.raises(PublicationError, match="409"):
                control(
                    db,
                    "alice",
                    dict(
                        principal="alice",
                        workspace=scope[2],
                        binding=scope[3],
                        id=desc["job"],
                        pin=pin,
                        revision=1,
                        action="cancel",
                    ),
                )
        return submit(desc)

    provider.submit = during
    assert len(run(*scope, provider)) == 2


@pytest.mark.parametrize("native", [False, True])
def test_control_and_dispatch(tmp_path, native):
    scope, pin, provider = prepare(tmp_path)
    with pytest.raises(PermissionError):
        run(*scope, provider)
    with pytest.raises(PermissionError):
        claim(*scope)
    grant(*scope, "execute", True)
    with serve(scope[0], native) as host:

        def job():
            return call(host, "/plan?app=freezer-dispatch&surface=overview", "alice")[
                "readings"
            ][-1]["incident"]["job"]

        def control(action, revision, status=200):
            return call(
                host,
                "/maintenance/control",
                "alice",
                "POST",
                dict(
                    principal="alice",
                    workspace=scope[2],
                    binding=scope[3],
                    id=3,
                    pin=pin,
                    revision=revision,
                    action=action,
                ),
                expected=status,
            )

        control("cancel", 0, 403)
        grant(*scope, "control", True)
        op = job()["operationId"]
        assert control("suspend", 0)["state"] == "suspended"
        assert run(*scope, provider) == []
        control("cancel", 0, 409)
        assert control("resume", 1)["state"] == "pending"
        receipt = run(*scope, provider)[0]["receipt"]
        assert receipt == provider.lookup(op) == job()["receipt"]
        assert job()["state"] == "completed" and run(*scope, provider) == []
        control("cancel", job()["revision"], 409)


@pytest.mark.parametrize("native", [False, True])
def test_cancel(tmp_path, native):
    scope, pin, provider = prepare(tmp_path)
    grant(*scope, "control", True)
    grant(*scope, "execute", True)
    with serve(scope[0], native) as host:
        call(
            host,
            "/maintenance/control",
            "alice",
            "POST",
            dict(
                principal="alice",
                workspace=scope[2],
                binding=scope[3],
                id=3,
                pin=pin,
                revision=0,
                action="cancel",
            ),
        )
    assert jobs(*scope)[0]["state"] == "cancelled" and not run(*scope, provider)


def test_lost_receipt(tmp_path):
    scope, pin, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    submit = provider.submit

    def lost(desc):
        submit(desc)
        raise OSError("lost reply")

    provider.submit = lost
    assert run(*scope, provider)[0]["state"] == "unknown"
    assert run(*scope, provider) == []
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET available=0")
    provider.submit = lambda _: pytest.fail("must reconcile first")
    assert run(*scope, provider)[0]["state"] == "completed"
    with sqlite3.connect(provider.path) as db:
        assert db.execute("select count(*) from maintenance_requests").fetchone() == (
            1,
        )


def test_policy_and_scheduler(tmp_path):
    from ozma_sdk.maintenance_dispatch import run_due

    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    with pytest.raises(ValueError):
        run(*scope, LocalLedger(tmp_path / "wrong", 1))
    assert run_due(*scope, provider)[0]["state"] == "completed"
    assert run_due(*scope, provider) == []
    set_response(*scope, False)
    set_response(*scope, True)
    with pytest.raises(PermissionError):
        run(*scope, provider)


@pytest.mark.parametrize(
    "bad",
    [
        {"maxConcurrent": True},
        {"maxPerRun": 17},
        {"receiptCapacity": 0},
        {"provider": "anything"},
        {"controls": []},
        {"extra": False},
    ],
)
def test_invalid_dispatch(tmp_path, bad):
    with pytest.raises(ValueError):
        prepare(tmp_path, **bad)


def test_concurrent_dispatch(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    scope, _, provider = prepare(tmp_path)
    grant(*scope, "execute", True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda _: run(*scope, provider), range(8)))
    assert sum(map(len, outcomes)) == 1


def test_ozagia_console_protocol(tmp_path, monkeypatch):
    from ozma_sdk.maintenance_ozagia import OzagiaConsole

    scope, _, _ = prepare(tmp_path, provider="ozagia-console")
    grant(*scope, "execute", True)
    seen = []

    def invoke(binding, operation, args):
        if operation == "requests":
            return dict(
                status=200,
                body=dict(
                    schema="ozagia.console.run_requests.v1",
                    project={"id": "demo"},
                    requests=seen,
                    truncated=False,
                ),
            )
        assert operation == "submit"
        seen.append(
            dict(
                id="approval-1",
                text=args["request"],
                requester={"mine": True},
                created_at=123456,
            )
        )
        raise OSError("lost Ozagia response")

    monkeypatch.setattr("ozma_sdk.maintenance_ozagia.invoke", invoke)
    provider = OzagiaConsole({"execute": True})
    assert run(*scope, provider)[0]["state"] == "unknown"
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        db.execute("UPDATE maintenance_jobs SET available=0")
    assert run(*scope, provider)[0]["receipt"]["reference"] == "approval-1"
    assert len(seen) == 1
