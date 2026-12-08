"""Bindings for repository-context/draft-1 and its authenticated loopback mapping."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import threading
import time
from importlib.resources import files
from typing import Any
from urllib.parse import urlsplit

CONTEXT_PATH = "/v1/ozma/context"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024  # Local client admission limit, not a service claim.
DEFAULT_BUDGET_TOKENS = 1500
DEFAULT_MAX_ITEMS = 8
MAX_TASK_CHARS = 4096
# Unicode White_Space, explicitly shared with the JSON Schema pattern.
TASK_WHITESPACE = "\x09-\x0d\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
UNSAFE_PATH = re.compile(r"^[/~]|[:\\\x00-\x1f\x7f-\x9f]|(?:^|/)(?:\.{1,2}|[.]git)(?:/|\Z)|//|/\Z",
                         re.IGNORECASE | re.ASCII)


class ContextContractError(ValueError):
    """Invalid repository-context request or response."""


class ContextTransportError(RuntimeError):
    """Transport or service failure; an HTTP 200 refusal is instead a result."""

    def __init__(self, code: str, *, status: int | None = None):
        self.code = code
        self.status = status
        super().__init__(f"repository context: {code}" + (f" (HTTP {status})" if status else ""))


def load_contract() -> dict[str, Any]:
    """Load the canonical native service declaration from the installed package."""
    return json.loads(files("ozma_sdk").joinpath(
        "contracts", "repository-context-draft-1.json").read_text(encoding="utf-8"))


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContextContractError(f"{name} must be an object")
    return value


def _int(value: Any, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ContextContractError(f"{name} must be an integer in {low}..{high}")
    return value


def validate_task_context_request(value: Any) -> dict[str, Any]:
    """Validate the task and options, materializing the v1 defaults."""
    request = _object(value, "taskContext input")
    if set(request) - {"task", "budget_tokens", "max_items", "allow_stale"}:
        raise ContextContractError("taskContext input contains unknown fields")
    task = request.get("task")
    if (not isinstance(task, str) or len(task) > MAX_TASK_CHARS
            or not re.search(f"[^{TASK_WHITESPACE}]", task)):
        raise ContextContractError(f"task must be nonblank text of at most {MAX_TASK_CHARS} characters")
    try:
        task.encode("utf-8")
    except UnicodeEncodeError:
        raise ContextContractError("task is not valid UTF-8 text") from None
    allow_stale = request.get("allow_stale", False)
    if type(allow_stale) is not bool:
        raise ContextContractError("allow_stale must be a boolean")
    return {"task": task, "allow_stale": allow_stale,
            "budget_tokens": _int(request.get("budget_tokens", DEFAULT_BUDGET_TOKENS),
                                  1, 32000, "budget_tokens"),
            "max_items": _int(request.get("max_items", DEFAULT_MAX_ITEMS), 1, 100, "max_items")}


def _strings(obj: dict[str, Any], *names: str) -> None:
    if any(not isinstance(obj.get(name), str) for name in names):
        raise ContextContractError(f"expected string fields: {', '.join(names)}")


def validate_task_context_result(value: Any, *, request: Any, repository_id: str | None = None) -> dict[str, Any]:
    """Validate the v1 result and its freshness/budget relationship to the input."""
    query = validate_task_context_request(request)
    result = _object(value, "taskContext result")
    _int(result.get("version"), 1, 1, "version")
    ok = result.get("ok")
    _strings(result, "task", "freshness", "freshness_note")
    if type(ok) is not bool or result["task"] != query["task"]:
        raise ContextContractError("invalid result disposition or task mismatch")
    freshness = result["freshness"]
    snapshot = _object(result.get("snapshot"), "snapshot")
    if freshness not in ("current", "stale", "unknown") or snapshot.get("freshness") != (
            "fresh" if freshness == "current" else freshness):
        raise ContextContractError("invalid or inconsistent freshness")
    errors = snapshot.get("verification_errors")
    if not isinstance(errors, list) or any(not isinstance(error, str) for error in errors):
        raise ContextContractError("invalid verification_errors")
    for key in ("head", "snapshot_head", "current_tree_digest"):
        if snapshot.get(key) is not None and not isinstance(snapshot[key], str):
            raise ContextContractError(f"invalid snapshot {key}")
    if freshness == "current" and (errors or not snapshot.get("current_tree_digest")):
        raise ContextContractError("current results require a verified worktree observation")
    if "root_mismatch" in snapshot and type(snapshot["root_mismatch"]) is not bool:
        raise ContextContractError("invalid snapshot root_mismatch flag")
    budget = _object(result.get("budget"), "budget")
    tokens = query["budget_tokens"]
    char_limit = tokens * 4
    _int(budget.get("snippet_char_limit"), char_limit, char_limit, "snippet_char_limit")
    _int(budget.get("estimated_tokens_requested"), tokens, tokens, "estimated_tokens_requested")
    _strings(budget, "scope")
    items = result.get("items")
    if not isinstance(items, list) or len(items) > query["max_items"]:
        raise ContextContractError("invalid or oversized items")
    if not ok:
        _strings(result, "error")
        if items or freshness == "current" or not result["error"]:
            raise ContextContractError("invalid withheld result")
        if "snippet_chars" in budget:
            _int(budget["snippet_chars"], 0, 0, "snippet_chars")
        return result
    if (snapshot.get("root_mismatch") or not isinstance(snapshot.get("root"), str)
            or not snapshot["root"] or snapshot.get("snapshot_root") != snapshot["root"]
            or (repository_id is not None and snapshot["root"] != repository_id)):
        raise ContextContractError("result disclosed context from a mismatched repository")
    if "error" in result or (freshness != "current" and not query["allow_stale"]):
        raise ContextContractError("result disclosed degraded context without opt-in or included an error")
    used = 0
    for item in items:
        item = _object(item, "item")
        _strings(item, "why")
        node = _object(item.get("node"), "node")
        if type(node.get("id")) is not int or node["id"] < 0:
            raise ContextContractError("invalid node id")
        _strings(node, "type", "label")
        _object(item.get("attrs"), "attrs")
        _object(item.get("related"), "related")
        snippet = _object(item.get("snippet"), "snippet")
        _strings(snippet, "path", "lines", "text")
        path = snippet["path"]
        if UNSAFE_PATH.search(path):
            raise ContextContractError("snippet path must be repository-relative")
        length = len(snippet["text"])
        estimate = (length + 3) // 4
        _int(snippet.get("estimated_tokens"), estimate, estimate, "estimated_tokens")
        if type(snippet.get("truncated_by_provider")) is not bool:
            raise ContextContractError("invalid truncated_by_provider flag")
        used += length
    _int(budget.get("snippet_chars"), 0, char_limit, "snippet_chars")
    if budget["snippet_chars"] != used:
        raise ContextContractError("snippet budget does not match returned text")
    return result


def _unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContextContractError("duplicate JSON member in response")
        result[key] = value
    return result


def _non_json(_value: str) -> None:
    raise ContextContractError("non-JSON constant in response")


class RepositoryContextClient:
    """Independent local client: no Ozagia import, engine session or retries."""

    def __init__(self, origin: str, *, token: str, certificate_sha256: str,
                 repository_id: str, timeout: float = 5.0):
        if not isinstance(origin, str) or not origin or any(ord(char) <= 32 for char in origin):
            raise ContextContractError("origin must be a numeric loopback HTTPS origin")
        try:
            parsed = urlsplit(origin)
            address = ipaddress.ip_address(parsed.hostname or "")
            port = parsed.port
        except (TypeError, ValueError):
            raise ContextContractError("origin must be a numeric loopback HTTPS origin") from None
        if (parsed.scheme != "https" or not address.is_loopback or parsed.username is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment or port == 0):
            raise ContextContractError("origin must be a numeric loopback HTTPS origin")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
            raise ContextContractError("a nonempty visible-ASCII bearer token is required")
        if not isinstance(certificate_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", certificate_sha256):
            raise ContextContractError("a SHA-256 TLS certificate pin is required")
        if not isinstance(repository_id, str) or not repository_id:
            raise ContextContractError("a repository identity is required")
        if type(timeout) not in (int, float) or not 0 < timeout <= 120 or not math.isfinite(timeout):
            raise ContextContractError("timeout must be in (0, 120] seconds")
        self._host = str(address)
        # Passing an explicit port keeps HTTPConnection from parsing a bare
        # IPv6 address as a host with an embedded port.
        self._port = port if port is not None else http.client.HTTPS_PORT
        self._token = token
        self._certificate_sha256 = bytes.fromhex(certificate_sha256)
        self._repository_id = repository_id
        self._timeout = timeout

    def task_context(self, task: str, *, budget_tokens: int = DEFAULT_BUDGET_TOKENS,
                     max_items: int = DEFAULT_MAX_ITEMS, allow_stale: bool = False) -> dict[str, Any]:
        """Invoke native ``taskContext`` with one deadline for the HTTP exchange."""
        request = validate_task_context_request({"task": task, "budget_tokens": budget_tokens,
                                                 "max_items": max_items, "allow_stale": allow_stale})
        body = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        deadline = time.monotonic() + self._timeout
        connection = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        watchdog = None
        try:
            # Capture the socket before getresponse can detach it (e.g. for a
            # Connection: close reply). A socket timeout alone does not bound
            # a sequence of successful short reads inside http.client.
            connection.connect()
            assert connection.sock is not None
            # The out-of-band pin authenticates the leaf certificate before
            # sending any HTTP bytes; neither a system CA nor DNS is trusted.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            stream = context.wrap_socket(connection.sock, do_handshake_on_connect=False)
            connection.sock = stream
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ContextTransportError("deadline_exceeded")

            def interrupt() -> None:
                try:
                    socket.socket.shutdown(stream, socket.SHUT_RDWR)
                except OSError:
                    pass

            watchdog = threading.Timer(remaining, interrupt)
            watchdog.daemon = True
            watchdog.start()
            stream.do_handshake()
            certificate = stream.getpeercert(binary_form=True)
            if not certificate or not hmac.compare_digest(hashlib.sha256(certificate).digest(),
                                                          self._certificate_sha256):
                raise ContextTransportError("provider_identity_mismatch")
            if time.monotonic() >= deadline:
                raise ContextTransportError("deadline_exceeded")
            connection.request("POST", CONTEXT_PATH, body=body, headers={
                "Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
                "Accept": "application/json", "Connection": "close",
            })
            with connection.getresponse() as response:
                if time.monotonic() >= deadline:
                    raise ContextTransportError("deadline_exceeded")
                status = response.status
                if status != 200:
                    code = {400: "invalid_request", 401: "denied", 403: "denied", 404: "not_found"}.get(status)
                    if code is None:
                        code = "unavailable" if 500 <= status < 600 else "unexpected_status"
                    raise ContextTransportError(code, status=status)
                content_types = response.headers.get_all("Content-Type", [])
                charsets = [value for name, value in (response.headers.get_params() or [])
                            if name.lower() == "charset"]
                if (len(content_types) != 1 or response.headers.get_content_type() != "application/json"
                        or len(charsets) > 1 or any(not isinstance(value, str) or value.lower() != "utf-8"
                                                   for value in charsets)):
                    raise ContextTransportError("unexpected_content_type", status=status)
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except TimeoutError:
            raise ContextTransportError("deadline_exceeded") from None
        except (OSError, http.client.HTTPException):
            if time.monotonic() >= deadline:
                raise ContextTransportError("deadline_exceeded") from None
            raise ContextTransportError("transport_failed") from None
        finally:
            if watchdog is not None:
                watchdog.cancel()
            connection.close()
        if time.monotonic() >= deadline:
            raise ContextTransportError("deadline_exceeded")
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ContextTransportError("response_too_large", status=200)
        try:
            result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_members,
                                parse_constant=_non_json)
            # Reject escaped unpaired surrogates anywhere, including extensions.
            json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, RecursionError):
            raise ContextContractError("invalid JSON response") from None
        result = validate_task_context_result(result, request=request, repository_id=self._repository_id)
        if time.monotonic() >= deadline:
            raise ContextTransportError("deadline_exceeded")
        return result
