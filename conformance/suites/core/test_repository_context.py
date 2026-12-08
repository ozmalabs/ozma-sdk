import copy
import hashlib
import http.server
import json
import os
import ssl
import select
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from ozma_sdk.repository_context import (
    ContextContractError,
    ContextTransportError,
    RepositoryContextClient,
    load_contract,
    validate_task_context_request,
    validate_task_context_result,
)

SPEC = Path(__file__).resolve().parents[3] / "spec"


def _tls_fixture(directory):
    cert, key = Path(directory) / "cert.pem", Path(directory) / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=sdk-context-test", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True, timeout=10)
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    return cert, key, pin


def _read_ready(stream, timeout=20):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while b"\n" not in data and len(data) < 4096:
        if not select.select([stream], [], [], max(0, deadline - time.monotonic()))[0]:
            raise AssertionError("provider readiness timeout")
        chunk = os.read(stream.fileno(), 4096)
        if not chunk:
            raise AssertionError("provider exited before readiness")
        data.extend(chunk)
    return json.loads(data.partition(b"\n")[0])



def _example():
    return {
        "version": 1, "ok": True, "task": "retry", "freshness": "current",
        "freshness_note": "Point-in-time observation",
        "snapshot": {"freshness": "fresh", "verification_errors": [], "current_tree_digest": "observation",
                     "root": "checkout-A", "snapshot_root": "checkout-A"},
        "budget": {"snippet_char_limit": 8, "estimated_tokens_requested": 2,
                   "snippet_chars": 5, "scope": "snippet text only"},
        "items": [{"node": {"id": 1, "type": "Symbol", "label": "retry"},
                   "why": "matched", "attrs": {}, "related": {},
                   "snippet": {"path": "src/retry.py", "lines": "1-2", "text": "café!",
                               "estimated_tokens": 2, "truncated_by_provider": False}}],
    }


