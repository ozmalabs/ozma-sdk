"""Run one revision-bound program through browser, GTK, Qt and plain text."""

import json
import os
import resource as usage
import sqlite3
import tempfile
import time
from pathlib import Path

from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_ro import Image, export
from ozma_sdk.program_layout import presentation, projection
from ozma_sdk.program_native import ProgramBar
from ozma_sdk.program_settings import LayoutSettings
from ozma_sdk.program_terminal import TerminalProgram
from ozma_sdk.program_transition import SCHEMA, TransitionOwner
from ozma_sdk.widget_intent import compile_tree, validate_records
from playwright.sync_api import expect, sync_playwright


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
            "verify": {"shortcut": "v"},
            "archive": {"shortcut": "a"},
        },
        transitions=dict(
            schema=SCHEMA,
            domains={
                "status": ["new", "verified", "archived"],
                "storage": ["active", "sealed"],
            },
            initial=dict(status="new", storage="active"),
            forbidden=[dict(status="archived", storage="active")],
            transitions={
                "verify": {
                    "when": {"status": "new"},
                    "set": {"status": "verified"},
                    "invalidate": [],
                },
                "archive": {
                    "when": {"status": "verified"},
                    "set": {"status": "archived", "storage": "sealed"},
                    "invalidate": [],
                },
            },
        ),
        resources={
            "verification": dict(
                domain="Inventory", producer="verify", consumers=["archive"]
            )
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
    cpu = time.process_time()
    records = packaged()
    sandbox = tempfile.TemporaryDirectory()
    database = Path(sandbox.name) / "transactions.db"
    times = []

    def owner(db):
        return TransitionOwner(
            db, records, lambda session: session, lambda actor, op: actor == subject
        )

    def facts():
        connection = sqlite3.connect(database)
        try:
            return owner(connection).read(subject)["facts"]
        finally:
            connection.close()

    def run(request):
        started = time.perf_counter()
        with sqlite3.connect(database) as connection:
            ok = owner(connection).execute(
                subject,
                request,
                expected_version={"verify": 0, "archive": 1}[request["control"]],
            )
        connection.close()
        with sqlite3.connect(database) as reopened:
            state = owner(reopened).read(subject)
            assert state["state"]["status"] == (
                "verified" if request["control"] == "verify" else "archived"
            )
            assert owner(reopened).receipt_count(subject) == state["version"]
            assert state["state"]["storage"] == (
                "active" if state["version"] == 1 else "sealed"
            )
        reopened.close()
        assert ok
        times.append(time.perf_counter() - started)
        return True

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
        page.expose_function("executeInventory", run)
        subject = "browser-native"
        page.evaluate(
            """({records,projection})=>{window.events=[];window.ui=ozmaCommandBar.present(document.querySelector('main'),records,{projection,profile:'mobile',onLayout:saveLayout,authorize:()=>true,confirm:()=>true,dispatch:async r=>{await executeInventory(r);events.push(r.task.operation);return true;}})}""",
            dict(records=records, projection=projection(records, facts())),
        )
        for i, mode in enumerate(modes):
            subject = "browser-" + mode
            page.get_by_label("Suite layout").select_option(mode)
            page.evaluate("p=>ui.setProjection(p)", projection(records, facts()))
            expect(page.locator("[data-command=archive]")).to_be_disabled()
            page.get_by_label("Find command").press("Alt+Shift+a")
            assert page.evaluate("events.length") == 2 * i
            page.get_by_label("Find command").press("Alt+Shift+v")
            page.wait_for_function("n=>events.length===n", arg=2 * i + 1, timeout=5000)
            page.evaluate(
                "p=>ui.setProjection(p)",
                projection(records, facts()),
            )
            if mode == "docs":
                page.locator("summary").click()
            page.get_by_role("button", name="Archive", exact=True).click()
            page.wait_for_function("n=>events.length===n", arg=2 * i + 2, timeout=5000)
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
            dispatch=lambda r: (
                run(r) and (events.append(r["task"]["operation"]) or True)
            ),
        )
        if toolkit == "terminal":
            subject = "terminal"
            ui = TerminalProgram(records, state=facts(), **opts)
            assert "Inventory" in ui.render(24, 4)
            assert not ui.invoke("archive")
            assert ui.invoke("verify")
            ui.set_state(facts())
            ui.render()
            assert ui.invoke("archive")
            assert events == expected
            continue
        bar = ProgramBar(
            toolkit, records, preference=settings.read("token")["layout"], **opts
        )
        assert bar.layout == "docs"
        for i, mode in enumerate(modes):
            subject = toolkit + "-" + mode
            bar.set_layout(mode)
            bar.set_state(facts())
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
            bar.set_state(facts())
            search("Archive")
            assert events == expected * (i + 1)
    db.close()
    assert len(times) == 20
    metrics = {
        "max_ms": max(times) * 1000,
        "cpu_seconds": time.process_time() - cpu,
        "rss_kib": usage.getrusage(usage.RUSAGE_SELF).ru_maxrss,
        "sqlite_bytes": database.stat().st_size,
    }
    if "OZMA_PROGRAM_BUDGET" in os.environ:
        budget = json.loads(os.environ["OZMA_PROGRAM_BUDGET"])
        if (
            type(budget) != dict
            or set(budget) != set(metrics)
            or any(
                type(v) not in (float, int) or not 0 < v < 1e15 for v in budget.values()
            )
        ):
            raise ValueError("expected four positive program budgets")
        exceeded = [k for k, v in metrics.items() if v > budget[k]]
        if exceeded:
            raise RuntimeError("program budget exceeded: " + ",".join(exceeded))
    print(
        "20 committed transitions; max commit + reopen ms:",
        round(max(times) * 1000, 2),
        "SQLite bytes:",
        database.stat().st_size,
    )
    print(
        "Driver CPU seconds:",
        round(metrics["cpu_seconds"], 3),
        "peak RSS KiB:",
        usage.getrusage(usage.RUSAGE_SELF).ru_maxrss,
    )
    sandbox.cleanup()
    print(
        "Pinned inventory: Verify → Archive with prerequisite enforced on 3 browser, 3 GTK, 3 Qt presentations and a bounded terminal"
    )
