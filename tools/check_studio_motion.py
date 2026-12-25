"""Browser smoke checks for Studio slide entrance authoring."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "python/ozma_sdk/delivery_assets"


def main():
    chromium_path = os.environ.get("OZMA_CHROMIUM")
    if not chromium_path:
        raise SystemExit("Set OZMA_CHROMIUM to a Chromium executable")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium_path, headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_content('<div id="studio"></div>')
        page.add_script_tag(path=str(ASSETS / "temporal.js"))
        page.add_script_tag(path=str(ASSETS / "design.js"))
        page.evaluate("""() => {
          window.changes = [];
          window.editor = ozmaSlides(document.querySelector('#studio'), {
            version: 1, slides: [{title: 'Hello', body: 'World'}]
          }, value => changes.push(value), () => () => {});
        }""")
        assert page.get_by_label("Slide entrance effect").input_value() == "lift"
        assert page.get_by_label("Duration (ms)").input_value() == "240"
        page.get_by_label("Preview entrance progress").fill("500")
        assert page.locator("output").inner_text() == "Preview: 50%"
        assert page.evaluate("changes.length") == 0
        page.get_by_label("Slide entrance effect").select_option("fade")
        assert (
            page.locator(".ozd-motion-preview h2").evaluate("el=>el.style.opacity")
            == "0.5"
        )
        page.get_by_role("button", name="Play preview").click()
        page.wait_for_function(
            "document.querySelector('.ozd-motion-preview h2').style.opacity==='1'"
        )
        assert page.evaluate("changes.length") == 1
        assert page.evaluate("changes[0].slides[0].motion") == {
            "effect": "fade",
            "durationMs": 240,
            "easing": "smoothstep",
        }
        duration = page.get_by_label("Duration (ms)")
        duration.fill("5001")
        duration.press("Tab")
        assert page.evaluate("changes.length") == 1
        page.get_by_role("button", name="Play preview").click()
        assert page.evaluate("changes.length") == 1
        assert not errors, errors
        browser.close()
        print("Studio scrub, preview, authored fade and invalid duration passed")


if __name__ == "__main__":
    main()
