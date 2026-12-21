"""Qualify native browser apps against a supplied ozma-delivery binary."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from urllib.parse import urlsplit

from ozma_sdk.delivery import Host, init, bundle, admit
import check_draw_browser
import check_office_browser

ROOT = Path(__file__).resolve().parents[1]


def qualify(binary):
    binary = Path(binary)
    if not binary.is_absolute():
        raise ValueError("ozma-delivery binary path must be absolute")

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "host"
        init(root, 10)
        for name, apps, capabilities in (
            (
                "office",
                ["writer", "sheets", "slides", "canvas"],
                ["writer", "sheets", "slides", "canvas"],
            ),
            ("draw", ["draw"], ["draw"]),
        ):
            image = Path(temporary) / f"{name}-image"
            info = bundle(
                image, json.loads((ROOT / f"examples/delivery/{name}.json").read_text())
            )
            admit(root, image, info["pin"], apps, ["alice"], capabilities=capabilities)

        # Initialize/check the host schema, but let the supplied native binary serve it.
        with Host(root, 0):
            pass
        process = subprocess.Popen(
            [str(binary), str(root), "0"],
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            line = process.stdout.readline()
            if not line:
                raise RuntimeError(
                    "native delivery server exited without its startup URL"
                )
            try:
                startup = json.loads(line)
                url = startup["url"] if isinstance(startup, dict) else startup
                port = urlsplit(url).port
            except (ValueError, TypeError, KeyError) as exc:
                raise RuntimeError(
                    "native delivery server returned an invalid startup URL"
                ) from exc
            if not port:
                raise RuntimeError("native delivery server startup URL has no port")
            host = SimpleNamespace(root=root, server_port=port)
            check_office_browser.check(host)
            check_draw_browser.check(host)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            if process.stdout:
                process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="absolute path to ozma-delivery")
    args = parser.parse_args()
    qualify(args.binary)


if __name__ == "__main__":
    main()
