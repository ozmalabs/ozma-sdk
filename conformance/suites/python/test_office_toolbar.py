"""Mobile command access on the production Office surface, with a recording owner."""

import json
import os
from pathlib import Path

import pytest

from ozma_sdk.delivery_intent import DEFAULT_SAVE, records

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "python/ozma_sdk/delivery_assets"


def check_editing_tools(page, width, screenshots=None):
    from playwright.sync_api import expect

    paper = page.locator(".oz-paper")
    tools = page.locator(".oz-edit-tools")
    toggle = page.get_by_role("button", name="Editing tools", exact=True)
    clear = tools.get_by_role("button", name="Clear formatting", exact=True)
    paper.focus()
    page.keyboard.press("Control+Home")
    for _ in range(4):
        page.keyboard.press("Shift+ArrowRight")
    assert page.evaluate("getSelection().toString()") == "Seed"
    if width <= 640:
        expect(tools).to_be_hidden()
        page.keyboard.press("Shift+Tab")
        expect(toggle).to_be_focused()
        page.keyboard.press("Enter")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        if width == 640:
            page.set_viewport_size({"width": 641, "height": 640})
            expect(tools.locator("button:enabled").first).to_be_focused()
            page.set_viewport_size({"width": 640, "height": 640})
            page.keyboard.press("Escape")
            expect(toggle).to_be_focused()
            expect(tools).to_be_hidden()
            page.keyboard.press("Enter")
        expect(toggle.locator("span")).to_have_text(str(tools.locator("button").count()))
        assert tools.locator("button:enabled").count() >= 20
        for button in tools.locator("button:enabled").all():
            page.keyboard.press("Tab")
            expect(button).to_be_focused()
            expect(button).to_be_in_viewport(ratio=1)
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(tools).to_be_hidden()
        toggle.tap()
        assert tools.evaluate("el => [...el.children].every(b => b.offsetHeight >= 44)")
        if width == 360:
            # Drive real touch events through the scrolling surface, including
            # the last row (history is disabled on a fresh document).
            session = page.context.new_cdp_session(page)
            box = tools.bounding_box()
            for _ in range(8):
                for i in range(7):
                    session.send("Input.dispatchTouchEvent", {
                        "type": "touchMove" if i else "touchStart",
                        "touchPoints": [{"x": box["x"] + 65, "y": box["y"] + 141 - i * 20}],
                    })
                session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                if tools.evaluate("el => el.scrollHeight - el.clientHeight - el.scrollTop < 1"):
                    break
            session.detach()
            expect(tools.locator("button").last).to_be_in_viewport(ratio=1)
            assert page.evaluate("scrollY") == 0
            if screenshots:
                page.screenshot(path=screenshots / "360-last.png")
            toggle.tap()
            toggle.tap()
    else:
        expect(toggle).to_have_count(0)
    expect(clear).to_be_in_viewport(ratio=1)
    assert tools.evaluate('''el => el.scrollWidth <= el.clientWidth &&
        [...el.children].every(b => b.scrollWidth <= b.clientWidth &&
          b.getBoundingClientRect().right <= el.getBoundingClientRect().right)''')
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert paper.bounding_box()["y"] < page.viewport_size["height"] - 80
    if screenshots:
        page.screenshot(path=screenshots / f"{width}-open.png")
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    if screenshots is None:
        assert page.evaluate("writes.length") == 0
    if width == 360:
        toggle.focus()
        for _ in range(tools.locator("button").count()):
            page.keyboard.press("Tab")
            if clear.evaluate("b => b === document.activeElement"):
                break
        expect(clear).to_be_focused()
        page.keyboard.press("Enter")
    elif width <= 640:
        clear.tap()
    else:
        clear.click()
    expect(paper).to_be_focused()
    expect(paper).to_have_text("Seed note")
    expect(paper.locator("b")).to_have_text(" note")
    assert page.evaluate("getSelection().toString()") == "Seed"
    expect(page.locator(".oz-office-status")).to_have_text("Unsaved changes")
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    if screenshots:
        page.screenshot(path=screenshots / f"{width}-formatted.png")


