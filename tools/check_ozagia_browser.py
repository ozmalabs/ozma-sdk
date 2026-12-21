#!/usr/bin/env python3
"""Browser smoke test for the SDK-native Ozagia workspace.

Usage: python3 tools/check_ozagia_browser.py HOST_ROOT PORT
Requires Playwright and OZMA_CHROMIUM pointing at the Chromium executable.
"""

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit(f"usage: {sys.argv[0]} HOST_ROOT PORT")
    root = Path(sys.argv[1])
    port = int(sys.argv[2])
    chromium = os.environ.get("OZMA_CHROMIUM")
    if not chromium:
        raise SystemExit("OZMA_CHROMIUM must name the Chromium executable")

    accounts = json.loads((root / "accounts.json").read_text(encoding="utf-8"))
    account = accounts["alice"]
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=chromium,
            headless=True,
            args=["--disable-gpu", "--disable-software-rasterizer"],
        )
        page = browser.new_page(
            http_credentials={"username": "alice", "password": account}
        )
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        response = page.goto(
            f"http://127.0.0.1:{port}/login", wait_until="domcontentloaded"
        )
        assert response and response.ok, "login page did not load"

        page.locator("aside").get_by_text("Ozagia", exact=True).click()
        page.locator(".ozagia-health").filter(has_text="Connected").wait_for(
            state="visible"
        )
        page.locator(".ozagia-project").first.wait_for(state="visible")
        task = page.get_by_role("textbox", name="Task")
        task.fill("Summarize the project structure")

        with page.expect_response(
            lambda r: (
                r.url.endswith("/invoke/ozagia")
                and r.request.post_data_json["operation"] == "preview"
            )
        ) as resp:
            page.get_by_role("button", name="Preview").click()
        assert resp.value.status == 200, "preview invocation did not return HTTP 200"
        assert resp.value.json()["available"], "preview was not available"
        page.locator(".ozagia-preview").filter(has_text="Preview ready").or_(
            page.locator(".ozagia-preview").filter(has_text="Draft:")
        ).wait_for(state="visible")
        assert page.get_by_role("button", name="Submit run").is_disabled(), (
            "run submission must be disabled in preview-only mode"
        )

        page.locator("aside").get_by_text("Writer", exact=True).click()
        page.get_by_label("Document editor", exact=True).wait_for(state="visible")
        page.locator("aside").get_by_text("Ozagia", exact=True).click()
        page.locator(".ozagia-health").filter(has_text="Connected").wait_for(
            state="visible"
        )
        assert not errors, "browser page errors: " + "; ".join(errors)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
