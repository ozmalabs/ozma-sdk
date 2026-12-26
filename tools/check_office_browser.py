"""Chromium qualification: PYTHONPATH=python /usr/bin/python3 tools/check_office_browser.py."""

import json
import os
import re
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

        def select(title):
            page.locator("aside").get_by_text(title, exact=True).click()
            expect(page.locator(".oz-page-head h1")).to_have_text(title)

        choice = page.get_by_label("Suite layout", exact=True)
        select("Writer")
        paper = page.get_by_label("Document editor", exact=True)
        paper.fill("layout continuity")
        paper.evaluate("e=>window.originalEditor=e")
        for mode in ("office", "docs", "native"):
            choice.select_option(mode)
            assert paper.evaluate("e=>window.originalEditor===e")
            expect(paper).to_have_text("layout continuity")
        for title in ["Writer", "Sheets", "Slides", "Canvas"]:
            if title != "Writer":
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
                page.get_by_label("Slide body", exact=True).fill(
                    "Persisted presentation"
                )
                page.get_by_label('Slide entrance effect').select_option('fade')
                page.get_by_label('Slide entrance easing').select_option('linear')
                page.get_by_label('Duration (ms)').fill('400')
                page.get_by_label('Duration (ms)').press('Tab')
                page.get_by_role("button", name="Present", exact=True).click()
                expect(page.locator(".ozd-present-title")).to_contain_text(
                    "Qualified slide"
                )
                page.keyboard.press("Escape")
            else:
                page.get_by_role("button", name="Rectangle", exact=True).click()
            expect(page.get_by_role("button", name="Save", exact=True)).to_have_count(0)
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            page.reload()
            select(title)
            if title == "Writer":
                expect(
                    page.get_by_label("Document editor", exact=True)
                ).to_contain_text("qualification note")
            elif title == "Slides":
                expect(page.get_by_label('Slide entrance effect')).to_have_value('fade')
                expect(page.get_by_label('Slide entrance easing')).to_have_value('linear')
                expect(page.get_by_label('Duration (ms)')).to_have_value('400')
                expect(page.get_by_label("Slide title", exact=True)).to_have_value(
                    "Qualified slide"
                )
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

        for mode in ("office", "docs", "native"):
            choice.select_option(mode)
            page.reload()
            expect(choice).to_have_value(mode)
            select("Writer")
            area = page.locator(".oz-command-area")

            def invoke(menu, key):
                if mode == "native":
                    if menu == "File":
                        page.locator(".oz-office-bar .oz-actions summary").click()
                    names = {
                        "slide": "＋ Add slide",
                        "present": "Present",
                        "row": "+ Row",
                        "sum": "AutoSum",
                        "rect": "Rectangle",
                        "underline": "Underline",
                        "strike": "Strikethrough",
                        "clear": "Clear formatting",
                        "numbered": "Numbered list",
                        "comment": "Add comment",
                        "suggest": "Suggest replacement",
                        "suggestions": "Suggestions",
                        "align-shapes": "Align left edges",
                        "align-top": "Align top edges",
                        "export-office": "Export literal DOCX"
                        if paper.count()
                        else "Export literal XLSX",
                        "review": "Review comments",
                        "checkpoint": "Name version",
                        "versions": "Version history",
                        "average": "Average",
                        "minimum": "Minimum",
                        "maximum": "Maximum",
                        "count": "Count",
                        "duplicate": "Duplicate slide"
                        if menu == "Slide"
                        else "Duplicate shape",
                        "earlier": "Move earlier",
                        "later": "Move later",
                        "remove": "Delete slide",
                        "front": "Bring to front",
                        "back": "Send to back",
                        "align-center": "Center",
                        "align-right": "Align right",
                        "align-left": "Align left",
                        "font-size": "Font size",
                        "font-family": "Font family",
                        "indent-paragraph": "Indent",
                        "outdent-paragraph": "Outdent",
                        "sum-range": "Sum selected range",
                        "insert-row": "Insert row above",
                        "insert-column": "Insert column left",
                        "delete-row": "Delete rows",
                        "delete-column": "Delete columns",
                    }
                    if key in names:
                        page.get_by_role("button", name=names[key], exact=True).click()
                    else:
                        page.locator(f'[data-command="{key}"]').click()
                    return
                area.get_by_text(menu, exact=True).filter(visible=True).first.click()
                area.locator(f'[data-action="{key}"]:visible').click()

            if mode == "office":
                paper.press("Control+F1")
                expect(area.locator(".oz-ribbon")).to_be_hidden()
                paper.press("Control+F1")
                expect(area.locator(".oz-ribbon")).to_be_visible()
            elif mode == "docs":
                paper.press("Alt+/")
                finder = page.get_by_label("Search menus", exact=True)
                expect(finder).to_be_focused()
                finder.fill("Export JSON")
                with page.expect_download() as download:
                    finder.press("Enter")
                assert "format this" in download.value.path().read_text()
            paper.fill("format this")
            paper.press("Control+a")
            invoke("Home" if mode == "office" else "Format", "bold")
            expect(paper.locator("b,strong")).to_have_text("format this")
            invoke("Home" if mode == "office" else "Edit", "undo")
            expect(paper.locator("b,strong")).to_have_count(0)
            invoke("Home" if mode == "office" else "Edit", "redo")
            expect(paper.locator("b,strong")).to_have_text("format this")
            with page.expect_download() as export:
                invoke("File", "export-json")
            assert "format this" in export.value.path().read_text()
            invoke("Home" if mode == "office" else "Edit", "undo")
            expect(paper.locator("b,strong")).to_have_count(0)
            formatting = "Home" if mode == "office" else "Format"
            for command, tag in [("underline", "u"), ("strike", "strike,s")]:
                paper.press("Control+a")
                invoke(formatting, command)
                expect(paper.locator(tag)).to_have_text("format this")
                paper.press("Control+a")
                invoke(formatting, "clear")
                expect(paper.locator(tag)).to_have_count(0)
            paper.press("Control+a")
            invoke(formatting, "numbered")
            expect(paper.locator("ol li").first).to_contain_text("format this")
            invoke("Home" if mode == "office" else "Edit", "undo")
            paper.press("Control+a")
            page.once("dialog", lambda d: d.accept("Comment " + mode))
            invoke("Review", "comment")
            panel = page.locator(".oz-review")
            expect(panel).to_contain_text("Comment " + mode)
            page.once("dialog", lambda d: d.accept("Response " + mode))
            panel.get_by_text("Reply", exact=True).click()
            expect(panel).to_contain_text("alice: Response " + mode)
            panel.get_by_text("Resolve", exact=True).click()
            expect(panel.get_by_text("Resolved", exact=True).last).to_be_visible()
            page.once("dialog", lambda d: d.accept("Version " + mode))
            invoke("History", "checkpoint")
            paper.fill("changed after checkpoint")
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            page.reload()
            select("Writer")
            expect(paper).to_contain_text("changed after checkpoint")
            invoke("Review", "review")
            expect(panel).to_contain_text("Comment " + mode)
            expect(panel).to_contain_text("alice: Response " + mode)
            invoke("History", "versions")
            panel.get_by_text("Compare", exact=True).last.click()
            expect(panel.locator("pre")).to_contain_text("changed after checkpoint")
            page.once("dialog", lambda d: d.accept())
            panel.get_by_text("Restore", exact=True).last.click()
            expect(paper).to_contain_text("format this")
            for key, value, attr in [
                ("font-family", "Georgia", "font"),
                ("font-size", "24", "size"),
            ]:
                paper.press("Control+a")
                page.once("dialog", lambda d, v=value: d.accept(v))
                invoke(formatting, key)
                expect(paper.locator(f"[data-{attr}]").first).to_contain_text(
                    "format this"
                )
            for alignment in ("center", "right", "left"):
                paper.press("Control+Home")
                invoke(formatting, "align-" + alignment)
                expect(
                    paper.locator(f"[data-align={alignment}]").first
                ).to_contain_text("format this")
            paper.press("Control+Home")
            invoke(formatting, "indent-paragraph")
            expect(paper.locator("[data-indent]")).to_have_count(1)
            paper.press("Control+Home")
            invoke(formatting, "outdent-paragraph")
            expect(paper.locator("[data-indent]")).to_have_count(0)
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            page.reload()
            select("Writer")
            expect(paper.locator("[data-font=Georgia]").first).to_contain_text(
                "format this"
            )
            expect(paper.locator('[data-size="24px"]').first).to_contain_text(
                "format this"
            )
            invoke("History", "versions")
            page.once("dialog", lambda d: d.accept())
            panel.get_by_text("Restore", exact=True).last.click()
            for decision in ["Reject", "Accept"]:
                paper.press("Control+a")
                page.once("dialog", lambda d: d.accept("proposed " + mode))
                invoke("Review", "suggest")
                expect(panel).to_contain_text("proposed " + mode)
                expect(paper).to_have_text("format this")
                expect(page.locator(".oz-office-status")).to_have_text("Saved")
                page.reload()
                select("Writer")
                invoke("Review", "suggestions")
                page.once("dialog", lambda d: d.dismiss())
                panel.get_by_text(decision, exact=True).last.click()
                expect(panel.get_by_text("pending", exact=True)).to_have_count(1)
                page.once("dialog", lambda d: d.accept())
                panel.get_by_text(decision, exact=True).last.click()
                expect(paper).to_have_text(
                    "format this" if decision == "Reject" else "proposed " + mode
                )
                expect(
                    panel.get_by_text(decision.lower() + "ed", exact=True).last
                ).to_be_visible()
            invoke("History", "versions")
            page.once("dialog", lambda d: d.accept())
            panel.get_by_text("Restore", exact=True).last.click()
            paper.press("Control+a")
            paper.press("Backspace")
            paper.press_sequentially("first")
            paper.press("Enter")
            paper.press_sequentially("second")
            paper.press("Control+a")
            invoke(formatting, "align-center")
            centered = paper.locator("[data-align=center]").filter(
                has_text=re.compile("^(first|second)$")
            )
            expect(centered).to_have_text(["first", "second"])
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            page.reload()
            select("Writer")
            expect(centered).to_have_text(["first", "second"])
            from ozma_sdk.widget_ooxml import import_ooxml

            def office_export():
                with page.expect_download() as event:
                    invoke("File", "export-office")
                return import_ooxml(event.value.path().read_bytes(), authorized=True)

            assert [
                p[0]["text"] for p in office_export()["paragraphs"] if p[0]["text"]
            ] == ["first", "second"]
            invoke("History", "versions")
            page.once("dialog", lambda d: d.accept())
            panel.get_by_text("Restore", exact=True).last.click()
            select("Sheets")
            a2 = page.get_by_label("Cell A2", exact=True)
            a2.fill("8")
            a2.press("Enter")
            result = page.get_by_label("Cell A3", exact=True)
            result.fill("")
            result.press("Enter")
            result.click()
            invoke("Home" if mode == "office" else "Insert", "sum")
            expect(result).to_have_value("50")
            exported = office_export()["rows"]
            assert (
                exported[0][0] == "=7*6"
                and exported[1][0] == "8"
                and exported[2][0].startswith("=")
            )
            a2.fill("9")
            a2.press("Enter")
            expect(result).to_have_value("51")
            for command, value in [
                ("average", "25.5"),
                ("minimum", "9"),
                ("maximum", "42"),
                ("count", "2"),
            ]:
                result.fill("")
                result.press("Enter")
                result.click()
                invoke("Home" if mode == "office" else "Insert", command)
                expect(result).to_have_value(value)
            rows = page.locator(".ozs-grid tr").count()
            invoke("Insert", "row")
            expect(page.locator(".ozs-grid tr")).to_have_count(rows + 1)
            selection = page.get_by_label("Cell range", exact=True)
            result.fill("")
            result.press("Enter")
            selection.fill("A1:A2")
            invoke("Grid", "sum-range")
            expect(result).to_have_value("51")
            selection.fill("A2")
            invoke("Grid", "insert-row")
            expect(page.get_by_label("Cell A4", exact=True)).to_have_value("51")
            selection.fill("A1")
            invoke("Grid", "insert-column")
            expect(page.get_by_label("Cell B4", exact=True)).to_have_value("51")
            selection.fill("A1")
            page.once("dialog", lambda d: d.accept())
            invoke("Grid", "delete-column")
            expect(page.get_by_label("Cell A4", exact=True)).to_have_value("51")
            selection.fill("A2")
            page.once("dialog", lambda d: d.accept())
            invoke("Grid", "delete-row")
            expect(result).to_have_value("51")
            select("Slides")
            before = page.get_by_label("Slide title", exact=True).input_value()
            invoke("Home" if mode == "office" else "Insert", "slide")
            expect(page.get_by_label("Slide title", exact=True)).not_to_have_value(
                before
            )
            page.get_by_label("Slide title", exact=True).fill("Present " + mode)
            invoke("Slide Show", "present")
            expect(page.locator(".ozd-present-title")).to_have_text("Present " + mode)
            page.keyboard.press("Escape")
            title = page.get_by_label("Slide title", exact=True)
            invoke("Slide", "duplicate")
            expect(title).to_have_value("Present " + mode)
            title.fill("Duplicate " + mode)
            position = page.locator(".ozd-slide-tools .ozd-muted")
            index = int(position.inner_text().split()[1])
            invoke("Slide", "earlier")
            expect(position).to_contain_text(f"Slide {index - 1} of")
            expect(title).to_have_value("Duplicate " + mode)
            invoke("Slide", "later")
            expect(position).to_contain_text(f"Slide {index} of")
            page.once("dialog", lambda d: d.dismiss())
            invoke("Slide", "remove")
            expect(title).to_have_value("Duplicate " + mode)
            page.once("dialog", lambda d: d.accept())
            invoke("Slide", "remove")
            expect(
                page.locator(".ozd-thumb-title").filter(has_text="Duplicate " + mode)
            ).to_have_count(0)
            expect(
                page.locator(".ozd-thumb-title").filter(has_text="Present " + mode)
            ).to_have_count(1)
            select("Canvas")
            expect(page.locator(".ozd-shape").first).to_be_visible()
            shapes = page.locator(".ozd-shape").count()
            invoke("Insert", "rect")
            expect(page.locator(".ozd-shape")).to_have_count(shapes + 1)
            invoke("Arrange", "duplicate")
            expect(page.locator(".ozd-shape")).to_have_count(shapes + 2)
            invoke("Arrange", "back")
            expect(page.locator(".ozd-shape").first).to_have_class(
                re.compile("ozd-selected")
            )
            invoke("Arrange", "front")
            expect(page.locator(".ozd-shape").last).to_have_class(
                re.compile("ozd-selected")
            )

            def positions():
                return page.locator(".ozd-shape").evaluate_all(
                    "items=>items.map(i=>i.transform.baseVal[0].matrix.e)"
                )

            before = positions()
            assert before[-1] != before[-2]
            for index in (shapes + 1, shapes + 2):
                page.get_by_label(
                    f"Select layer {index} for alignment", exact=True
                ).check()
            invoke("Arrange", "align-shapes")
            assert positions() == before[:-2] + [min(before[-2:])] * 2
            invoke("Arrange", "align-top")
            assert page.locator(".ozd-shape").evaluate_all(
                "items=>items.at(-1).transform.baseVal[0].matrix.f===items.at(-2).transform.baseVal[0].matrix.f"
            )
            page.set_viewport_size({"width": 320, "height": 720})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), mode
            page.set_viewport_size({"width": 1200, "height": 900})
            print(
                mode,
                "format/undo/redo/export, SUM/recalculation, row, slide/present, shape passed",
            )
        choice.select_option("native")
        select("Writer")
        paper.fill("qualification note")
        page.set_viewport_size({"width": 320, "height": 720})
        for title in ["Canvas", "Sheets", "Slides", "Writer"]:
            select(title)
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            expect(page.locator("aside [aria-current=page]")).to_have_text(title)
            expect(page.locator("input[type=file]:visible")).to_have_count(0)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), title

        switcher = page.get_by_label("Switch document")
        more = page.locator(".oz-actions summary")
        more.press("Enter")
        expect(page.get_by_text("Export JSON", exact=True)).to_be_visible()
        page.keyboard.press("Escape")
        expect(more).to_be_focused()
        expect(page.get_by_text("Export JSON", exact=True)).to_be_hidden()
        page.get_by_role("button", name="New", exact=True).click()
        editor.fill("second document")
        switcher.select_option(index=0)
        expect(editor).to_contain_text("qualification note")
        switcher.select_option(index=1)
        expect(editor).to_contain_text("second document")
        tools = page.get_by_role("button", name="Editing tools", exact=True)
        expect(tools).to_have_attribute("aria-expanded", "false")
        tools.click()
        expect(tools).to_have_attribute("aria-expanded", "true")
        page.locator('[data-command="undo"]').click()
        expect(editor).not_to_contain_text("second document")
        switcher.select_option(index=0)
        expect(editor).to_contain_text("qualification note")
        switcher.select_option(index=1)
        page.locator('[data-command="redo"]').click()
        expect(editor).to_contain_text("second document")
        # Inject a newer edit after dispatch but before the owner's reply.
        page.evaluate("""() => {
          const original=window.fetch;
          window.fetch=async (...args)=>{
            const response=await original(...args);
            if(args[1]?.method==='PUT') {
              window.fetch=original;
              await new Promise(resolve=>window.releaseSave=resolve);
            }
            return response;
          };
        }""")
        with page.expect_response(lambda r: r.url.endswith("/state/writer")):
            editor.fill("first save")
        page.wait_for_function("!!window.releaseSave")
        editor.fill("edit during save")
        page.evaluate("window.releaseSave()")
        expect(page.locator(".oz-office-status")).to_have_text("Saved")
        expect(editor).to_contain_text("edit during save")
        assert "edit during save" in page.evaluate(
            "async()=> (await (await fetch('/state/writer')).json()).value"
        )
        page.locator('[data-command="undo"]').click()
        expect(editor).to_contain_text("first save")
        page.locator('[data-command="undo"]').click()
        expect(editor).to_contain_text("second document")
        expect(page.locator(".oz-office-status")).to_have_text("Saved")
        page.reload()
        select("Writer")
        switcher.select_option(index=1)
        expect(editor).to_contain_text("second document")
        more.click()
        with page.expect_download() as exported:
            page.get_by_text("Export Markdown", exact=True).click()
        text = exported.value.path().read_text().strip()
        assert text == "second document", repr(text)
        editor.fill("leave immediately")
        select("Sheets")
        select("Writer")
        switcher.select_option(index=1)
        expect(editor).to_contain_text("leave immediately")
        page.context.set_offline(True)
        editor.fill("offline edit")
        expect(page.locator(".oz-office-status")).to_contain_text("changes retained")
        page.context.set_offline(False)
        expect(page.locator(".oz-office-status")).to_have_text("Saved")
        assert "offline edit" in page.evaluate(
            "async()=> (await (await fetch('/state/writer')).json()).value"
        )
        page.route("**/state/writer", lambda route: route.fulfill(status=409))
        editor.fill("retain this edit")
        expect(page.locator(".oz-office-status")).to_contain_text("changes retained")
        expect(editor).to_contain_text("retain this edit")
        page.locator(".oz-sidebar").get_by_text("Sheets", exact=True).click()
        expect(editor).to_contain_text("retain this edit")
        with page.expect_download() as recovery:
            page.get_by_role("button", name="Download unsaved documents").click()
        assert "retain this edit" in recovery.value.path().read_text()
        page.reload()
        select("Writer")
        expect(page.locator(".oz-office-status")).to_contain_text("Load failed")
        assert page.locator(".oz-office").evaluate("node => node.inert")
        browser.close()
    assert not errors, errors
    print(
        "Chromium: four Office editors, persistence, arithmetic/cycle, presentation and SVG passed"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root, image = Path(tmp) / "host", Path(tmp) / "office-image"
        init(root, 10)
        info = bundle(
            image, json.loads((ROOT / "examples/delivery/office.json").read_text())
        )
        admit(
            root,
            image,
            info["pin"],
            ["writer", "sheets", "slides", "canvas"],
            ["alice"],
            capabilities=["writer", "sheets", "slides", "canvas"],
        )
        with Host(root, 0) as host:
            thread = threading.Thread(target=host.serve_forever)
            thread.start()
            try:
                check(host)
            finally:
                host.shutdown()
                thread.join()
