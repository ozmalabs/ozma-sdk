import pytest

from ozma_sdk.maintenance_ozagia import OzagiaConsole


def descriptor():
    return {
        "schema": "org.ozma.maintenance-operation/1",
        "operation": "record-service-request",
        "id": "a" * 64,
        "pin": "b" * 64,
        "job": 7,
        "provider": "ozagia-console",
        "evidence": "accepted",
    }


def receipt(ident="a" * 64):
    return {
        "schema": "org.ozma.maintenance-receipt/1",
        "id": ident,
        "provider": "ozagia-console",
        "status": "accepted",
        "reference": "fixture-123",
        "acceptedAtMs": 123456,
    }


def test_capabilities_and_submit_fixture(monkeypatch):
    seen = []

    def fake(binding, operation, args):
        seen.append((operation, args))
        return {"status": 201, "body": receipt()}

    monkeypatch.setattr("ozma_sdk.maintenance_ozagia.invoke", fake)
    client = OzagiaConsole({"execute": True})
    assert client.capabilities() == {
        "schema": "org.ozma.maintenance-provider/1",
        "provider": "ozagia-console",
        "operation": "record-service-request",
        "evidence": "accepted",
    }
    assert client.submit(descriptor()) == receipt()
    operation, args = seen[0]
    assert operation == "submit"
    assert args["idempotency_key"] == "a" * 64
    assert "review" in args["request"] and "Do not" in args["request"]
    assert "repair" in args["request"]


def test_submit_requires_execution_and_valid_descriptor(monkeypatch):
    client = OzagiaConsole({"execute": False})
    with pytest.raises(PermissionError):
        client.submit(descriptor())
    with pytest.raises(ValueError):
        OzagiaConsole({"execute": True}).submit({**descriptor(), "id": "bad"})


def test_lookup_by_idempotency_key(monkeypatch):
    monkeypatch.setattr(
        "ozma_sdk.maintenance_ozagia.invoke",
        lambda binding, operation, args: {
            "status": 200,
            "body": [{"idempotency_key": "a" * 64, "receipt": receipt()}],
        },
    )
    assert OzagiaConsole({"execute": False}).lookup("a" * 64) == receipt()


def test_lookup_absence_and_malformed_fail_closed(monkeypatch):
    monkeypatch.setattr(
        "ozma_sdk.maintenance_ozagia.invoke",
        lambda binding, operation, args: {"status": 200, "body": []},
    )
    client = OzagiaConsole({"execute": False})
    assert client.lookup("a" * 64) is None
    monkeypatch.setattr(
        "ozma_sdk.maintenance_ozagia.invoke",
        lambda binding, operation, args: {
            "status": 200,
            "body": [{"idempotency_key": "a" * 64}],
        },
    )
    with pytest.raises(OSError):
        client.lookup("a" * 64)


@pytest.mark.parametrize("approval", [True, False])
def test_console_wire_format(monkeypatch, approval):
    def fake(binding, operation, args):
        assert operation == "submit"
        if approval:
            return dict(
                status=200,
                body=dict(
                    schema="ozagia.console.run_request_created.v1",
                    request=dict(
                        id="request-1", text=args["request"], created_at=1797931959201
                    ),
                ),
            )
        return dict(
            status=200,
            body=dict(
                schema="ozagia.console.run_submit.v1",
                session="c" * 32,
                state="running",
                replayed=False,
            ),
        )

    monkeypatch.setattr("ozma_sdk.maintenance_ozagia.invoke", fake)
    result = OzagiaConsole({"execute": True}).submit(descriptor())
    if approval:
        assert (
            result["acceptedAtMs"] == 1797931959201
            and result["reference"] == "request-1"
        )
    else:
        assert result["reference"] == "c" * 32
