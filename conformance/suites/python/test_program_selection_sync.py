import http.server
import sqlite3
import ssl
import subprocess
import threading

import pytest

from ozma_sdk.program_selection import SelectionStore
from ozma_sdk.program_selection_sync import (
    RemoteSelectionStore,
    SelectionSyncService,
    make_selection_post_handler,
)
from ozma_sdk.widget_intent import compile_tree


def records():
    return compile_tree(
        "sample.app",
        [
            dict(
                id="root",
                parent=None,
                role="window",
                label="Main",
                visible=True,
                enabled=True,
            ),
            dict(
                id="grid",
                parent="root",
                role="table",
                label="Grid",
                visible=True,
                enabled=True,
            ),
        ],
    )


def model(revision=1, secret="do not transmit"):
    return {
        "type": "table",
        "revision": revision,
        "columns": ["Name"],
        "rows": [[secret]],
    }


def test_two_tls_clients_stale_denied_and_revoked(tmp_path):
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
    active = {"alpha": "alice", "beta": "alice", "denied": "mallory"}
    data, current_model = records(), model()

    def authorize(principal, _action, _app, _key):
        return principal != "mallory" and principal in active.values()

    store = SelectionStore(db, lambda session: active.get(session), authorize)

    def trusted(session, app, revision, key_id):
        if session not in active or app != "sample.app" or key_id != "grid":
            raise PermissionError("selection access not authorized")
        return {"records": data, "model": current_model}

    handler = make_selection_post_handler(
        SelectionSyncService(store, trusted),
        lambda headers: headers.get("Authorization", "").removeprefix("Bearer "),
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        url = f"https://127.0.0.1:{server.server_port}/selection"
        first = RemoteSelectionStore.https(url, "alpha", cafile=str(cert))
        second = RemoteSelectionStore.https(url, "beta", cafile=str(cert))
        first.save(None, data, "grid", current_model, {"row": 0, "column": 0})
        assert second.load(None, data, "grid", current_model) == {"row": 0, "column": 0}
        from ozma_sdk.program_handoff import SelectionHandoff

        assert SelectionHandoff(
            second, None, data, "grid", current_model
        ).browser_options()["selections"]["grid"] == dict(row=0, column=0)
        with pytest.raises(ValueError, match="stale"):
            second.load(None, data, "grid", model(secret="different"))
        stale = model(revision=2)
        with pytest.raises(ValueError, match="stale"):
            first.load(None, data, "grid", stale)
        denied = RemoteSelectionStore.https(url, "denied", cafile=str(cert))
        with pytest.raises(PermissionError):
            denied.load(None, data, "grid", current_model)
        active.pop("alpha")
        with pytest.raises(PermissionError):
            first.load(None, data, "grid", current_model)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        db.close()
