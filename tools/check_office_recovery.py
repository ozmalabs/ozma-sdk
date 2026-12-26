"""Exercise Office device recovery with a disposable persistent Chromium profile."""

import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright
from ozma_sdk.delivery import Host, admit, bundle, init


def check(pw, root, url):
    profile = root.parent / "profile"
    passwords = json.loads((root / "accounts.json").read_text())

    def launch(user="alice"):
        ctx = pw.chromium.launch_persistent_context(
            profile,
            executable_path=os.getenv("OZMA_CHROMIUM"),
            http_credentials={
                "origin": url.rsplit("/", 1)[0],
                "username": user,
                "password": passwords[user],
            },
        )
        # Attach the credential handler before the first navigation, including
        # when Chromium restores a persistent profile with an active worker.
        startup = ctx.pages[0]
        p = ctx.new_page()
        startup.close()
        p.set_default_timeout(7000)
        p.on("dialog", lambda dialog: dialog.accept())
        try:
            response = p.goto(url)
        except Error as exc:
            # Chromium occasionally fails the worker's reauthentication redirect
            # before delivering a Basic challenge. Confirm the same owner first;
            # never repeat an edit or retry a rejected account.
            if "net::ERR_INVALID_AUTH_CREDENTIALS" not in str(exc):
                raise
            plan = ctx.request.get(url.rsplit("/", 1)[0] + "/plan", max_redirects=0, timeout=7000)
            if not plan.ok or plan.json()["principal"] != user:
                raise
            response = p.goto(url + "?reauth=1")
        assert response.ok, (response.status, p.locator("body").inner_text()[:120])
        expect(p).to_have_url(url)
        assert p.evaluate("async()=> (await (await fetch('/plan')).json()).principal") == user
        p.locator(".oz-sidebar").get_by_text("Writer", exact=True).click()
        expect(p.locator(".oz-paper")).to_be_visible()
        return ctx, p

    ctx, p = launch()
    p.locator(".oz-actions summary").click()
    p.get_by_text("Keep offline", exact=True).click()
    expect(p.locator(".oz-actions button").first).to_have_text("Remove device copy")
    p.wait_for_function("!!navigator.serviceWorker.controller")
    ctx.set_offline(True)
    p.locator(".oz-paper").fill("unsent first")
    expect(p.locator(".oz-office-status")).to_contain_text("Saved on this device")
    p.reload()
    expect(p.locator(".oz-paper")).to_contain_text("unsent first")
    p.locator(".oz-paper").fill("unsent second")
    expect(p.locator(".oz-office-status")).to_contain_text("Saved on this device")
    ctx.close()

    ctx, p = launch("bob")
    expect(p.locator(".oz-paper")).to_have_text("")
    expect(p.locator(".oz-office-status")).to_have_text("Saved")
    assert (
        p.evaluate("async()=> (await (await fetch('/state/writer')).json()).version")
        == 0
    )
    ctx.close()

    ctx, p = launch()
    expect(p.locator(".oz-paper")).to_contain_text("unsent second")
    expect(p.locator(".oz-office-status")).to_have_text("Saved")

    def state():
        return p.evaluate("async()=>await (await fetch('/state/writer')).json()")

    assert "unsent second" in state()["value"] and state()["version"] == 1
    ctx.set_offline(True)
    p.locator(".oz-paper").fill("conflicting draft")
    expect(p.locator(".oz-office-status")).to_contain_text("Saved on this device")
    ctx.close()
    # Advance the owner revision while the device is disconnected.
    import sqlite3

    with sqlite3.connect(root / "host.sqlite") as db:
        db.execute(
            "UPDATE state SET version=version+1,value=? WHERE app='writer' AND name='alice'",
            (
                json.dumps(
                    {"files": [{"name": "Remote", "data": {"text": "remote version"}}]}
                ),
            ),
        )
    ctx, p = launch()
    expect(p.locator(".oz-office-status")).to_contain_text("Conflict")
    expect(p.locator(".oz-paper")).to_contain_text("conflicting draft")
    assert "remote version" in state()["value"] and state()["version"] == 2
    p.get_by_text("Discard all changes…", exact=True).click()
    p.get_by_role("dialog").get_by_text("Replace with server version", exact=True).click()
    expect(p.locator(".oz-paper")).to_contain_text("remote version")
    p.locator(".oz-actions summary").click()
    p.get_by_text("Remove device copy", exact=True).click()
    expect(p.get_by_text("Keep offline", exact=True)).to_be_attached()
    assert p.evaluate('localStorage.getItem("ozma-office-last")') is None
    ctx.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "host"
        init(root, 10)
        with Host(root, 0):
            pass
        image = root.parent / "office"
        apps = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/delivery/office.json"
            ).read_text()
        )
        pin = bundle(image, apps)["pin"]
        admit(root, image, pin, ["writer"], ["alice", "bob"], capabilities=["writer"])
        with subprocess.Popen(
            [os.environ["OZMA_NATIVE_DELIVERY"], root, "0"], stdout=subprocess.PIPE
        ) as proc:
            try:
                port = urlsplit(json.loads(proc.stdout.readline())["url"]).port
                check(pw, root, f"http://127.0.0.1:{port}/login")
            finally:
                proc.terminate()
