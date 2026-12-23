"""Verified HTTPS transport and host adapter for layout settings."""

import http.client
import json
import ssl
import threading
from urllib.parse import urlsplit

MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 64 * 1024


def https_exchange(url, token, *, cafile=None, timeout=10, selection=False):
    """Return a LayoutClient-compatible exchange callable for a bearer session."""
    peer = urlsplit(url)
    if (
        peer.scheme != "https"
        or not peer.hostname
        or peer.username is not None
        or peer.password is not None
        or peer.query
        or peer.fragment
        or not peer.path.startswith("/")
        or peer.path.startswith("//")
    ):
        raise ValueError("absolute HTTPS endpoint required")
    if (
        type(token) is not str
        or not token
        or len(token) > 4096
        or not token.isascii()
        or not token.isprintable()
        or " " in token
    ):
        raise ValueError("invalid credential")
    if type(timeout) not in (int, float) or not 0 < timeout <= 60:
        raise ValueError("positive timeout required")
    context = ssl.create_default_context(cafile=cafile)

    def exchange(request):
        if type(request) is not dict:
            raise ValueError("invalid settings request")
        body = json.dumps(
            request, ensure_ascii=True, separators=(",", ":"), allow_nan=False
        ).encode("ascii")
        if not 0 < len(body) <= MAX_REQUEST_BYTES:
            raise ValueError("invalid settings request size")
        conn = http.client.HTTPSConnection(
            peer.hostname, peer.port, context=context, timeout=timeout
        )
        try:
            conn.request(
                "POST",
                peer.path or "/",
                body,
                {
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            with conn.getresponse() as response:
                if response.status == 409:
                    raise ValueError("stale settings version")
                if response.status == 400:
                    raise ValueError("invalid settings request")
                if response.status == 403:
                    raise PermissionError("settings exchange denied")
                if (
                    response.status != 200
                    or response.getheader("Transfer-Encoding")
                    or response.getheader("Content-Encoding")
                    or response.length is None
                    or not 0 < response.length <= MAX_RESPONSE_BYTES
                ):
                    raise ValueError("invalid settings response")
                declared = response.length
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if declared > MAX_RESPONSE_BYTES or len(raw) != declared:
                    raise ValueError("invalid settings response length")
        finally:
            conn.close()
        try:
            result = json.loads(
                raw.decode("utf-8"),
                parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            raise ValueError("invalid settings response JSON") from error
        if selection:
            if type(result) != dict or set(result) != {"selection"}:
                raise ValueError("invalid selection response")
            return result
        if (
            type(result) is not dict
            or set(result) != {"layout", "version"}
            or type(result["layout"]) is not str
            or type(result["version"]) is not int
        ):
            raise ValueError("invalid settings response")
        return result

    return exchange


def make_post_handler(service, resolve_session, *, path="/settings"):
    """Build a BaseHTTPRequestHandler class for use inside an authenticated TLS host.

    The host-provided resolver is trusted to validate/resolve its credentials and
    returns the session passed to ``service.handle``; this adapter never logs them.
    """
    if not callable(resolve_session) or not callable(getattr(service, "handle", None)):
        raise TypeError("service and session resolver are required")
    from http.server import BaseHTTPRequestHandler

    lock = threading.Lock()

    class LayoutSettingsHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != path:
                self.send_error(404)
                return
            if len(self.headers.get_all("Authorization", [])) != 1:
                self.send_error(403)
                return
            if len(self.headers.get_all("Content-Length", [])) != 1:
                self.send_error(400)
                return
            self.connection.settimeout(10)
            if self.headers.get("Transfer-Encoding") or self.headers.get(
                "Content-Encoding"
            ):
                self.send_error(400)
                return
            length = self.headers.get("Content-Length")
            if (
                length is None
                or len(length) > 6
                or not length.isascii()
                or not length.isdecimal()
            ):
                self.send_error(400)
                return
            size = int(length)
            if (
                not 0 < size <= MAX_REQUEST_BYTES
                or self.headers.get_content_type() != "application/json"
            ):
                self.send_error(400)
                return
            try:
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("invalid request length")
                request = json.loads(
                    raw.decode("utf-8"),
                    parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
                )
                session = resolve_session(self.headers)
                with lock:
                    result = service.handle(session, request)
                payload = json.dumps(
                    result, ensure_ascii=True, separators=(",", ":"), allow_nan=False
                ).encode("ascii")
                if len(payload) > MAX_RESPONSE_BYTES:
                    raise ValueError("response too large")
            except PermissionError:
                self.send_error(403)
                return
            except (ValueError, TypeError, RecursionError) as exc:
                self.send_error(409 if str(exc) == "stale settings version" else 400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            # The base logger includes request headers only indirectly today; avoid
            # emitting any host-authentication details if its format changes.
            return

    return LayoutSettingsHandler
