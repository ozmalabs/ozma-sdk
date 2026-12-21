"""Semantic Chromium qualification for OzmaDraw shared workspaces."""

import json
import os
from pathlib import Path
import tempfile
import threading
import time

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
        alice = browser.new_context(
            http_credentials={"username": "alice", "password": auth["alice"]}
        )
        bob = browser.new_context(
            http_credentials={"username": "bob", "password": auth["bob"]}
        )
        a = alice.new_page()
        b = bob.new_page()
        for page in (a, b):
            page.set_default_timeout(10000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "/login")
            page.locator("aside").get_by_text("OzmaDraw", exact=True).click()
            expect(page.locator(".oz-page-head h1")).to_have_text("OzmaDraw")

        workspace = a.get_by_label("Workspace", exact=True)
        expect(workspace.locator("option")).to_have_count(12)
        workspace.select_option(value="network")
        a.get_by_role("button", name="Insert template").click()
        a.get_by_role("button", name="Save", exact=True).click()
        expect(a.get_by_text("Saved", exact=True)).to_be_visible()
        a.reload()
        a.locator("aside").get_by_text("OzmaDraw", exact=True).click()
        expect(a.get_by_label("Workspace")).to_have_value("network")
        expect(a.locator("[data-node]")).to_have_count(3)

        a.get_by_role("button", name="Shared boards").click()
        b.get_by_role("button", name="Shared boards").click()
        title = f"semantic-{int(time.time())}"
        a.get_by_label("Board title").fill(title)
        a.get_by_role("button", name="Create board").click()
        expect(a.locator(".ozboards .ozdraw")).to_be_visible()
        a.get_by_role("button", name="Rectangle", exact=True).click()
        expect(a.get_by_text("Saved", exact=True)).to_be_visible()
        a.get_by_label("Member").fill("bob")
        a.get_by_role("button", name="Grant", exact=True).click()

        shared = b.get_by_label("Shared board", exact=True)
        expect(shared.locator("option").filter(has_text=title)).to_have_count(
            1, timeout=12000
        )
        shared.select_option(value=title)
        board_id = shared.input_value()
        b.get_by_role("button", name="Diamond", exact=True).click()
        expect(a.locator("[data-node]")).to_have_count(2, timeout=15000)
        result = b.evaluate(
            "async id => { const plan=await (await fetch('/plan?app=draw',{headers:{Accept:'application/json'}})).json(); const r=await fetch('/invoke/draw',{method:'POST',headers:{'Content-Type':'application/json','X-Ozma-Action':'1'},body:JSON.stringify({operation:'read',args:{id},principal:'bob',revision:plan.revision})}); return r.status }",
            board_id,
        )
        assert result == 200, f"expected granted read to return 200, got {result}"
        a.get_by_role("button", name="Revoke", exact=True).click()
        expect(a.get_by_text("Member revoked", exact=True)).to_be_visible()
        result = b.evaluate(
            "async id => { const plan=await (await fetch('/plan?app=draw',{headers:{Accept:'application/json'}})).json(); const r=await fetch('/invoke/draw',{method:'POST',headers:{'Content-Type':'application/json','X-Ozma-Action':'1'},body:JSON.stringify({operation:'read',args:{id},principal:'bob',revision:plan.revision})}); return r.status }",
            board_id,
        )
        assert result == 403, f"expected revoked read to return 403, got {result}"
        browser.close()
    assert not errors, errors


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root, image = Path(tmp) / "host", Path(tmp) / "draw-image"
        init(root, 10)
        info = bundle(
            image, json.loads((ROOT / "examples/delivery/draw.json").read_text())
        )
        admit(
            root, image, info["pin"], ["draw"], ["alice", "bob"], capabilities=["draw"]
        )
        with Host(root, 0) as host:
            thread = threading.Thread(target=host.serve_forever)
            thread.start()
            try:
                check(host)
            finally:
                host.shutdown()
                thread.join()
