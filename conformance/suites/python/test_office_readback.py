"""Exercise recovery against a recording in-memory owner; no accounts needed."""

import json
import os
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from ozma_sdk.delivery import DDL, Host
from ozma_sdk.delivery_intent import records

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.skipif(not os.getenv("OZMA_CHROMIUM"), reason="set OZMA_CHROMIUM")
def test_offline_collection_recovery(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    source = next(
        app for app in json.loads((ROOT / "examples/delivery/office.json").read_text())
        if app["id"] == "writer"
    )
    app = {**source, **records(source)}
    plan = dict(app=app, principal="fixture", revision=app["application"]["revision"],
                apps=[source], pin="a" * 64)
    value = json.dumps({"files": [
        {"name": name, "data": {"runs": [{"text": text}]}}
        for name, text in [("Alpha", "Local A"), ("Beta", "Local B")]
    ]}, separators=(",", ":"))
    with sqlite3.connect(tmp_path / "host.sqlite") as db:
        db.executescript(DDL)
    with Host(tmp_path, 0) as host, pw.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"])
        for scenario in ("committed", "conflict", "uncommitted", "denied"):
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(4000)
            url = f"http://127.0.0.1:{host.server_port}/"
            trace = []
            deny_replacement = False
            stale = False

            def serve(route):
                request = route.request
                path = urlsplit(request.url).path
                if path == "/seed":
                    return route.fulfill(body="<!doctype html>", content_type="text/html")
                if path == "/":
                    return route.fulfill(body=host.shell, content_type="text/html")
                if path in host.assets:
                    body, mime = host.assets[path]
                    return route.fulfill(body=body, content_type=mime)
                if offline:
                    return route.abort()
                if path == "/plan":
                    return route.fulfill(json=plan)
                if path != "/state/writer":
                    return route.abort()
                trace.append(request.method)
                if request.method == "PUT":
                    assert request.post_data_json["version"] == 1
                    assert request.post_data_json["value"] == value
                    return route.fulfill(json={"version": 2, "value": value})
                if scenario == "denied" or deny_replacement:
                    return route.fulfill(status=403, json={"error": "denied"})
                if stale:
                    return route.fulfill(json={"version": 1, "value": value.replace("Local", "Old")})
                return route.fulfill(json={
                    "version": 1 if scenario == "uncommitted" else 2,
                    "value": value if scenario == "committed" else value.replace("Local", "Other"),
                })

            page.route("**/*", serve)
            # Simulate a lost legacy pointer after a committed IndexedDB write.
            offline = True
            page.goto(url + "seed")
            page.add_script_tag(path=ROOT / "python/ozma_sdk/delivery_assets/offline.js")
            page.evaluate('''async ([plan, value]) => {
                const cache = ozmaOffline.collection(plan);
                await cache.write(1, value, true, false);
                localStorage.removeItem('ozma-office-last');
            }''', [plan, value])
            context.set_offline(True)
            page.goto(url)
            pw.expect(page.locator(".oz-paper")).to_have_text("Local A")
            page.get_by_label("Switch document").select_option(label="Beta")
            pw.expect(page.locator(".oz-paper")).to_have_text("Local B")
            assert not trace
            offline = False
            context.set_offline(False)
            status = page.locator(".oz-office-status")
            if scenario == "conflict":
                pw.expect(status).to_contain_text("Conflict")
            elif scenario == "denied":
                pw.expect(status).to_contain_text("waiting to sync")
            else:
                pw.expect(status).to_have_text("Saved")
            assert trace == (["GET", "PUT"] if scenario == "uncommitted" else ["GET"])
            pw.expect(page.locator(".oz-paper")).to_have_text("Local B")
            if scenario == "conflict":
                paper = page.locator(".oz-paper")
                discard = page.get_by_role("button", name="Discard all changes…")
                dialog = page.get_by_role("dialog")
                replace = dialog.get_by_text("Replace with server version")
                discard.click()
                pw.expect(dialog.get_by_text("Cancel")).to_be_focused()
                pw.expect(dialog.locator("li")).to_have_text(["Alpha", "Beta"])
                with page.expect_download() as download:
                    dialog.get_by_text("Download unsaved documents").click()
                assert download.value.path().read_text() == value
                page.keyboard.press("Escape")
                pw.expect(discard).to_be_focused()
                assert trace == ["GET"]
                deny_replacement = True
                discard.click()
                replace.click()
                pw.expect(dialog).to_contain_text("Could not safely")
                dialog.get_by_text("Cancel").click()
                pw.expect(paper).to_have_text("Local B")
                assert page.evaluate("ozmaOffline.lastCollection()") == plan
                offline = True
                context.set_offline(True)
                page.reload()
                pw.expect(paper).to_have_text("Local A")
                page.get_by_label("Switch document").select_option(label="Beta")
                pw.expect(paper).to_have_text("Local B")
                offline = deny_replacement = False
                stale = True
                context.set_offline(False)
                discard.click()
                replace.click()
                pw.expect(dialog).to_contain_text("Could not safely")
                with page.expect_download() as download:
                    dialog.get_by_text("Download unsaved documents").click()
                assert download.value.path().read_text() == value
                dialog.get_by_text("Cancel").click()
                pw.expect(paper).to_have_text("Local B")
                row = page.evaluate("plan => ozmaOffline.collection(plan).open()", plan)
                assert row["dirty"] and row["conflict"] and row["value"] == value
                assert row["version"] == 1 and row["observedVersion"] == 2
                assert trace == ["GET"] * 3
                stale = False
                discard.click()
                replace.click()
                pw.expect(paper).to_have_text("Other A")
                page.get_by_label("Switch document").select_option(label="Beta")
                pw.expect(paper).to_have_text("Other B")
                assert trace == ["GET"] * 5
                row = page.evaluate("plan => ozmaOffline.collection(plan).open()", plan)
                assert row["value"] == value.replace("Local", "Other")
                assert not row["dirty"] and row["version"] == 2
                assert page.evaluate("ozmaOffline.lastCollection()") == plan
                # A newer read in a peer must fence an older replacement even
                # when neither tab changed the document generation yet.
                result = page.evaluate('''async plan => {
                    const first = ozmaOffline.collection(plan);
                    const peer = ozmaOffline.collection(plan);
                    const original = await first.open();
                    await peer.open();
                    await peer.observe(3);
                    let refused = false;
                    try { await first.write(2, 'stale', false, false); }
                    catch { refused = true; }
                    const preserved = await first.open();
                    await first.write(2, 'newer draft', true, true);
                    const dirty = await first.open();
                    await first.remove();
                    return [refused, preserved.value === original.value,
                            dirty.version, dirty.observedVersion, dirty.value,
                            await ozmaOffline.lastCollection()];
                }''', plan)
                assert result == [True, True, 2, 3, "newer draft", None]
            context.close()
        browser.close()
