"""Run with PYTHONPATH=python and OZMA_NATIVE_DELIVERY pointing to the binary."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from ozma_sdk.delivery import Host, admit, bundle, init
from ozma_sdk.ozmaqueue import OzmaQueue


def check(root, url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page(
            http_credentials={
                "username": "alice",
                "password": json.loads((root / "accounts.json").read_text())["alice"],
            }
        )
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(url.rstrip("/") + "/login")
        page.locator("aside").get_by_text("Administration", exact=True).click()
        view = page.locator(".oa-root")

        def click(name):
            view.get_by_role("button", name=name, exact=True).click()

        expect(view.get_by_text("sample-job", exact=True)).to_be_visible()
        click("Pause")
        click("Resume")
        expect(view.get_by_role("button", name="Pause")).to_be_visible()
        click("Schedules")
        view.get_by_label("Schedule ID").fill("tick")
        view.get_by_label("Interval in seconds").fill("60")
        click("Create schedule")
        expect(view.get_by_text("tick", exact=True)).to_be_visible()
        click("Cancel")
        expect(view.get_by_text("Cancelled", exact=True)).to_be_visible()
        page.set_viewport_size({"width": 375, "height": 812})
        for name in (
            "Queue",
            "Schedules",
            "Applications",
            "Access",
            "Actions",
            "Audit",
        ):
            click(name)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), name
        expect(view.get_by_text("schedule-cancel", exact=True)).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "host"
        init(root, 10)
        with Host(root, 0):
            pass
        image = Path(tmp) / "admin.ozro"
        manifest = Path(__file__).resolve().parents[1] / "examples/delivery/admin.json"
        pin = bundle(image, json.loads(manifest.read_text()))["pin"]
        admit(root, image, pin, ["admin"], ["alice"], capabilities=["admin"])
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ozma_sdk.delivery",
                "admin-policy",
                root,
                "--user",
                "alice",
                "--queue",
                "--schedule",
            ],
            check=True,
        )
        OzmaQueue(root / "host.sqlite").enqueue(
            "admin:jobs", b"", message_id="sample-job"
        )
        with subprocess.Popen(
            [os.environ["OZMA_NATIVE_DELIVERY"], root, "0"],
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                check(root, json.loads(proc.stdout.readline())["url"])
            finally:
                proc.terminate()