class RepositoryContextContractTests(unittest.TestCase):
    def test_packaged_native_contract_and_defaults(self):
        schema = json.loads((SPEC / "schemas/core/service-contract-v1.schema.json").read_text())
        contract = load_contract()
        Draft202012Validator(schema).validate(contract)
        self.assertEqual((contract["id"], contract["revision"]), ("repository-context", "draft-1"))
        self.assertEqual(list(contract["operations"]), ["taskContext"])
        operation = contract["operations"]["taskContext"]
        self.assertEqual((operation["pattern"], operation["effects"]), ("read", []))
        Draft202012Validator.check_schema(operation["input"])
        Draft202012Validator.check_schema(operation["output"])
        defaults = validate_task_context_request({"task": "retry"})
        self.assertEqual(defaults, {"task": "retry", "budget_tokens": 1500,
                                    "max_items": 8, "allow_stale": False})
        for field in ("budget_tokens", "max_items", "allow_stale"):
            self.assertEqual(defaults[field], operation["input"]["properties"][field]["default"])
        for case in ({"task": " "}, {"task": "x", "session": "s1"},
                     {"task": "x", "budget_tokens": 0}, {"task": "x", "max_items": True},
                     {"task": "x", "allow_stale": 1}):
            with self.subTest(case=case):
                self.assertFalse(Draft202012Validator(operation["input"]).is_valid(case))
                with self.assertRaises(ContextContractError):
                    validate_task_context_request(case)
        for task in ("\ud800", "x" * 4097):
            with self.assertRaises(ContextContractError):
                validate_task_context_request({"task": task})
        request_schema = Draft202012Validator(operation["input"])
        for whitespace in ("\u0085", "\u00a0", "\u2003", "\ufeff"):
            with self.subTest(whitespace=whitespace):
                if whitespace == "\ufeff":
                    # ECMA \s includes the BOM; Unicode White_Space does not.
                    request_schema.validate({"task": whitespace})
                    validate_task_context_request({"task": whitespace})
                else:
                    errors = list(request_schema.iter_errors({"task": whitespace}))
                    self.assertEqual([(error.validator, list(error.path)) for error in errors],
                                     [("pattern", ["task"])])
                    with self.assertRaisesRegex(ContextContractError, "nonblank"):
                        validate_task_context_request({"task": whitespace})

    def test_result_correlation_and_disclosure_policy(self):
        query = {"task": "retry", "budget_tokens": 2, "max_items": 1}
        result = _example()
        shape = Draft202012Validator(load_contract()["operations"]["taskContext"]["output"])
        shape.validate(result)
        self.assertEqual(validate_task_context_result(result, request=query), result)
        for mutate in (
            lambda r: r.update(task="wrong"),
            lambda r: r["items"].append(copy.deepcopy(r["items"][0])),
            lambda r: r["items"][0]["snippet"].update(text="012345678"),
            lambda r: r["items"][0]["snippet"].update(path="../elsewhere.py"),
            lambda r: r["budget"].update(snippet_chars=6),
            lambda r: r["snapshot"].pop("current_tree_digest"),
            lambda r: r.update(freshness="stale"),
            lambda r: r.update(ok=False, freshness="unknown", error="withheld"),
        ):
            bad = copy.deepcopy(result)
            mutate(bad)
            with self.assertRaises(ContextContractError):
                validate_task_context_result(bad, request=query)
        result.update(freshness="stale")
        self.assertFalse(shape.is_valid(result))
        result["snapshot"]["freshness"] = "stale"
        shape.validate(result)
        with self.assertRaises(ContextContractError):
            validate_task_context_result(result, request=query)
        self.assertEqual(validate_task_context_result(result, request={**query, "allow_stale": True}), result)
        for snapshot in ({"root": "checkout-B", "snapshot_root": "checkout-B"},
                         {"snapshot_root": "checkout-B"}, {"snapshot_root": None}):
            bad = copy.deepcopy(result)
            bad["snapshot"].update(snapshot)
            with self.assertRaisesRegex(ContextContractError, "mismatched repository"):
                validate_task_context_result(bad, request={**query, "allow_stale": True},
                                             repository_id="checkout-A")
        bad = copy.deepcopy(result)
        del bad["snapshot"]["snapshot_root"]
        self.assertFalse(shape.is_valid(bad))
        result["snapshot"]["root_mismatch"] = True
        with self.assertRaises(ContextContractError):
            validate_task_context_result(result, request={**query, "allow_stale": True})
        result.update(ok=False, items=[], error="withheld")
        del result["budget"]["snippet_chars"]
        shape.validate(result)
        self.assertEqual(validate_task_context_result(result, request=query), result)

    def test_binding_keeps_bearer_on_configured_numeric_loopback(self):
        for target in ("http://127.0.0.1", "https://localhost:8765", "https://0.0.0.0:9",
                       "https://x@127.0.0.1", "https://127.0.0.1/foo", " https://127.0.0.1", None):
            with self.subTest(target=target), self.assertRaises(ContextContractError):
                RepositoryContextClient(target, token="local-token", certificate_sha256="0" * 64,
                                        repository_id="checkout-A")

    def test_snippet_locators_agree_with_schema(self):
        query = {"task": "retry", "budget_tokens": 2}
        shape = Draft202012Validator(load_contract()["operations"]["taskContext"]["output"])
        for path in ("C:outside.py", r"src\..\..\outside.py", r"src\file.py",
                     "a/../outside.py", "/outside.py", "src/\0bad.py", "c:/outside.py",
                     "a/.git/config", ".GIT/config", "~/.ssh/id_rsa", "a/./b", "a//b", "a/",
                     "src/\nbad.py", "src/\x1b[0m.py"):
            with self.subTest(path=path):
                result = _example()
                result["items"][0]["snippet"]["path"] = path
                self.assertFalse(shape.is_valid(result))
                with self.assertRaises(ContextContractError):
                    validate_task_context_result(result, request=query)
        for path in ("", "src/file.py", "src/é.py"):
            result = _example()
            result["items"][0]["snippet"]["path"] = path
            shape.validate(result)
            validate_task_context_result(result, request=query)

    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(tempfile.TemporaryDirectory())
        cert, key, cls.pin = _tls_fixture(directory)
        cls.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.tls.load_cert_chain(cert, key)

    def test_wrong_provider_never_receives_grant(self):
        received = []

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    received.append(self.request.recv(4096))
                except ConnectionError:
                    received.append(b"")

        with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
            server.socket = self.tls.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            client = RepositoryContextClient(f"https://127.0.0.1:{server.server_address[1]}",
                                             token="secret", certificate_sha256="0" * 64,
                                             repository_id="checkout-A")
            with self.assertRaises(ContextTransportError) as error:
                client.task_context("retry")
            thread.join(timeout=2)
            self.assertEqual(error.exception.code, "provider_identity_mismatch")
            self.assertEqual(received, [b""])

    def test_http_status_and_response_charset(self):
        for status, content_type, code in (
            (302, "application/json", "unexpected_status"), (403, "application/json", "denied"),
            (404, "application/json", "not_found"), (503, "application/json", "unavailable"),
            (200, "application/json; charset=latin-1", "unexpected_content_type"),
            (200, "application/json; charset*=utf-8''utf-8", "unexpected_content_type"),
            (200, "application/json; charset=utf-8; charset=latin-1", "unexpected_content_type"),
        ):
            class Handler(http.server.BaseHTTPRequestHandler):
                def do_POST(self):
                    self.rfile.read(int(self.headers["Content-Length"]))
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Location", "http://127.0.0.1:1/")
                    self.end_headers()

                def log_message(self, *_):
                    pass

            with self.subTest(status=status), socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
                server.socket = self.tls.wrap_socket(server.socket, server_side=True)
                thread = threading.Thread(target=server.handle_request, daemon=True)
                thread.start()
                client = RepositoryContextClient(f"https://127.0.0.1:{server.server_address[1]}",
                                                 token="local-token", certificate_sha256=self.pin,
                                                 repository_id="checkout-A")
                try:
                    with self.assertRaises(ContextTransportError) as error:
                        client.task_context("retry")
                    self.assertEqual((error.exception.code, error.exception.status), (code, status))
                finally:
                    thread.join(timeout=2)

    def test_deadline_interrupts_trickling_headers_and_body(self):
        for phase in ("headers", "body"):
            with self.subTest(phase=phase):
                stop = threading.Event()

                class Handler(socketserver.StreamRequestHandler):
                    def handle(self, phase=phase, stop=stop):
                        while self.rfile.readline() not in (b"", b"\r\n"):
                            pass
                        self.request.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n")
                        if phase == "body":
                            self.request.sendall(b"Content-Type: application/json\r\n"
                                                 b"Content-Length: 1024\r\n\r\n")
                        for _ in range(80):
                            try:
                                self.request.sendall(b" ")
                            except OSError:
                                break
                            if stop.wait(0.03):
                                break

                with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
                    server.socket = self.tls.wrap_socket(server.socket, server_side=True)
                    thread = threading.Thread(target=server.handle_request, daemon=True)
                    thread.start()
                    try:
                        client = RepositoryContextClient(f"https://127.0.0.1:{server.server_address[1]}",
                                                         token="local-token", timeout=0.3,
                                                         certificate_sha256=self.pin, repository_id="checkout-A")
                        start = time.monotonic()
                        with self.assertRaises(ContextTransportError) as error:
                            client.task_context("retry")
                        self.assertEqual(error.exception.code, "deadline_exceeded")
                        self.assertLess(time.monotonic() - start, 1.5)
                    finally:
                        stop.set()
                        thread.join(timeout=2)

    def test_ipv6_default_port_is_passed_separately(self):
        client = RepositoryContextClient("https://[::1]", token="local-token",
                                         certificate_sha256=self.pin, repository_id="checkout-A")
        with patch("ozma_sdk.repository_context.http.client.HTTPConnection") as connection:
            connection.return_value.connect.side_effect = OSError
            with self.assertRaises(ContextTransportError):
                client.task_context("retry")
        connection.assert_called_once_with("::1", 443, timeout=5.0)


