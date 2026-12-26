"""Writer recovery with a synthetic IndexedDB draft and no live owner."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from ozma_sdk.delivery_intent import records

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "python/ozma_sdk/delivery_assets"


@pytest.mark.skipif(not os.getenv("OZMA_CHROMIUM"), reason="set OZMA_CHROMIUM")
def test_writer_interrupted_recovery():
    pw = pytest.importorskip("playwright.sync_api")
    source = next(a for a in json.loads((ROOT / "examples/delivery/office.json").read_text())
                  if a["id"] == "writer")
    app = {**source, **records(source)}
    plan = dict(app=app, principal="fixture", revision=app["application"]["revision"],
                apps=[source], pin="a" * 64)
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"])
        cases = [(scenario, ("Alpha", "Beta"))
                 for scenario in ("pending", "denied", "busy", "unguarded", "conflict")]
        cases.append(("conflict", ("Budget draft", "Budget  draft")))
        for scenario, names in cases:
            value = json.dumps({"files": [
                {"name": name, "data": {"runs": [{"text": text}]}}
                for name, text in zip(names, ("Local Alpha", "Local Beta"))
            ]}, separators=(",", ":"))
            page = browser.new_page(viewport={"width": 320, "height": 680})
            page.set_default_timeout(3000)
            trace, errors = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def serve(route):
                path = urlsplit(route.request.url).path
                if path == "/":
                    return route.fulfill(content_type="text/html", body='<!doctype html><div id="app"></div>')
                trace.append((route.request.method, path))
                if path == "/plan":
                    return route.fulfill(json=plan)
                if path == "/state/writer" and scenario == "conflict":
                    return route.fulfill(json={"version": 2, "value": value.replace("Local", "Other")})
                return route.fulfill(status=403, json={"error": "denied"})

            page.route("**/*", serve)
            page.goto("https://fixture.invalid/")
            for name in ("suite", "office"):
                page.add_style_tag(path=ASSETS / f"{name}.css")
            for name in ("offline", "command_bar", "workspace", "review", "writer_ops", "text_anchors", "office"):
                page.add_script_tag(path=ASSETS / f"{name}.js")
            page.evaluate('''async ([plan, value, scenario]) => {
                if (scenario === 'unguarded') Object.defineProperty(navigator, 'locks', {value: undefined});
                const cache = ozmaOffline.collection(plan);
                const send = ['denied', 'busy', 'unguarded'].includes(scenario);
                await cache.write(1, value, true, false, undefined, send ? 'send' : undefined);
                if (scenario === 'pending') await cache.beginRead();
                if (scenario === 'busy') await new Promise(ready => {
                    cache.withSender(() => new Promise(release => {
                        window.releaseSender = release;
                        ready();
                    }));
                });
            }''', [plan, value, scenario])
            page.add_script_tag(path=ASSETS / "suite.js")
            pw.expect(page.locator(".oz-paper")).to_have_text("Local Alpha")
            page.get_by_label("Switch document").select_option(index=1)
            status = page.locator(".oz-office-status")
            recovery = page.get_by_role("button", name="Download unsaved documents")
            discard = page.get_by_role("button", name="Discard all changes…")
            if scenario == "conflict":
                pw.expect(status).to_contain_text("Conflict")
                pw.expect(discard).to_be_visible()
            else:
                assert status.inner_text() == "Save unconfirmed"
                warning = page.locator(".oz-office-bar > .oz-bad:not(.oz-office-status)")
                reason = "unresolved" if scenario in ("busy", "unguarded") else "interrupted"
                pw.expect(warning).to_contain_text(reason)
                assert warning.bounding_box()["height"] < 120
                pw.expect(discard).to_have_count(0)
                pw.expect(page.get_by_role("button", name="Retry save")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            pw.expect(recovery).to_be_in_viewport(ratio=1)
            read = "plan => ozmaOffline.collection(plan).open()"
            before = page.evaluate(read, plan)
            requests = trace.copy()
            assert before["dirty"] and before["value"] == value and before["version"] == 1
            if scenario == "pending":
                assert before["pendingRead"]
            if scenario in ("busy", "unguarded"):
                assert before["sending"]
            assert (("GET", "/state/writer") in trace) == (scenario not in ("busy", "pending"))
            if scenario == "conflict":
                discard.click()
                dialog = page.get_by_role("dialog", name="Discard all unsaved changes?")
                cancel = dialog.get_by_role("button", name="Cancel")
                pw.expect(cancel).to_be_focused()
                pw.expect(dialog).to_contain_text(f"entire {app['title']} collection (2 documents)")
                pw.expect(dialog).to_contain_text("The device copy will keep the server version.")
                # Text matchers normalize whitespace; compare the rendered names literally.
                assert dialog.locator("li").all_inner_texts() == list(names)
                assert dialog.locator('li[aria-current="true"]').inner_text() == names[1]
                assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
                recovery = dialog.get_by_text("Download unsaved documents")
            page.evaluate('''() => {
                window.createURL = URL.createObjectURL;
                URL.createObjectURL = () => { throw new Error('fixture'); };
            }''')
            recovery.click()
            error = page.get_by_text("Could not start the download", exact=False)
            pw.expect(error).to_be_visible()
            pw.expect(error).to_contain_text("Keep this window open")
            assert page.evaluate(read, plan) == before
            page.evaluate("() => { URL.createObjectURL = window.createURL; }")
            with page.expect_download() as download:
                recovery.click()
            assert download.value.suggested_filename == "writer-recovery.json"
            assert download.value.path().read_text() == value
            pw.expect(error).to_have_count(0)
            pw.expect(page.get_by_text("Check writer-recovery.json (2 documents)")).to_be_visible()
            if scenario == "conflict":
                cancel.click()
                pw.expect(discard).to_be_focused()
                assert page.get_by_label("Switch document").evaluate("el => el.selectedIndex") == 1
            else:
                pw.expect(warning).to_contain_text(reason)
                pw.expect(status).to_have_text("Save unconfirmed")
                pw.expect(discard).to_have_count(0)
            pw.expect(page.locator(".oz-paper")).to_have_text("Local Beta")
            page.evaluate("window.dispatchEvent(new Event('online'))")
            assert page.evaluate(read, plan) == before
            assert page.evaluate("ozmaOffline.lastCollection()") == plan
            assert trace == requests and all(method == "GET" for method, _ in trace)
            assert not errors, errors
            page.close()
        browser.close()
