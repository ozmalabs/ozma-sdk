import base64
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from ozma_sdk.delivery import Host, init, admit, bundle, connect


class Console(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.record()

    def do_POST(self):
        self.record()

    def record(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else b""
        type(self).seen.append((self.command, self.path, dict(self.headers), body))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')


@pytest.fixture
def setup(tmp_path):
    Console.seen = []
    fake = ThreadingHTTPServer(("127.0.0.1", 0), Console)
    ft = threading.Thread(target=fake.serve_forever, daemon=True)
    ft.start()
    root = tmp_path / "host"
    init(root, 10)
    with Host(
        root,
        0,
        ozagia={
            "alice": {
                "port": fake.server_port,
                "token": "private-token",
                "execute": False,
            }
        },
    ) as host:
        thread = threading.Thread(target=host.serve_forever)
        thread.start()
        try:
            apps = json.loads(
                (
                    Path(__file__).parents[3] / "examples/delivery/ozagia.json"
                ).read_text()
            )
            image = tmp_path / "ozagia"
            info = bundle(image, apps)
            admit(
                root,
                image,
                info["pin"],
                [a["id"] for a in apps],
                ["alice"],
                capabilities=["ozagia"],
            )
            yield host, fake
        finally:
            host.shutdown()
            thread.join()
            fake.shutdown()
            ft.join()
            fake.server_close()


def call(host, path, method="GET", body=None, user="alice", expected=200):
    auth = json.loads((host.root / "accounts.json").read_text())
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Ozma-Action": "1",
    }
    if user:
        headers["Authorization"] = (
            "Basic "
            + base64.b64encode((user + ":" + auth.get(user, "wrong")).encode()).decode()
        )
    c = http.client.HTTPConnection("127.0.0.1", host.server_port, timeout=5)
    try:
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        data = r.read()
        assert r.status == expected, (r.status, data)
        assert r.getheader("Cache-Control") == "private, no-store"
        return (
            json.loads(data)
            if r.getheader("Content-Type") == "application/json"
            else data
        )
    finally:
        c.close()


def invoke(host, plan, operation, args, principal="alice", revision=None, expected=200):
    return call(
        host,
        "/invoke/ozagia",
        "POST",
        {
            "principal": principal,
            "revision": revision if revision is not None else plan["revision"],
            "operation": operation,
            "args": args,
        },
        expected=expected,
    )


def test_ozagia_console_contract(setup):
    host, fake = setup
    plan = call(host, "/plan?app=ozagia")
    assert plan["app"]["kind"] == "ozagia"
    invoke(
        host, plan, "preview", {"request": "Example", "idempotency_key": "stable-key"}
    )
    assert Console.seen
    for _, _, headers, _ in Console.seen:
        assert headers.get("Cookie") == "ozagia_console=private-token"
        assert headers.get("Origin") == f"http://127.0.0.1:{fake.server_port}"
        assert "Authorization" not in headers


def test_ozagia_denials(setup):
    host, _ = setup
    plan = call(host, "/plan?app=ozagia")
    invoke(
        host,
        plan,
        "preview",
        {"request": "Example", "idempotency_key": "stable-key"},
        principal="bob",
        expected=403,
    )
    invoke(
        host,
        plan,
        "preview",
        {"request": "Example", "idempotency_key": "stable-key"},
        revision="stale",
        expected=409,
    )
    invoke(host, plan, "arbitrary", {}, expected=400)
    invoke(host, plan, "preview", {"unexpected": True}, expected=400)
    assert not Console.seen


def test_ozagia_preview_and_execute(setup):
    host, _ = setup
    plan = call(host, "/plan?app=ozagia")
    args = {"request": "Example", "idempotency_key": "stable-key"}
    invoke(host, plan, "preview", args)
    invoke(host, plan, "submit", args, expected=403)
    host.ozagia["alice"]["execute"] = True
    before = len(Console.seen)
    invoke(host, plan, "submit", args)
    invoke(host, plan, "submit", args)
    forwarded = [json.loads(entry[3]) for entry in Console.seen[before:]]
    assert len(forwarded) == 2
    assert all(item["idempotency_key"] == "stable-key" for item in forwarded)


def test_ozagia_run_session_forwarding(setup):
    host, _ = setup
    invoke(host, call(host, "/plan?app=ozagia"), "run", {"id": "a" * 32})
    assert len(Console.seen) == 1
    assert Console.seen[0][0] == "GET"
    assert Console.seen[0][1] == "/api/runs/session?id=" + "a" * 32


def test_ozagia_grant_removed_denies_before_console(setup):
    host, _ = setup
    plan = call(host, "/plan?app=ozagia")
    # Remove the app capability grant for Alice.
    with connect(host.root) as db:
        db.execute(
            "UPDATE grants SET capability=NULL WHERE name='alice' AND app='ozagia'"
        )
    invoke(
        host,
        plan,
        "preview",
        {"request": "Example", "idempotency_key": "stable-key"},
        expected=403,
    )
    assert not Console.seen
