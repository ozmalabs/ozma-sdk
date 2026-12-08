import copy
import json
import os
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


def _example():
    return {
        "version": 1, "ok": True, "task": "retry", "freshness": "current",
        "freshness_note": "Point-in-time observation",
        "snapshot": {"freshness": "fresh", "verification_errors": [], "current_tree_digest": "observation"},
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
        result["snapshot"]["freshness"] = "stale"
        with self.assertRaises(ContextContractError):
            validate_task_context_result(result, request=query)
        self.assertEqual(validate_task_context_result(result, request={**query, "allow_stale": True}), result)
        result["snapshot"]["root_mismatch"] = True
        with self.assertRaises(ContextContractError):
            validate_task_context_result(result, request={**query, "allow_stale": True})
        result.update(ok=False, items=[], error="withheld")
        del result["budget"]["snippet_chars"]
        shape.validate(result)
        self.assertEqual(validate_task_context_result(result, request=query), result)

    def test_binding_keeps_bearer_on_configured_numeric_loopback(self):
        for target in ("https://127.0.0.1", "http://localhost:8765", "http://0.0.0.0:9",
                       "http://127.0.0.1@192.0.2.1", "http://127.0.0.1/foo", " http://127.0.0.1", None):
            with self.subTest(target=target), self.assertRaises(ContextContractError):
                RepositoryContextClient(target, token="local-token")

    def test_ipv6_default_port_is_passed_separately(self):
        client = RepositoryContextClient("http://[::1]", token="local-token")
        with patch("ozma_sdk.repository_context.http.client.HTTPConnection") as connection:
            connection.return_value.connect.side_effect = OSError
            with self.assertRaises(ContextTransportError):
                client.task_context("retry")
        connection.assert_called_once_with("::1", 80, timeout=5.0)

    def test_snippet_locators_agree_with_schema(self):
        query = {"task": "retry", "budget_tokens": 2}
        shape = Draft202012Validator(load_contract()["operations"]["taskContext"]["output"])
        for path in ("C:outside.py", r"src\..\..\outside.py", r"src\file.py",
                     "a/../outside.py", "/outside.py", "src/\0bad.py", "c:/outside.py"):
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
                    thread = threading.Thread(target=server.handle_request, daemon=True)
                    thread.start()
                    try:
                        client = RepositoryContextClient(f"http://127.0.0.1:{server.server_address[1]}",
                                                         token="local-token", timeout=0.3)
                        start = time.monotonic()
                        with self.assertRaises(ContextTransportError) as error:
                            client.task_context("retry")
                        self.assertEqual(error.exception.code, "deadline_exceeded")
                        self.assertLess(time.monotonic() - start, 1.5)
                    finally:
                        stop.set()
                        thread.join(timeout=2)


@unittest.skipUnless(os.environ.get("OZAGIA_PYTHON"), "set OZAGIA_PYTHON to a separate Ozagia interpreter")
class OzagiaProviderTests(unittest.TestCase):
    def test_installed_sdk_client_against_real_ozagia(self):
        self.assertIsNone(find_spec("ozagia"), "run the consumer in an SDK-only environment")
        executable = str(Path(os.environ["OZAGIA_PYTHON"]).absolute())
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OZAGIA_", "PYTHON"))}
        token = "sdk-conformance-loopback-token"
        env["OZAGIA_ENGINE_TOKEN"] = token
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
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
            with subprocess.Popen(
                [executable, "-m", "ozagia.cli", "engine", "serve", "--root", str(root),
                 "--port", "0", "--ready-json"], cwd=root, env=env, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            ) as server:
                try:
                    self.assertTrue(select.select([server.stdout], [], [], 20)[0], "provider readiness timeout")
                    line = server.stdout.readline()
                    if not line:
                        self.fail(f"provider did not start: {server.communicate(timeout=5)[1]}")
                    ready = json.loads(line)
                    self.assertEqual(ready["event"], "ready")
                    origin = f"http://127.0.0.1:{ready['port']}"
                    wrong = RepositoryContextClient(origin, token="wrong-token")
                    with self.assertRaises(ContextTransportError) as error:
                        wrong.task_context("sdk_retry_marker")
                    self.assertEqual((error.exception.code, error.exception.status), ("denied", 401))
                    client = RepositoryContextClient(origin, token=token)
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
