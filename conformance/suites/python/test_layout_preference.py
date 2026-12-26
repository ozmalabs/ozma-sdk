"""A browser storage failure must not undo the layout on a program switch."""

import os
from pathlib import Path

import pytest

from ozma_sdk.widget_intent import compile_tree

ASSETS = Path(__file__).resolve().parents[3] / "python/ozma_sdk/delivery_assets"


@pytest.mark.skipif(not os.getenv("OZMA_CHROMIUM"), reason="set OZMA_CHROMIUM")
def test_layout_storage_failure():
    pw = pytest.importorskip("playwright.sync_api")
    programs = [compile_tree(name, [dict(id="main", role="window", parent=None,
                                       label=name, visible=True, enabled=True)])
                for name in ("alpha", "beta")]
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"])
        page = browser.new_page(viewport={"width": 360, "height": 720})
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
        page.goto("https://fixture.invalid/")
        page.add_script_tag(path=ASSETS / "command_bar.js")
        page.add_style_tag(path=ASSETS / "suite.css")
        page.evaluate('''programs => {
            const host = document.querySelector('main');
            window.mount = (index, principal, preference) => {
                window.view?.destroy();
                window.view = ozmaCommandBar.present(host, programs[index], {principal, preference});
            };
            mount(0, 'alice');
        }''', programs)
        choice = page.get_by_label("Suite layout")
        choice.select_option("office")
        page.evaluate('''() => {
            window.write = Storage.prototype.setItem;
            Storage.prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
        }''')
        choice.select_option("docs")
        assert page.locator(".oz-program").get_attribute("data-layout") == "docs"
        page.evaluate("mount(1, 'alice')")
        assert choice.input_value() == "docs"
        notice = page.get_by_text("Browser could not save this layout", exact=False)
        pw.expect(notice).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.evaluate("mount(1, 'bob')")
        assert choice.input_value() == "native"
        pw.expect(notice).to_have_count(0)
        page.evaluate("mount(0, 'alice', 'native')")
        assert choice.input_value() == "native"
        pw.expect(notice).to_have_count(0)
        page.evaluate("mount(0, 'alice')")
        assert choice.input_value() == "docs"
        assert page.evaluate("localStorage.getItem('ozma-suite-layout:1:alice')") == "office"
        page.evaluate("() => { Storage.prototype.setItem = window.write; }")
        choice.select_option("native")
        pw.expect(notice).to_have_count(0)
        assert page.evaluate("localStorage.getItem('ozma-suite-layout:1:alice')") == "native"
        # A later change from another page must be visible on the next mount.
        page.evaluate("localStorage.setItem('ozma-suite-layout:1:alice', 'office')")
        page.evaluate("mount(1, 'alice')")
        assert choice.input_value() == "office"
        # The delivery shell uses layoutChoice directly, including when all
        # access to browser storage is denied. Remounting must not retry I/O.
        page.evaluate('''() => {
            view.destroy();
            window.attempts = 0;
            Object.defineProperty(window, 'localStorage', {get() {
                attempts++;
                throw new DOMException('Unavailable', 'SecurityError');
            }});
            const root = document.querySelector('main');
            root.className = 'oz-suite';
            root.append(ozmaCommandBar.layoutChoice(root, 'alice'));
        }''')
        assert choice.input_value() == "native"
        choice.select_option("office")
        pw.expect(notice).to_be_visible()
        page.evaluate("mount(0, 'alice')")
        assert choice.input_value() == "office"
        assert page.evaluate("attempts") == 2
        pw.expect(notice).to_be_visible()
        browser.close()
