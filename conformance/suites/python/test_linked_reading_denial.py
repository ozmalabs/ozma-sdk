"""Only an explicit denial of the whole refresh warrants a denial notice."""

import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from ozma_sdk.delivery_intent import compose_workspace

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "python/ozma_sdk/delivery_assets"


@pytest.mark.skipif(not os.getenv("OZMA_CHROMIUM"), reason="set OZMA_CHROMIUM")
def test_linked_reading_denial():
    pw = pytest.importorskip("playwright.sync_api")
    source, = json.loads((ROOT / "examples/delivery/project.json").read_text())
    # Drive the next refresh explicitly instead of waiting for a watch.
    source.pop("watchReadings")
    parent, children = compose_workspace(source)
    app = children[0]
    workspace = {k: parent[k] for k in ("id", "title", "application", "intent")}
    workspace.update(selected="overview", surfaces=[
        {"id": s["id"], "title": s["title"]} for s in source["surfaces"]
    ])
    scope = dict(principal="fixture", revision=app["application"]["revision"], pin="a" * 64)
    reading = dict(id="budget-total", label="Budget · A1", source=children[1]["id"],
                   type="literal-text", value=None, version=1)
    plan = dict(**scope, app=app, workspace=workspace, readings=[reading])
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"])
        for outcome in (403, 200, 401, 404, 503):
            page = browser.new_page()
            # The mocked owner is reachable even in a network-isolated browser.
            page.add_init_script("Object.defineProperty(navigator, 'onLine', {value: true})")
            requests = []

            def serve(route):
                url = urlsplit(route.request.url)
                assert route.request.method == "GET"
                if url.path == "/":
                    return route.fulfill(content_type="text/html", body='<div id="app"></div>')
                if url.path == "/state/" + app["id"]:
                    return route.fulfill(json={"version": 0, "value": ""})
                assert url.path == "/plan"
                query = parse_qs(url.query)
                if query.get("view") != ["readings"]:
                    return route.fulfill(json=plan)
                requests.append(query)
                if len(requests) == 1 or len(requests) == 3:
                    return route.fulfill(json=dict(**scope, app=app["id"], cursor="b" * 64,
                                                   readings=[dict(reading, value="prior value", version=2)]))
                if outcome == 200:
                    return route.fulfill(json=dict(**scope, app=app["id"], readings=[]))
                return route.fulfill(status=outcome, json={"error": "private diagnostic"})

            page.route("**/*", serve)
            page.goto("https://fixture.invalid/")
            for name in ("suite", "office"):
                page.add_style_tag(path=ASSETS / f"{name}.css")
            for name in ("offline", "command_bar", "workspace", "review", "writer_ops",
                         "text_anchors", "office", "suite"):
                page.add_script_tag(path=ASSETS / f"{name}.js")
            pw.expect(page.locator(".oz-paper")).to_be_visible()
            values = page.locator(".oz-readings dd")
            denial = page.get_by_text("Access to linked values was denied.", exact=True)
            pw.expect(values).to_have_text("Unavailable")
            pw.expect(denial).to_have_count(0)
            page.evaluate("window.dispatchEvent(new Event('online'))")
            pw.expect(values).to_have_text("prior value")
            page.evaluate("window.dispatchEvent(new Event('online'))")
            pw.expect(values).to_have_count(0)
            assert [q["since"] for q in requests] == [["initial"], ["b" * 64]]
            if outcome == 403:
                assert denial.count() == 1
                pw.expect(denial).to_be_visible()
                pw.expect(denial).to_have_attribute("role", "status")
            else:
                pw.expect(denial).to_have_count(0)
            for text in ("Budget · A1", "prior value", "private diagnostic"):
                assert text not in page.locator("body").text_content()
            # Refresh starts a fetch synchronously. A terminal refusal removes
            # the online listener; a transient failure discards its cursor.
            page.evaluate('''() => {
                const fetch = window.fetch;
                window.retries = 0;
                window.fetch = (...args) => { retries++; return fetch(...args); };
                window.dispatchEvent(new Event('online'));
            }''')
            if outcome in (401, 403, 404):
                assert page.evaluate("retries") == 0
            else:
                pw.expect(values).to_have_text("prior value")
                assert requests[-1]["since"] == ["initial"]
            pw.expect(page.locator(".oz-paper")).to_be_visible()
            page.close()
        browser.close()
