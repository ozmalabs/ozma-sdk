import json
import os
import sqlite3
import subprocess
from threading import Thread
from contextlib import contextmanager

import pytest

from ozma_sdk.maintenance_dispatch import grant, run
from ozma_sdk.maintenance import jobs
from ozma_sdk.provider_service import Server as Provider, issue, revoke
from ozma_sdk.remote_provider import RemoteLedger
from test_maintenance_dispatch import prepare as prepare_local


@contextmanager
def Server(path, port=0, tls=None):
    with Provider(path, port) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            server.origin = f"https://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def prepare(tmp_path, provider="remote-ledger"):
    scope, pin, _ = prepare_local(tmp_path, **{"provider": provider})
    grant(*scope, "execute", True)
    return scope, pin


def operator_file(path, origin, secret, pin):
    path.write_text(json.dumps({"origin": origin, "secret": secret, "pin": pin}))
    path.chmod(0o600)
    return path


def native_run(scope, config, option="--remote"):
    root, principal, workspace, binding = scope
    binary = os.environ.get("OZMA_NATIVE_DELIVERY") or pytest.skip(
        "native delivery required"
    )
    result = subprocess.run(
        [
            binary,
            "dispatch",
            "run",
            str(root),
            "--principal",
            principal,
            "--workspace",
            workspace,
            "--binding",
            binding,
            option,
            str(config),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_remote_python_and_native_share_receipt_ledger(tmp_path):
    scope, pin = prepare(tmp_path)
    handle, secret = issue(tmp_path / "provider", pin, 120, 64)
    with Server(tmp_path / "provider", port=0) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        assert run(*scope, RemoteLedger(config, pin, 64))[0]["state"] == "completed"
        assert jobs(*scope)[0]["state"] == "completed"
        assert native_run(scope, config) == []
        with sqlite3.connect(tmp_path / "provider") as db:
            assert db.execute(
                "SELECT count(*) FROM maintenance_requests"
            ).fetchone() == (1,)
    revoke(tmp_path / "provider", handle)


@pytest.mark.parametrize("accepted", [True, False])
@pytest.mark.parametrize("native", [True, False])
def test_remote_stop_race(tmp_path, accepted, native):
    from ozma_sdk.maintenance_dispatch import stop_remote

    scope, pin = prepare(tmp_path)
    path = tmp_path / "service"
    _, secret = issue(path, pin, 120, 64)
    with Server(path) as server:
        config = operator_file(tmp_path / "config", server.origin, secret, pin)
        remote = RemoteLedger(config, pin, 64)
        submit = remote.submit

        def race(d):
            if accepted:
                submit(d)
            with pytest.raises(PermissionError):
                stop_remote(*scope, config, pin, 3, 1)
            grant(*scope, "control", True)
            with pytest.raises(ValueError):
                stop_remote(*scope, config, pin, 3, 0)
            if native:
                binary = os.getenv("OZMA_NATIVE_DELIVERY") or pytest.skip(
                    "native delivery required"
                )
                receipt = json.loads(
                    subprocess.check_output(
                        [
                            binary,
                            "dispatch",
                            "stop-remote",
                            scope[0],
                            "--principal",
                            scope[1],
                            "--workspace",
                            scope[2],
                            "--binding",
                            scope[3],
                            "--remote",
                            config,
                            "--pin",
                            pin,
                            "--id",
                            "3",
                            "--revision",
                            "1",
                        ]
                    )
                )["receipt"]
            else:
                receipt = stop_remote(*scope, config, pin, 3, 1)["receipt"]
            assert receipt["status"] == ("accepted" if accepted else "cancelled")
            assert submit(d) == receipt
            return receipt

        remote.submit = race
        with pytest.raises(ValueError, match="stale attempt"):
            run(*scope, remote)
        assert jobs(*scope)[0]["state"] == ("completed" if accepted else "cancelled")
        with sqlite3.connect(path) as db:
            assert db.execute(
                "SELECT count(*) FROM maintenance_requests"
            ).fetchone() == (1,)


@pytest.mark.parametrize("native", [False, True])
def test_retained_controls(tmp_path, native):
    from test_document_composition import call, serve

    scope, pin, _ = prepare_local(tmp_path, cycles=3)
    with serve(scope[0], native) as host:

        def view():
            return call(host, "/plan?app=freezer-dispatch&surface=overview", "alice")[
                "readings"
            ][-1]["incident"]

        assert "retainedJobs" not in view()
        grant(*scope, "control", True)
        assert [r["id"] for r in view()["retainedJobs"]] == [7, 3]
        grant(*scope, "control", False)
        assert "retainedJobs" not in view()


def test_expiry_capacity_and_pin(tmp_path):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider"
    handle, secret = issue(path, pin, 120, 64)
    with pytest.raises(ValueError):
        issue(path, pin, 120, 65)
    with Server(path) as server:
        config = operator_file(tmp_path / "config", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)
        with pytest.raises(PermissionError):
            client._post("lookup", {"pin": "a" * 64})
        with sqlite3.connect(path) as db:
            db.execute(
                "UPDATE provider_credentials SET expires=0 WHERE handle=?", (handle,)
            )
        with pytest.raises(PermissionError):
            client.capabilities()
        with pytest.raises(subprocess.CalledProcessError):
            native_run(scope, config)
        assert jobs(*scope)[0]["state"] == "pending"


def test_https_provider(tmp_path, monkeypatch):
    import ssl, shutil

    if not shutil.which("openssl"):
        pytest.skip("OpenSSL required")
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider"
    _, secret = issue(path, pin, 120, 64)
    key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-x509",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        capture_output=True,
    )
    leaf = tmp_path / "leaf.pem"
    csr = tmp_path / "leaf.csr"
    ext = tmp_path / "ext"
    ext.write_text(
        "basicConstraints=critical,CA:FALSE\nsubjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n"
    )
    subprocess.run(
        [
            "openssl",
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-keyout",
            tmp_path / "leaf.key",
            "-out",
            csr,
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            csr,
            "-CA",
            cert,
            "-CAkey",
            key,
            "-CAcreateserial",
            "-out",
            leaf,
            "-days",
            "1",
            "-extfile",
            ext,
        ],
        check=True,
        capture_output=True,
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(leaf, tmp_path / "leaf.key")
    with Server(path, tls=ctx) as server:
        config = operator_file(tmp_path / "config", server.origin, secret, pin)
        with pytest.raises(subprocess.CalledProcessError):
            native_run(scope, config)
        with pytest.raises(ssl.SSLCertVerificationError):
            RemoteLedger(config, pin, 64).capabilities()
        config.write_text(
            json.dumps(dict(json.loads(config.read_text()), caPem=cert.read_text()))
        )
        assert (
            RemoteLedger(config, pin, 64).capabilities()["provider"] == "remote-ledger"
        )
        assert native_run(scope, config)[0]["state"] == "completed"


@pytest.mark.parametrize("native", [True, False])
def test_interrupted_cancellation(tmp_path, native):
    scope, pin = prepare(tmp_path)
    path = tmp_path / "provider"
    _, secret = issue(path, pin, 120, 64)
    with Server(path) as server:
        config = operator_file(tmp_path / "config", server.origin, secret, pin)
        client = RemoteLedger(config, pin, 64)

        def lost(desc):
            client.cancel(desc)
            raise OSError("lost cancellation reply")

        client.submit = lost
        assert run(*scope, client)[0]["state"] == "unknown"
        with sqlite3.connect(scope[0] / "host.sqlite") as db:
            db.execute("UPDATE maintenance_jobs SET available=0")
        result = native_run(scope, config) if native else run(*scope, client)
        assert (
            result[0]["state"] == "cancelled"
            and result[0]["receipt"]["status"] == "cancelled"
        )


@pytest.mark.parametrize("native", [True, False])
def test_selection_and_full_ledger(tmp_path, native):
    from ozma_sdk.remote_provider import select

    scope, pin, _ = prepare_local(
        tmp_path, provider="remote-ledger", receiptCapacity=1, cycles=2, maxPerRun=2
    )
    grant(*scope, "execute", True)
    a, b = tmp_path / "first", tmp_path / "second"
    _, s = issue(a, pin, 120, 1)
    _, t = issue(b, pin, 120, 1)
    with Server(a) as first, Server(b) as second:
        x = operator_file(tmp_path / "x", first.origin, s, pin)
        y = operator_file(tmp_path / "y", second.origin, t, pin)
        assert select([x, y], pin, 1, 1) == x
        batch = native_run(scope, x) if native else run(*scope, RemoteLedger(x, pin, 1))
        assert len(batch) == 1 and batch[0]["state"] == "completed"
        assert select([x, y], pin, 1, 1) == y
        assert native_run(scope, x) == [] and run(*scope, RemoteLedger(x, pin, 1)) == []
        assert sorted(j["state"] for j in jobs(*scope)) == ["completed", "pending"]


@pytest.mark.parametrize(
    "mode",
    ["session", "approval", "reconcile", "truncated", "recover", "python-recover"],
)
def test_native_console(tmp_path, mode):
    from http.server import HTTPServer, BaseHTTPRequestHandler

    scope, pin = prepare(tmp_path, "ozagia-console")
    calls = []
    with sqlite3.connect(scope[0] / "host.sqlite") as db:
        op = db.execute("select operation_id from dispatch_records").fetchone()[0]
    text = f"Please review this service request and record it for human review. Do not perform, recommend, or initiate any repair. Maintenance job 3; operation {op}."
    item = dict(text=text, requester=dict(mine=True), id="approval", created_at=1234)

    class Console(BaseHTTPRequestHandler):
        def reply(self, obj):
            assert (
                self.headers["Cookie"] == "ozagia_console=private-fixture"
                and self.headers["Origin"]
                == f"http://127.0.0.1:{self.server.server_port}"
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            assert self.path == "/api/runs/requests"
            self.reply(
                dict(
                    schema="ozagia.console.run_requests.v1",
                    project={},
                    truncated=mode == "truncated",
                    requests=[item] if mode == "reconcile" else [],
                )
            )

        def do_POST(self):
            calls.append(self.path)
            assert json.loads(
                self.rfile.read(int(self.headers["Content-Length"]))
            ) == dict(request=text, idempotency_key=op)
            if self.path == "/api/runs/lookup":
                return self.reply(
                    dict(
                        schema="ozagia.console.run_lookup.v1",
                        accepted=True,
                        session="b" * 32,
                        acceptedAtMs=1234,
                    )
                )
            self.reply(
                dict(
                    schema="ozagia.console.run_submit.v1",
                    state="running",
                    session="a" * 32,
                )
                if mode == "session"
                else dict(schema="ozagia.console.run_request_created.v1", request=item)
            )

    with HTTPServer(("127.0.0.1", 0), Console) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            config = tmp_path / "ozagia"
            config.write_text(
                json.dumps(
                    dict(
                        port=server.server_port,
                        pin=pin,
                        token="private-fixture",
                        execute=True,
                    )
                )
            )
            config.chmod(0o600)
            if mode.endswith("recover"):
                with sqlite3.connect(scope[0] / "host.sqlite") as db:
                    db.execute(
                        "UPDATE maintenance_jobs SET state='unknown',attempt=1,available=0"
                    )
                from ozma_sdk.maintenance_ozagia import OzagiaConsole

                result = (
                    run(*scope, OzagiaConsole(json.loads(config.read_text())))
                    if mode == "python-recover"
                    else native_run(scope, config, "--ozagia")
                )[0]
                assert (
                    calls == ["/api/runs/lookup"]
                    and result["receipt"]["reference"] == "b" * 32
                )
                return
            result = native_run(scope, config, "--ozagia")[0]
            assert result["state"] == (
                "unknown" if mode == "truncated" else "completed"
            )
            assert calls == (
                ["/api/runs/submit"] if mode in ("approval", "session") else []
            )
        finally:
            server.shutdown()
            thread.join()


def test_remote_duplicate_submit_and_lookup_are_idempotent(tmp_path):
    scope, pin = prepare(tmp_path)
    handle, secret = issue(tmp_path / "provider", pin, 120, 64)
    with Server(tmp_path / "provider", port=0) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        provider = RemoteLedger(config, pin, 64)
        # Dispatch once, then replay its exact descriptor through the provider API.
        assert run(*scope, provider)[0]["state"] == "completed"
        with sqlite3.connect(scope[0] / "host.sqlite") as db:
            row = db.execute("SELECT operation_id FROM dispatch_records").fetchone()
        from ozma_sdk.maintenance_dispatch import _authority
        from ozma_sdk.delivery import connect

        with connect(scope[0]) as db:
            db.row_factory = sqlite3.Row
            policy = _authority(db, (scope[1], scope[2], scope[3]))[1]
            descriptor = dict(
                schema="org.ozma.maintenance-operation/1",
                operation=policy["operation"],
                provider=policy["provider"],
                evidence=policy["evidence"],
                pin=pin,
                job=3,
                id=row[0],
            )
        receipt = provider.submit(descriptor)
        assert provider.lookup(descriptor["id"], descriptor=descriptor) == receipt
        assert provider.submit(descriptor) == receipt
        with sqlite3.connect(tmp_path / "provider") as db:
            assert db.execute(
                "SELECT count(*) FROM maintenance_requests"
            ).fetchone() == (1,)
    revoke(tmp_path / "provider", handle)


def test_remote_wrong_pin_rejected_and_revocation_blocks_access(tmp_path):
    scope, pin = prepare(tmp_path)
    handle, secret = issue(tmp_path / "provider", pin, 120, 64)
    with Server(tmp_path / "provider", port=0) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        with pytest.raises((PermissionError, ValueError, OSError)):
            run(*scope, RemoteLedger(config, "wrong-pin", 64))
        revoke(tmp_path / "provider", handle)
        with pytest.raises((PermissionError, ValueError, OSError)):
            RemoteLedger(config, pin, 64).capabilities()
        _, new = issue(tmp_path / "provider", pin, 120, 64)
        operator_file(config, server.origin, new, pin)
        assert native_run(scope, config)[0]["state"] == "completed"


def test_remote_lost_receipt_reconciles_without_resubmit(tmp_path, monkeypatch):
    scope, pin = prepare(tmp_path)
    handle, secret = issue(tmp_path / "provider", pin, 120, 64)
    with Server(tmp_path / "provider", port=0) as server:
        config = operator_file(tmp_path / "operator.json", server.origin, secret, pin)
        provider = RemoteLedger(config, pin, 64)
        submit = provider.submit

        def lose(desc):
            submit(desc)
            raise OSError("receipt lost")

        monkeypatch.setattr(provider, "submit", lose)
        assert run(*scope, provider)[0]["state"] == "unknown"
        with sqlite3.connect(scope[0] / "host.sqlite") as db:
            db.execute("UPDATE maintenance_jobs SET available=0")
        monkeypatch.setattr(
            provider, "submit", lambda _: pytest.fail("unexpected resubmit")
        )
        assert native_run(scope, config)[0]["state"] == "completed"
        with sqlite3.connect(tmp_path / "provider") as db:
            assert db.execute(
                "SELECT count(*) FROM maintenance_requests"
            ).fetchone() == (1,)
    revoke(tmp_path / "provider", handle)