@pytest.mark.skipif(not os.getenv("OZMA_CHROMIUM"), reason="set OZMA_CHROMIUM")
def test_office_toolbar():
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    sources = json.loads((ROOT / "examples/delivery/office.json").read_text())
    source = next(a for a in sources if a["kind"] == "writer")
    app = {**source, **records(source)}
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["OZMA_CHROMIUM"])
        for width in (320, 360, 390, 640, 1100):
            page = browser.new_page(viewport={"width": width, "height": 640}, has_touch=True)
            page.set_content('<div class="oz-suite"><main></main></div>')
            for name in ("suite", "office"):
                page.add_style_tag(path=ASSETS / f"{name}.css")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for name in ("command_bar", "workspace", "review", "writer_ops", "text_anchors", "office"):
                page.add_script_tag(path=ASSETS / f"{name}.js")
            page.evaluate('''async ([app, saveIntent]) => {
              window.writes = [];
              const data = {runs:[{tag:'b',children:[{text:'Seed note'}]}]};
              await ozmaOffice(document.querySelector('main'), 'writer', {
                plan:{app}, saveIntent, pending() {},
                load: async () => ({raw: JSON.stringify({files:[{name:'Alpha',data}]})}),
                save: async value => { writes.push(JSON.parse(value)); return {ok:true}; }
              });
            }''', [app, DEFAULT_SAVE])
            check_editing_tools(page, width)
            assert not errors, errors
            assert page.evaluate("writes") == [{"files": [{"name": "Alpha", "data": {
                "runs": [{"text": "Seed"}, {"tag": "b", "children": [{"text": " note"}]}]
            }}]}]
            if width == 320:
                # A short editing group (Undo/Redo) needs no disclosure.
                sheets = next(a for a in sources if a["kind"] == "sheets")
                page.add_script_tag(path=ASSETS / "grid_ops.js")
                page.add_script_tag(path=ASSETS / "sheets.js")
                page.evaluate('''async ([app, saveIntent]) => {
                  await ozmaOffice(document.querySelector('main'), 'sheets', {
                    plan:{app}, saveIntent, pending() {},
                    load: async () => ({raw: ''}),
                    save: async value => { writes.push(value); return {ok:true}; }
                  });
                }''', [{**sheets, **records(sheets)}, DEFAULT_SAVE])
                expect(page.get_by_label("Cell A1", exact=True)).to_be_visible()
                expect(page.locator(".oz-tools-toggle")).to_be_hidden()
                expect(page.locator('.oz-edit-tools [data-command="undo"]')).to_be_visible()
                assert not errors, errors
                assert page.evaluate("writes.length") == 1
            if width == 640:
                check_keyboard_selection(page)
                assert not errors, errors
            page.close()
        browser.close()


def check_keyboard_selection(page):
    """Replace a saved range, collapse it, then switch away from its paper."""
    from playwright.sync_api import expect

    paper = page.locator(".oz-paper")
    tools = page.locator(".oz-edit-tools")
    clear = tools.get_by_role("button", name="Clear formatting", exact=True)

    def clear_from_keyboard():
        for _ in range(tools.locator("button").count() + 1):
            page.keyboard.press("Shift+Tab")
            if clear.evaluate("b => b === document.activeElement"):
                break
        expect(clear).to_be_focused()
        page.keyboard.press("Enter")
        expect(paper).to_be_focused()

    # The first operation left Seed selected and the suffix bold.
    page.keyboard.press("End")
    clear_from_keyboard()
    expect(paper.locator("b")).to_have_text(" note")
    assert page.evaluate("getSelection().isCollapsed")
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    for _ in range(4):
        page.keyboard.press("Shift+ArrowLeft")
    assert page.evaluate("getSelection().toString()") == "note"
    clear_from_keyboard()
    assert page.evaluate("getSelection().toString()") == "note"
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    assert page.evaluate("writes.length") == 2
    page.get_by_role("button", name="New", exact=True).click()
    expect(paper).to_have_text("")
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    clear_from_keyboard()
    assert page.evaluate("getSelection().isCollapsed")
    expect(paper).to_have_text("")
    expect(page.locator(".oz-office-status")).to_have_text("Saved")
    assert page.evaluate("writes.length") == 3
