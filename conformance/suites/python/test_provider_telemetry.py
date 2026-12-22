import json
import sqlite3
import time
from pathlib import Path

import pytest

from ozma_sdk.delivery import admit, bundle, init
from ozma_sdk import observations
from ozma_sdk.provider_telemetry import metrics, publish


def test_provider_telemetry_bundle_and_aggregate_publication(tmp_path):
    example = json.loads(
        (
            Path(__file__).parents[3] / "examples/delivery/provider-telemetry.json"
        ).read_text()
    )
    root = tmp_path / "host"
    init(root, 10)
    image = tmp_path / "telemetry.ozro"
    pin = bundle(image, example)["pin"]
    admit(
        root,
        image,
        pin,
        ["provider-telemetry"],
        ["alice"],
        capabilities=["workspace", "document"],
    )

    ledger = tmp_path / "provider.sqlite"
    from ozma_sdk.provider_service import issue
    from ozma_sdk.workspace_access import issue as authorize

    _, secret = issue(ledger, pin, 120, 8)
    assert metrics(ledger)["used-slots"] == 0
    from test_remote_dispatch import Server, operator_file
    from ozma_sdk.remote_provider import RemoteLedger

    with Server(ledger) as server:
        client = RemoteLedger(
            operator_file(tmp_path / "client", server.origin, secret, pin), pin, 8
        )
        for i in (1, 2):
            client.submit(
                dict(
                    schema="org.ozma.maintenance-operation/1",
                    provider="remote-ledger",
                    operation="record-service-request",
                    evidence="accepted",
                    id=str(i) * 64,
                    pin=pin,
                    job=i,
                )
            )
    assert metrics(ledger)["remaining-slots"] == 6
    tokens = tmp_path / "tokens"
    tokens.touch(mode=0o600)
    grants = [
        dict(
            metric=k,
            token=authorize(
                root, "alice", "provider-telemetry", "overview", k, 120, publish=True
            )[1],
        )
        for k in metrics(ledger)
    ]
    tokens.write_text(json.dumps(grants))
    assert len(publish(ledger, root, tokens)) == 6
    with sqlite3.connect(root / "host.sqlite") as db:
        assert dict(db.execute("SELECT binding,value FROM observations")) == {
            k: str(v) for k, v in metrics(ledger).items()
        }
    grants[0]["token"] = grants[1]["token"]
    tokens.write_text(json.dumps(grants))
    with pytest.raises(observations.PublicationError):
        publish(ledger, root, tokens)


def test_unauthorized_observation_publication_rejected(tmp_path):
    db = sqlite3.connect(":memory:")
    with pytest.raises(observations.PublicationError) as error:
        observations.publish(
            db,
            "not-a-granted-token",
            {
                "publisher": "local-provider-ledger",
                "observedAtMs": int(time.time() * 1000),
                "quality": "good",
                "value": "1",
            },
        )
    assert error.value.args == (403,)
