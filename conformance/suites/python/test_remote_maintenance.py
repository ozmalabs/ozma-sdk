"""Remote maintenance CLI conformance using a scoped worker credential."""

import json
import fcntl
import os
import subprocess
import time
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from ozma_sdk.worker_access import issue
from test_document_composition import serve
from test_maintenance_queue import publish_cycle, setup


@pytest.fixture
def native_delivery():
    binary = os.environ.get("OZMA_NATIVE_DELIVERY")
    if not binary or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        pytest.skip("OZMA_NATIVE_DELIVERY must name an executable")
    return binary


def invoke(binary, origin, credential, state, operation, pin=None, outcome=None):
    command = [
        binary,
        "remote-maintenance",
        "--origin",
        origin,
        "--credential",
        str(credential),
        "--state",
        str(state),
        "--worker",
        "shift-one",
        "--pin",
        str(pin or ""),
        operation,
    ]
    if outcome is not None:
        command.append(outcome)
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise subprocess.CalledProcessError(
            result.returncode, command, result.stdout, result.stderr
        )
    return json.loads(result.stdout)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("outcome", ["completed", "retry", "failed"])
def test_remote_maintenance_lifecycle(native_delivery, tmp_path, native, outcome):
    root = tmp_path / "owner"
    _, binding, pin, scope, publisher = setup(root, tmp_path)
    _, secret = issue(*scope, worker="shift-one", ttl=120)
    credential = tmp_path / "credential"
    credential.write_text(secret)
    credential.chmod(0o600)
    state = tmp_path / "private-state"
    state.mkdir(mode=0o700)
    state.chmod(0o700)

    with serve(root, native) as host:
        origin = f"http://127.0.0.1:{host.server_port}"
        empty = invoke(native_delivery, origin, credential, state, "claim", pin)
        assert empty is None
        assert json.loads((state / "worker.json").read_text())["sequence"] == 1
        # A fresh queue cycle provides a job after the initial empty poll.
        publish_cycle(root, binding, publisher, time.time_ns() // 1_000_000)
        lease = invoke(native_delivery, origin, credential, state, "claim", pin)
        assert {"id", "pin", "worker", "attempt", "deadline"} <= lease.keys()
        assert lease["pin"] == pin and lease["worker"] == "shift-one"
        assert "token" not in lease
        journal = state / "worker.json"
        assert journal.stat().st_mode & 0o777 == 0o600
        assert json.loads(journal.read_text())["sequence"] == 2
        # Simulate process loss after owner commit but before local lease save.
        interrupted = json.loads(journal.read_text())
        for field in ("deadline", "attempt", "id"):
            interrupted.pop(field)
        interrupted["phase"] = "claiming"
        journal.write_text(json.dumps(interrupted))
        assert (
            invoke(native_delivery, origin, credential, state, "recover", pin) == lease
        )
        assert secret not in journal.read_text()
        with pytest.raises(subprocess.CalledProcessError):
            invoke(native_delivery, origin, credential, state, "claim", "0" * 64)
        assert invoke(native_delivery, origin, credential, state, "claim", pin) == lease
        receipt = invoke(
            native_delivery, origin, credential, state, "finish", pin, outcome
        )
        assert (
            receipt["state"] == ("pending" if outcome == "retry" else outcome)
            and "token" not in receipt
        )
        assert "token" not in json.loads(journal.read_text())
        assert (
            invoke(native_delivery, origin, credential, state, "finish", pin, outcome)
            == receipt
        )
        assert (
            invoke(native_delivery, origin, credential, state, "status", pin) == receipt
        )
        interrupted.pop("sequence")
        interrupted.pop("token")
        journal.write_text(json.dumps(interrupted))
        with pytest.raises(subprocess.CalledProcessError):
            invoke(native_delivery, origin, credential, state, "recover", pin)


def test_remote_maintenance_rejects_bad_permissions_and_origin(
    native_delivery, tmp_path
):
    root = tmp_path / "owner"
    _, _, pin, scope, _ = setup(root, tmp_path)
    _, secret = issue(*scope, worker="shift-one", ttl=120)
    credential = tmp_path / "credential"
    credential.write_text(secret)
    credential.chmod(0o644)
    state = tmp_path / "private-state"
    state.mkdir(mode=0o755)
    state.chmod(0o755)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, "http://127.0.0.1:1", credential, state, "status", pin)
    credential.chmod(0o600)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, "http://127.0.0.1:1", credential, state, "status", pin)
    state.chmod(0o700)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, "http://example.com", credential, state, "status", pin)
    fd = os.open(state, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(subprocess.CalledProcessError):
            invoke(
                native_delivery, "https://example.org", credential, state, "status", pin
            )
    finally:
        os.close(fd)
    link = tmp_path / "link"
    link.symlink_to(credential)
    with pytest.raises(subprocess.CalledProcessError):
        invoke(native_delivery, "https://example.org", link, state, "status", pin)
    for origin in [
        "https://user@example.org",
        "https://example.org/path",
        "https://example.org?x=1",
        "http://localhost:80",
    ]:
        with pytest.raises(subprocess.CalledProcessError):
            invoke(native_delivery, origin, credential, state, "status", pin)


@pytest.mark.parametrize(
    "fault", ["lost-claim", "lost-finish", "redirect", "oversized", "wrong-pin"]
)
@pytest.mark.parametrize("outcome", ["completed", "retry", "failed"])
def test_remote_worker_uncertain_reply(native_delivery, tmp_path, fault, outcome):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    credential = tmp_path / "secret"
    credential.touch(mode=0o600)
    credential.write_text("a" * 43)
    pin = "c" * 64
    requests = []

    class Owner(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.path, body))
            if (fault == "lost-claim" and len(requests) == 1) or (
                fault == "lost-finish" and len(requests) == 2
            ):
                return
            if fault == "redirect":
                self.send_response(307)
                self.send_header("Location", "/unexpected")
                self.end_headers()
                return
            data = dict(id=3, pin=pin, worker="shift-one", attempt=1)
            if self.path.endswith("claim"):
                claim = json.loads(body)
                assert claim["sequence"] == 1
                data.update(
                    deadline=time.time_ns() // 1000000 + 30000, token=claim["token"]
                )
            else:
                data.update(
                    deadline=None,
                    finished=None if outcome == "retry" else 123,
                    available=100,
                    state="pending" if outcome == "retry" else outcome,
                )
            if fault == "wrong-pin":
                data["pin"] = "d" * 64
            raw = b"x" * 4097 if fault == "oversized" else json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Owner) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}
        )
        thread.start()

        def run(command, outcome=None):
            return invoke(
                native_delivery,
                f"http://127.0.0.1:{server.server_port}",
                credential,
                state,
                command,
                pin,
                outcome,
            )

        try:
            if fault == "lost-finish":
                run("claim")
                with pytest.raises(subprocess.CalledProcessError):
                    run("finish", outcome)
                assert run("status")["state"] == "finishing"
                with pytest.raises(subprocess.CalledProcessError):
                    run("finish", "completed" if outcome == "failed" else "failed")
                with pytest.raises(subprocess.CalledProcessError):
                    run("claim")
                assert run("finish", outcome)["state"] == (
                    "pending" if outcome == "retry" else outcome
                )
                assert len(requests) == 3 and requests[1] == requests[2]
            elif fault == "lost-claim":
                with pytest.raises(subprocess.CalledProcessError):
                    run("claim")
                assert run("status")["state"] == "claiming"
                claim_request = requests[0]
                with pytest.raises(subprocess.CalledProcessError):
                    run("claim")
                assert len(requests) == 1
                lease = run("recover")
                assert lease["id"] == 3
                assert requests[1] == claim_request
                assert run("claim") == lease and len(requests) == 2
                assert run("finish", outcome)["state"] == (
                    "pending" if outcome == "retry" else outcome
                )
            else:
                with pytest.raises(subprocess.CalledProcessError):
                    run("claim")
                assert run("status")["state"] == "claiming"
                with pytest.raises(subprocess.CalledProcessError):
                    run("claim")
                assert len(requests) == 1
        finally:
            server.shutdown()
            thread.join()
