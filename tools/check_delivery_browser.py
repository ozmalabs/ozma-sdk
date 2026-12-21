"""Optional Chromium qualification: PYTHONPATH=python python3 tools/check_delivery_browser.py."""

import json
import os
from pathlib import Path
import tempfile
import threading
from playwright.sync_api import sync_playwright, expect
from ozma_sdk.delivery import Host, init


def check(host):
    auth = json.loads((host.root / "accounts.json").read_text())
    url = f"http://127.0.0.1:{host.server_port}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv("OZMA_CHROMIUM"),
            args=[
                "--disable-gpu",
                "--disable-software-rasterizer",
                "--disable-dev-shm-usage",
            ],
        )
        guest = browser.new_page(viewport={"width": 390, "height": 844})
        guest.goto(url)
        guest.get_by_label("Expression").fill("7*(8+2)")
        guest.get_by_text("Calculate", exact=True).click()
        expect(guest.locator(".oz-result")).to_have_text("70")
        errors = []
        for user, title in [("alice", "Dashboard"), ("bob", "Markdown")]:
            p = browser.new_page(
                http_credentials={"username": user, "password": auth[user]}
            )
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.goto(url + "/login")
            expect(p.locator("h1")).to_have_text(title)
            if user == "bob":
                expect(p.locator("aside").get_by_text("Monitor")).to_have_count(0)
                continue
            expect(p.locator(".oz-widget")).to_have_count(2)

            def select(title):
                p.locator("aside").get_by_text(title, exact=True).click()
                expect(p.locator(".oz-page-head h1")).to_have_text(title)

            select("Notes")
            p.locator("textarea").fill("remember")
            select("Markdown")
            expect(p.locator("textarea")).to_have_value("")
            p.locator("textarea").fill("# Hello")
            expect(p.locator(".oz-preview h1")).to_have_text("Hello")
            select("Notes")
            expect(p.locator("textarea")).to_have_value("remember")
            for title, value in [
                ("Contacts", "a@example.com"),
                ("Calendar", "2026-12-21"),
            ]:
                select(title)
                p.locator("input").first.fill("Demo")
                p.locator("input").last.fill(value)
                p.get_by_text("Add", exact=True).click()
                expect(p.locator(".oz-record")).to_have_count(1)
            select("Gallery")
            p.locator("img").wait_for()
            p.wait_for_function('document.querySelector("img").naturalWidth === 128')
            select("Files")
            expect(p.locator("a")).to_have_text("projects/ozma/guide/readme.txt")
            for title, action, text in [
                ("Monitor", "Refresh status", "uptime_seconds"),
                ("Report", "Generate report", "plan"),
            ]:
                select(title)
                p.get_by_text(action, exact=True).click()
                expect(p.locator("pre")).to_contain_text(text)
            assert p.url == url + "/login"
            select("Inventory")
            p.get_by_label("Product", exact=True).fill("Gear")
            p.get_by_label("Units", exact=True).fill("4")
            p.get_by_role("button", name="Save", exact=True).click()
            expect(p.locator("tbody")).to_contain_text("Gear")
            select("Repairs")
            p.get_by_label("Asset", exact=True).fill("Pump")
            p.get_by_role("button", name="Save", exact=True).click()
            p.get_by_text("Start repair", exact=True).click()
            expect(p.locator("tbody")).to_contain_text("In progress")
            select("Notes")
            p.on("dialog", lambda d: d.accept())
            p.get_by_text("Keep offline").click()
            expect(p.get_by_text("Sync draft")).to_be_visible()
            p.context.set_offline(True)
            p.reload()
            expect(p.locator("textarea")).to_have_value("remember")
            p.locator("textarea").fill("draft")
            expect(p.locator(".oz-save-status")).to_have_text("Local draft")
            p.reload()
            expect(p.locator("textarea")).to_have_value("draft")
            p.context.set_offline(False)
            p.get_by_text("Sync draft").click()
            expect(p.locator(".oz-save-status")).to_have_text("Saved")
            assert (
                p.evaluate("fetch('/state/notes').then(r=>r.json()).then(r=>r.value)")
                == "draft"
            )
            p.context.set_offline(True)
            p.locator("textarea").fill("conflicting")
            expect(p.locator(".oz-save-status")).to_have_text("Local draft")
            p.context.set_offline(False)
            p.evaluate(
                "async()=>{const s=await fetch('/state/notes').then(r=>r.json());await fetch('/state/notes',{method:'PUT',headers:{'X-Ozma-Action':'1','Content-Type':'application/json'},body:JSON.stringify({version:s.version,value:'remote'})})}"
            )
            p.get_by_text("Sync draft").click()
            expect(p.locator(".oz-save-status")).to_contain_text("Draft retained")
            expect(p.locator("textarea")).to_have_value("conflicting")
        browser.close()
        assert not errors, errors
        print(
            "Chromium: twelve views, three principals, offline reload, sync and conflict preservation passed"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "host"
        init(root, 10)
        from ozma_sdk.delivery import admit, bundle

        image = Path(tmp) / "records"
        apps = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "examples/authoring/delivery-records.json"
            ).read_text()
        )
        info = bundle(image, apps)
        admit(
            root,
            image,
            info["pin"],
            ["repairs", "inventory"],
            ["alice"],
            capabilities=["records"],
        )
        with Host(root, 0) as host:
            t = threading.Thread(target=host.serve_forever)
            t.start()
            try:
                check(host)
            finally:
                host.shutdown()
                t.join()
