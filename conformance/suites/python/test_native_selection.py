import json
import subprocess

from test_native_provider import (
    NativeServer,
    native_binary,
    native_issue,
    operator_file,
    prepare,
)


def test_native_provider_selection(tmp_path):
    _, pin = prepare(tmp_path)
    configs = []
    servers = []
    for name in ("first", "second"):
        path = tmp_path / f"{name}.sqlite"
        _, secret = native_issue(path, pin)
        server = NativeServer(path)
        servers.append(server.__enter__())
        configs.append(
            operator_file(tmp_path / f"{name}.json", server.origin, secret, pin)
        )
    try:
        result = subprocess.check_output(
            [
                native_binary(),
                "provider",
                "select",
                pin,
                "--capacity",
                "64",
                "--minimum",
                "1",
                *map(str, configs),
            ],
            text=True,
        )
        selected = json.loads(result)
        assert selected["path"] == str(configs[0])
        assert len(selected["installation"]) == 64
        assert selected["remaining"] == 64
    finally:
        for server in servers:
            server.__exit__(None, None, None)
