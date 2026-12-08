import copy
import hashlib
import http.client
import http.server
import json
import os
import select
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager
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
    @contextmanager
    def _serve(self, cli, root, env, cert, key, pin, *approvals):
        command = [*cli, "engine", "serve", "--root", str(root), "--host", "127.0.0.1",
                   "--port", "0", "--ready-json", "--tls-cert", str(cert), "--tls-key", str(key)]
        for approval in approvals:
            command.extend(["--context-approve", approval])

        with tempfile.TemporaryFile() as stderr, subprocess.Popen(
            command, cwd=root, env=env, stdout=subprocess.PIPE, stderr=stderr,
        ) as server:
            try:
                try:
                    ready = _read_ready(server.stdout)
                except (AssertionError, ValueError) as error:
                    stderr.seek(0)
                    self.fail(f"{error}: {stderr.read(4096).decode(errors='replace')}")
                self.assertEqual(ready["schema"], "ozagia.engine.readiness/1")
                self.assertEqual(ready["event"], "ready")
                self.assertEqual(ready["protocol"], "repository-context/draft-1")
                self.assertEqual(ready["pid"], server.pid)
                self.assertEqual(ready["host"], "127.0.0.1")
                self.assertGreater(ready["port"], 0)
                self.assertEqual(ready["origin"], f"https://127.0.0.1:{ready['port']}")
                self.assertEqual(ready["certificate_sha256"], pin)
                self.assertEqual(ready["repository_id"], str(root))
                yield ready
            finally:
                if server.poll() is None:
                    server.terminate()
                try:
                    server.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.communicate()
            stderr.seek(0)
            self.assertEqual(server.returncode, 0, stderr.read(4096).decode(errors="replace"))

    @staticmethod
    def _repository_state(root):
        return {
            path.relative_to(root): (path.stat().st_mode, path.stat().st_mtime_ns,
                                     path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")
        }

    def test_installed_sdk_client_against_real_ozagia(self):
        self.assertIsNone(find_spec("ozagia"), "run the consumer in an SDK-only environment")
        executable = str(Path(os.environ["OZAGIA_PYTHON"]).absolute())
        cli = [executable, "-I", "-m", "ozagia"]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OZAGIA_", "PYTHON"))}
        token = "sdk-conformance-loopback-token"
        env["OZAGIA_ENGINE_TOKEN"] = token
        task = "sdk_retry_marker"
        operation = load_contract()["operations"]["taskContext"]
        schema = Draft202012Validator(operation["output"])
        with tempfile.TemporaryDirectory() as directory:
            cert, key, pin = _tls_fixture(directory)
            root = Path(directory).resolve() / "repository"
            root.mkdir()
            source = root / "retry.py"
            private = root / "private.py"
            source.write_bytes(b"def sdk_retry_marker():\n    return 'COMMITTED'\n")
            private.write_bytes(b"def sdk_retry_marker():\n    return 'UNAPPROVED'\n")

            def run(*args):
                return subprocess.run(args, cwd=root, env=env, check=True,
                                      capture_output=True, timeout=30)

            run(executable, "-I", "-c", "import importlib.util; "
                "assert importlib.util.find_spec('ozma_sdk') is None, 'use an Ozagia-only environment'")
            run("git", "init", "-q")
            run("git", "add", "retry.py", "private.py")
            run("git", "-c", "user.name=Conformance", "-c", "user.email=sdk@example.test",
                "commit", "-qm", "fixture")
            approved_bytes = "def sdk_retry_marker():\n    return 'APPROVED café'\n".encode("utf-8")
            source.write_bytes(approved_bytes)
            run(*cli, "index", "--root", str(root))
            before = self._repository_state(root)

            with self._serve(cli, root, env, cert, key, pin) as ready:
                client = RepositoryContextClient(ready["origin"], token=token,
                                                 certificate_sha256=pin, repository_id=str(root))
                unapproved = client.task_context(task)
                schema.validate(unapproved)
                self.assertEqual((unapproved["ok"], unapproved["freshness"], unapproved["items"]),
                                 (True, "current", []))
            self.assertEqual(self._repository_state(root), before)

            approval = f"retry.py={hashlib.sha256(approved_bytes).hexdigest()}"
            with self._serve(cli, root, env, cert, key, pin, approval) as ready:
                for supplied_token, supplied_pin, expected in (
                    ("wrong-token", pin, ("denied", 401)),
                    (token, "0" * 64, ("provider_identity_mismatch", None)),
                ):
                    with self.subTest(transport_error=expected[0]):
                        invalid = RepositoryContextClient(ready["origin"], token=supplied_token,
                                                          certificate_sha256=supplied_pin,
                                                          repository_id=str(root))
                        with self.assertRaises(ContextTransportError) as error:
                            invalid.task_context(task)
                        self.assertEqual((error.exception.code, error.exception.status), expected)

                # Send one request the SDK would reject locally to check the wire error.
                tls = ssl.create_default_context(cafile=str(cert))
                tls.check_hostname = False  # The fixture's self-signed cert is the only trusted cert.
                with closing(http.client.HTTPSConnection(ready["host"], ready["port"],
                                                          context=tls, timeout=5)) as connection:
                    connection.request("POST", "/v1/ozma/context", '{"task":"retry", "session":"legacy"}',
                                       {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                    with connection.getresponse() as response:
                        self.assertEqual(response.status, 400)
                        rejected = json.load(response)
                        self.assertEqual((rejected["ok"], rejected["protocol"], rejected["error"]["code"]),
                                         (False, ready["protocol"], "invalid_request"))
                        self.assertNotIn("items", rejected)

                client = RepositoryContextClient(ready["origin"], token=token,
                                                 certificate_sha256=pin, repository_id=str(root))
                current = client.task_context(task, budget_tokens=120, max_items=2)
                schema.validate(current)
                self.assertEqual((current["ok"], current["freshness"]), (True, "current"))
                wrong_repository = RepositoryContextClient(
                    ready["origin"], token=token, certificate_sha256=pin,
                    repository_id=str(root.parent / "different-repository"),
                )
                with self.assertRaisesRegex(ContextContractError, "mismatched repository"):
                    wrong_repository.task_context(task)
                self.assertEqual(current["snapshot"]["head"], current["snapshot"]["snapshot_head"])
                self.assertTrue(current["snapshot"]["current_tree_digest"])
                self.assertEqual(len(current["items"]), 1)
                snippet = current["items"][0]["snippet"]
                self.assertEqual(snippet["path"], "retry.py")
                self.assertEqual(snippet["text"], approved_bytes.decode("utf-8").rstrip("\n"))
                self.assertNotIn("UNAPPROVED", json.dumps(current))
                self.assertEqual(self._repository_state(root), before)

                private.write_bytes(b"def sdk_retry_marker():\n    return 'UNAPPROVED_EDIT'\n")
                stale = self._repository_state(root)
                withheld = client.task_context(task)
                schema.validate(withheld)
                self.assertEqual((withheld["ok"], withheld["freshness"], withheld["items"]),
                                 (False, "stale", []))
                self.assertTrue(withheld["error"])
                self.assertNotIn("APPROVED", json.dumps(withheld))
                opted_in = client.task_context(task, allow_stale=True)
                schema.validate(opted_in)
                self.assertEqual((opted_in["ok"], opted_in["freshness"]), (True, "stale"))
                self.assertEqual([item["snippet"] for item in opted_in["items"]], [snippet])
                self.assertNotIn("UNAPPROVED", json.dumps(opted_in))
                self.assertEqual(self._repository_state(root), stale)

                # Same decoded lines, different on-disk bytes: the approval must no longer match.
                source.write_bytes(approved_bytes.replace(b"\n", b"\r\n"))
                edited = self._repository_state(root)
                opted_in = client.task_context(task, allow_stale=True)
                schema.validate(opted_in)
                self.assertEqual((opted_in["ok"], opted_in["freshness"], opted_in["items"]),
                                 (True, "stale", []))
                self.assertNotIn("APPROVED", json.dumps(opted_in))
            self.assertEqual(self._repository_state(root), edited)
