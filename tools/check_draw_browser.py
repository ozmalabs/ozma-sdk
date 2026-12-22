"""Chromium qualification: PYTHONPATH=python /usr/bin/python3 tools/check_draw_browser.py."""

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
        browser = p.chromium.launch(
            executable_path=os.environ["OZMA_CHROMIUM"],
            args=["--disable-gpu", "--disable-dev-shm-usage"],
        )
        page = browser.new_page(
            http_credentials={"username": "alice", "password": auth["alice"]},
            viewport={"width": 1200, "height": 900},
            accept_downloads=True,
        )
        page.set_default_timeout(4000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "/login")

        page.locator("aside").get_by_text("OzmaDraw", exact=True).click()
        expect(page.locator(".oz-page-head h1")).to_have_text("OzmaDraw")
        page.get_by_role("button", name="Rectangle", exact=True).click()
        page.get_by_role("button", name="Diamond", exact=True).click()
        nodes = page.locator("[data-node]")
        expect(nodes).to_have_count(2)
        page.get_by_role("button", name="Connect", exact=True).click()
        nodes.nth(0).click()
        nodes.nth(1).click()
        edge = page.locator("[data-edge] path")
        expect(edge).to_have_count(1)
        before = edge.get_attribute("d")
        box = nodes.nth(1).bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(
            box["x"] + box["width"] / 2 + 100,
            box["y"] + box["height"] / 2 + 60,
            steps=8,
        )
        page.mouse.up()
        expect(edge).not_to_have_attribute("d", before)

        expect(page.locator('.oz-office-status')).to_have_text('Saved')
        page.reload()
        page.locator("aside").get_by_text("OzmaDraw", exact=True).click()
        expect(page.locator("[data-node]")).to_have_count(2)
        expect(page.locator("[data-edge]")).to_have_count(1)
        with page.expect_download() as download:
            page.get_by_role("button", name="Export SVG", exact=True).click()
        target = host.root / "draw.svg"
        download.value.save_as(target)
        ET.parse(target)
        assert "<svg" in target.read_text()
        browser.close()
    assert not errors, errors
    print(
        "Chromium: OzmaDraw nodes, connected edge drag, persistence and SVG export passed"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root, image = Path(tmp) / "host", Path(tmp) / "draw-image"
        init(root, 10)
        info = bundle(
            image, json.loads((ROOT / "examples/delivery/draw.json").read_text())
        )
        admit(root, image, info["pin"], ["draw"], ["alice"], capabilities=["draw"])
        with Host(root, 0) as host:
            thread = threading.Thread(target=host.serve_forever)
            thread.start()
            try:
                check(host)
            finally:
                host.shutdown()
                thread.join()
