"""Run one revision-bound program through browser, GTK, Qt and plain text."""

import json
import os
import sqlite3
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from ozma_sdk.program_layout import presentation
from ozma_sdk.program_native import ProgramBar
from ozma_sdk.program_settings import LayoutSettings
from ozma_sdk.program_terminal import TerminalProgram
from ozma_sdk.widget_intent import compile_tree, validate_records
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_ro import Image, export


def fixture():
    nodes = [
        dict(id=k, parent=parent, label=label, role=role, visible=True, enabled=True)
        for k, parent, label, role in [
            ("root", None, "Specimen register", "window"),
            ("archive", "root", "Archive", "button"),
            ("verify", "root", "Verify", "button"),
        ]
    ]
    tasks = {
        k: dict(
            contract="org.example.inventory",
            revision="1",
            operation=k,
            permissions=["inventory.write"],
            confirmation=k == "archive",
        )
        for k in ("verify", "archive")
    }
    return compile_tree(
        "inventory",
        nodes,
        tasks,
        command_rules={
            "verify": {"domain": "Inventory", "shortcut": "v"},
            "archive": {"requires": ["verify"], "shortcut": "a"},
        },
    )


def packaged():
    data = fixture()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "inventory.ozro"
        with Package.create(
            Path(tmp) / "source", package_id="org.example.inventory"
        ) as pack:
            with pack.workspace(expected=pack.head) as tx:
                tx.put(
                    "program",
                    json.dumps(data, sort_keys=True).encode(),
                    rep="native",
                    kind="org.ozma.widget-program/1",
                )
            pin = export(pack, path, expected=pack.head)["pin"]
        with Image(path, pin=pin) as image:
            image.verify()
            resource = image.resolve("program")
            result = validate_records(json.loads(resource.read(0, resource.size)))
        assert result == data
        return result


if __name__ == "__main__":
    records = packaged()
    assets = presentation(records)
    db = sqlite3.connect(":memory:")
    settings = LayoutSettings(
        db, lambda session: {"token": "operator"}[session], lambda *_: True
    )

    def save(layout):
        return settings.write("token", layout, settings.read("token")["version"])

    expected = ["verify", "archive"]
    modes = ["native", "office", "docs"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("OZMA_CHROMIUM"))
        page = browser.new_page(viewport={"width": 360, "height": 700})
        page.set_content("<main></main>")
        page.add_style_tag(content=assets["style"])
        page.add_script_tag(content=assets["script"])
        page.expose_function("saveLayout", save)
        page.evaluate(
            """records=>{window.events=[];window.ui=ozmaCommandBar.present(document.querySelector('main'),records,{onLayout:saveLayout,authorize:()=>true,confirm:()=>true,dispatch:r=>{events.push(r.task.operation);return true;}})}""",
            records,
        )
        for i, mode in enumerate(modes):
            page.get_by_label("Suite layout").select_option(mode)
            page.evaluate("ui.setState({})")
            expect(page.locator("[data-command=archive]")).to_be_disabled()
            page.get_by_label("Find command").press("Alt+Shift+a")
            assert page.evaluate("events.length") == 2 * i
            page.get_by_label("Find command").press("Alt+Shift+v")
            page.evaluate("ui.setState({'completed.verify':true})")
            if mode == "docs":
                page.locator("summary").click()
            page.get_by_role("button", name="Archive", exact=True).click()
            assert page.evaluate("events") == expected * (i + 1)
        browser.close()
    assert settings.read("token")["layout"] == "docs"
    from PyQt5.QtWidgets import QApplication

    qt = QApplication.instance() or QApplication([])
    for toolkit in ("gtk4", "qt5", "terminal"):
        events = []
        opts = dict(
            authorize=lambda _: True,
            confirm=lambda _: True,
            dispatch=lambda r: events.append(r["task"]["operation"]) or True,
        )
        if toolkit == "terminal":
            ui = TerminalProgram(records, **opts)
            assert "Inventory" in ui.render(24, 4)
            assert not ui.invoke("archive")
            assert ui.invoke("verify")
            ui.set_state({"completed.verify": True})
            ui.render()
            assert ui.invoke("archive")
            assert events == expected
            continue
        bar = ProgramBar(
            toolkit, records, preference=settings.read("token")["layout"], **opts
        )
        assert bar.layout == "docs"
        for i, mode in enumerate(modes):
            bar.set_layout(mode)
            bar.set_state({})
            assert not bar._planned_groups[0]["items"][1]["enabled"]

            def search(label):
                if toolkit == "gtk4":
                    bar.search.set_text(label)
                    bar.search.emit("activate")
                else:
                    bar.search.setText(label)
                    bar.search.returnPressed.emit()

            search("Archive")
            assert len(events) == 2 * i
            search("Verify")
            bar.set_state({"completed.verify": True})
            search("Archive")
            assert events == expected * (i + 1)
    db.close()
    print(
        "Pinned inventory: Verify → Archive with prerequisite enforced on 3 browser, 3 GTK, 3 Qt presentations and a bounded terminal"
    )
