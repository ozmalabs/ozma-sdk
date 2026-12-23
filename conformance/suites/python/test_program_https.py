import http.server
import sqlite3
import ssl
import subprocess
import threading

import pytest
from ozma_sdk.program_https import https_exchange, make_post_handler
from ozma_sdk.program_settings import LayoutSettings
from ozma_sdk.program_sync import LayoutClient, LayoutSettingsService


def test_https_clients_stale_revoked_and_restart(tmp_path):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(cert),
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
    db = sqlite3.connect(":memory:", check_same_thread=False)
    sessions = {"alpha": "alice", "beta": "alice"}
    settings = LayoutSettings(
        db, lambda session: sessions.get(session), lambda _p, _a: True
    )
    service = LayoutSettingsService(settings)
    handler = make_post_handler(
        service,
        lambda headers: headers.get("Authorization", "").removeprefix("Bearer "),
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        url = f"https://127.0.0.1:{server.server_port}/settings"
        first = LayoutClient(https_exchange(url, "alpha", cafile=str(cert)))
        second = LayoutClient(https_exchange(url, "beta", cafile=str(cert)))
        assert first.refresh() == second.refresh() == {"layout": "native", "version": 0}
        assert first.choose("office") == {"layout": "office", "version": 1}
        with pytest.raises(ValueError, match="stale"):
            second.choose("docs")
        assert second.pending == "docs"
        assert second.resolve(keep_local=True) == {"layout": "docs", "version": 2}
        sessions.pop("alpha")
        with pytest.raises(PermissionError):
            first.refresh()
        restarted = LayoutClient(https_exchange(url, "beta", cafile=str(cert)))
        assert restarted.refresh() == {"layout": "docs", "version": 2}
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        db.close()
