import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_history import History
from ozma_sdk.widget_sync import export
from ozma_sdk.widget_transport import pull


def test_authenticated_pull(tmp_path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "private.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    image = tmp_path / "peer.ozro"
    with DocumentStore(tmp_path / "source", "alice", "app") as source:
        source.save("doc", {"type": "document", "revision": 1, "paragraphs": []}, 0)
        pin = export(source, image, bases={"doc": None}, authorize=True)
    raw = image.read_bytes()

    class Peer(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer fixture":
                self.send_error(403)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with (
        HTTPServer(("127.0.0.1", 0), Peer) as server,
        DocumentStore(tmp_path / "local", "alice", "app") as local,
    ):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            url = f"https://127.0.0.1:{server.server_port}/transfer"
            history = History(local)
            opts = dict(
                token="fixture",
                pin=pin,
                expected_bases={"doc": {"version": 0, "hash": None}},
                authorize=lambda *_: True,
                conflict_dir=tmp_path / "private",
                cafile=cert,
                history=history,
            )
            with pytest.raises(ValueError):
                pull(local, url, **dict(opts, token="wrong"))
            with pytest.raises(PermissionError):
                pull(
                    local,
                    url,
                    **dict(
                        opts, authorize=lambda p, a, action, *_: action == "connect"
                    ),
                )
            assert local.load("doc") is None
            assert pull(local, url, **opts) == 1
            assert history.revision("doc", 1) == local.load("doc")
        finally:
            server.shutdown()
            worker.join()