@unittest.skipUnless(os.environ.get("OZAGIA_PYTHON"), "set OZAGIA_PYTHON to a separate Ozagia interpreter")
class OzagiaProviderTests(unittest.TestCase):
    def test_installed_sdk_client_against_real_ozagia(self):
        self.assertIsNone(find_spec("ozagia"), "run the consumer in an SDK-only environment")
        executable = str(Path(os.environ["OZAGIA_PYTHON"]).absolute())
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OZAGIA_", "PYTHON"))}
        token = "sdk-conformance-loopback-token"
        env["OZAGIA_ENGINE_TOKEN"] = token
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as stderr:
            cert, key, pin = _tls_fixture(directory)
            root = Path(directory) / "repository"
            root.mkdir()
            source = root / "retry.py"
            source.write_text("def sdk_retry_marker():\n    return 'COMMITTED'\n", encoding="utf-8")
            def run(*args):
                return subprocess.run(args, cwd=root, env=env, check=True,
                                      capture_output=True, timeout=30)

            run("git", "init", "-q")
            run("git", "add", "retry.py")
            run("git", "-c", "user.name=Conformance", "-c", "user.email=sdk@example.test",
                "commit", "-qm", "fixture")
            source.write_text("def sdk_retry_marker():\n    return 'FIRST'\n", encoding="utf-8")
            run(executable, "-m", "ozagia.cli", "index", "--root", str(root))
            snapshot = root / ".ozagia" / "graph.json"
            graph_before = snapshot.read_bytes()
            # Enable TLS on the actual provider listener without introducing a
            # second bare-HTTP port or a test-side response transformation.
            serve = """
import json, ssl, sys
from ozagia.engine_http import create_server
root, cert, key = sys.argv[1:]
with create_server(root, host="127.0.0.1", port=0) as server:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(json.dumps({"port": server.port}), flush=True)
    server.serve_forever()
"""
            with subprocess.Popen(
                [executable, "-c", serve, str(root), str(cert), str(key)],
                cwd=root, env=env, stdout=subprocess.PIPE, stderr=stderr,
            ) as server:
                try:
                    try:
                        ready = _read_ready(server.stdout)
                    except (AssertionError, ValueError) as error:
                        stderr.seek(0)
                        self.fail(f"{error}: {stderr.read(4096).decode(errors='replace')}")
                    origin = f"https://127.0.0.1:{ready['port']}"
                    wrong = RepositoryContextClient(origin, token="wrong-token",
                                                    certificate_sha256=pin, repository_id=str(root.resolve()))
                    with self.assertRaises(ContextTransportError) as error:
                        wrong.task_context("sdk_retry_marker")
                    self.assertEqual((error.exception.code, error.exception.status), ("denied", 401))
                    client = RepositoryContextClient(origin, token=token, certificate_sha256=pin,
                                                     repository_id=str(root.resolve()))
                    current = client.task_context("sdk_retry_marker", budget_tokens=120, max_items=1)
                    self.assertTrue(current["ok"], current)
                    self.assertEqual(current["freshness"], "current")
                    self.assertEqual(current["snapshot"]["head"], current["snapshot"]["snapshot_head"])
                    self.assertTrue(current["snapshot"]["current_tree_digest"])
                    operation = load_contract()["operations"]["taskContext"]
                    Draft202012Validator(operation["output"]).validate(current)
                    self.assertEqual(len(current["items"]), 1)
                    snippet = current["items"][0]["snippet"]
                    self.assertEqual(snippet["path"], "retry.py")
                    self.assertIn("FIRST", snippet["text"])
                    source.write_text("def sdk_retry_marker():\n    return 'EDITED'\n", encoding="utf-8")
                    withheld = client.task_context("sdk_retry_marker")
                    self.assertEqual((withheld["ok"], withheld["freshness"], withheld["items"]),
                                     (False, "stale", []))
                    opted_in = client.task_context("sdk_retry_marker", allow_stale=True)
                    self.assertEqual((opted_in["ok"], opted_in["freshness"]), (True, "stale"))
                    self.assertEqual(snapshot.read_bytes(), graph_before)
                    self.assertIn("EDITED", source.read_text(encoding="utf-8"))
                finally:
                    if server.poll() is None:
                        server.terminate()
                    try:
                        server.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.communicate()
