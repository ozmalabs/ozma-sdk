"""Chromium qualification: PYTHONPATH=python /usr/bin/python3 tools/check_office_browser.py."""
import json
import os
from pathlib import Path
import tempfile
import threading
import xml.etree.ElementTree as ET
from playwright.sync_api import sync_playwright, expect
from ozma_sdk.delivery import Host, init, bundle, admit

ROOT = Path(__file__).resolve().parents[1]


def check(host):
    auth = json.loads((host.root / "accounts.json").read_text())
    url = f"http://127.0.0.1:{host.server_port}"
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"], args=["--disable-gpu", "--disable-dev-shm-usage"])
        page = browser.new_page(http_credentials={"username": "alice", "password": auth["alice"]}, viewport={"width": 1200, "height": 900}, accept_downloads=True)
        page.set_default_timeout(4000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "/login")

        def select(title):
            page.locator("aside").get_by_text(title, exact=True).click()
            expect(page.locator(".oz-page-head h1")).to_have_text(title)

        for title in ["Writer", "Sheets", "Slides", "Canvas"]:
            select(title)
            if title == "Writer":
                editor = page.get_by_label("Document editor", exact=True)
                expect(editor).to_be_visible()
                editor.fill("qualification note")
            elif title == "Sheets":
                a1 = page.get_by_label("Cell A1", exact=True)
                expect(a1).to_be_visible()
                a1.fill("=7*6")
                a1.press("Enter")
                expect(a1).to_have_value("42")
                b1 = page.get_by_label("Cell B1", exact=True)
                b1.fill("=SUM(A1:A1)")
                b1.press("Enter")
                expect(b1).to_have_value("42")
                c1 = page.get_by_label("Cell C1", exact=True)
                c1.fill("=A1+1")
                c1.press("Enter")
                a1.fill("=C1")
                a1.press("Enter")
                expect(a1).to_have_value("#CYCLE!")
                a1.fill("=7*6")
                a1.press("Enter")
            elif title == "Slides":
                page.get_by_label("Slide title", exact=True).fill("Qualified slide")
                page.get_by_label("Slide body", exact=True).fill("Persisted presentation")
                page.get_by_role("button", name="Present", exact=True).click()
                expect(page.locator(".ozd-present-title")).to_contain_text("Qualified slide")
                page.keyboard.press("Escape")
            else:
                page.get_by_role("button", name="Rectangle", exact=True).click()
            page.get_by_role("button", name="Save", exact=True).click()
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            page.reload()
            select(title)
            if title == "Writer":
                expect(page.get_by_label("Document editor", exact=True)).to_contain_text("qualification note")
            elif title == "Slides":
                expect(page.get_by_label("Slide title", exact=True)).to_have_value("Qualified slide")
            elif title == "Canvas":
                expect(page.locator(".ozd-shape")).to_have_count(1)
                with page.expect_download() as download:
                    page.get_by_role("button", name="Export SVG", exact=True).click()
                target = host.root / "test.svg"
                download.value.save_as(target)
                ET.parse(target)
                assert "<svg" in target.read_text()
            else:
                expect(page.get_by_label("Cell A1", exact=True)).to_have_value("42")
        browser.close()
    assert not errors, errors
    print("Chromium: four Office editors, persistence, arithmetic/cycle, presentation and SVG passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root, image = Path(tmp) / "host", Path(tmp) / "office-image"
        init(root, 10)
        info = bundle(image, json.loads((ROOT / "examples/delivery/office.json").read_text()))
        admit(root, image, info["pin"], ["writer", "sheets", "slides", "canvas"], ["alice"], capabilities=["writer", "sheets", "slides", "canvas"])
        with Host(root, 0) as host:
            thread = threading.Thread(target=host.serve_forever)
            thread.start()
            try:
                check(host)
            finally:
                host.shutdown(); thread.join()
