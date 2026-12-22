"""Inspect pinned plans in two real clients. Run under Xvfb on a headless host."""

import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from playwright.sync_api import sync_playwright, expect
from ozma_sdk.delivery import init, Host, admit, bundle
from ozma_sdk.delivery_intent import ROLES, verify, resolve_commands, DOCUMENTS
from ozma_sdk.command_bar import build
from ozma_sdk.document_workspace import document_controls
from ozma_sdk.delivery_desktop import window, Gtk, WebKit
from gi.repository import GLib


def desktop(url, creds, checks, out):
    from PIL import ImageGrab

    gtk = Gtk.Application.get_default()
    if gtk is None:
        gtk = Gtk.Application()
        gtk.register(None)
    view = window(gtk, url)

    def auth(_, req):
        if req.get_host() != "127.0.0.1" or req.is_retry():
            return False
        req.authenticate(
            WebKit.Credential.new(
                "alice", creds["alice"], WebKit.CredentialPersistence.FOR_SESSION
            )
        )
        return True

    view.connect("authenticate", auth)
    view.get_settings().set_enable_write_console_messages_to_stdout(True)
    initial = GLib.MainLoop()
    view.connect(
        "load-changed",
        lambda _, event: initial.quit() if event == WebKit.LoadEvent.FINISHED else None,
    )
    view.load_uri(url)
    GLib.timeout_add_seconds(15, initial.quit)
    initial.run()

    def until(script):
        loop = GLib.MainLoop()
        result = []

        def done(view, task, *_):
            try:
                ok = view.evaluate_javascript_finish(task).to_boolean()
            except GLib.Error:
                ok = False
            if ok:
                result.append(True)
                loop.quit()
            elif not result:
                GLib.timeout_add(100, attempt)

        def attempt():
            view.evaluate_javascript(script, -1, None, None, None, done, None)
            return False

        timer = GLib.timeout_add_seconds(10, loop.quit)
        attempt()
        loop.run()
        if not result:
            ImageGrab.grab(bbox=(0, 0, 1100, 720), xdisplay="").save(
                out / "failure.png"
            )
            raise RuntimeError(script)
        GLib.source_remove(timer)

    for name, title, probe, commands in checks:
        until(
            f"""(()=>{{const b=[...document.querySelectorAll('.oz-sidebar button')].find(b=>b.textContent==={json.dumps(title)});if(!b||b.closest('[inert]'))return false;b.click();return true}})()"""
        )
        if name == "admin":
            until(
                "(()=>{let b=document.querySelector('.oa-tabs button:nth-child(4)');if(!b)return false;b.click();return true})()"
            )
        until(probe)
        if name == 'writer':
            until("""(()=>{
              const picker=document.querySelector('.oz-layout-choice');
              const editor=document.querySelector('.oz-paper');
              if(!picker || !editor || editor.closest('[inert]'))return false;
              const change=value=>{picker.value=value;picker.dispatchEvent(new Event('change'));};
              change('office');
              const ribbon=document.querySelector('.oz-ribbon [data-action=bold]');
              const ok=ribbon && ribbon.getBoundingClientRect().width>0;
              const sample={runs:[{tag:'p',children:[{text:'first'}]},{tag:'p',children:[{text:'second'}]}]};
              const styled=window.ozmaWriterEdit(sample,{type:'align-center',start:0,end:11});
              if(!styled.runs.every(r=>r.align==='center') || sample.runs[0].align)return false;
              const proposed=window.ozmaSuggest(sample,{type:'suggest',start:0,end:5,replacement:'changed',author:'fixture'});
              if(proposed.suggestions[0].quote!=='first')return false;
              change('docs');
              const finder=document.querySelector('.oz-tool-finder');
              const found=finder && finder.getBoundingClientRect().width>0;
              change('native');
              return ok && found && document.querySelector('.oz-paper')===editor;
            })()""")
        if name == "project":
            until("document.querySelector('.oz-readings dd')?.textContent==='42'")
            until(
                "(()=>{const b=document.querySelectorAll('.oz-surfaces button')[1];if(!b||b.closest('[inert]'))return false;b.click();return true})()"
            )
            until("document.querySelector('[aria-label=\"Cell A1\"]')?.value==='42'")
        if commands:
            until(
                f"""JSON.stringify([...document.querySelectorAll('[data-command]')].map(b=>[b.dataset.command,b.textContent]))===JSON.stringify({json.dumps(commands)})"""
            )
        loop = GLib.MainLoop()
        GLib.timeout_add(160, loop.quit)
        loop.run()
        ImageGrab.grab(bbox=(0, 0, 1100, 720), xdisplay="").save(
            out / f"{name}-desktop.png"
        )
        if name == "quantity":
            until(
                "document.querySelector('.oz-readings dd')?.textContent==='Unavailable' && document.querySelectorAll('.oz-readings dd')[1]?.textContent==='125 cases'"
            )
            ImageGrab.grab(bbox=(0, 0, 1100, 720), xdisplay="").save(
                out / "expired-desktop.png"
            )
        if name == "notes":
            until(
                """(()=>{const area=document.querySelector('.oz-editor'); if(area.value!=='Inspect notes from Chromium')return false;area.value='Saved from desktop';area.dispatchEvent(new Event('input'));return true})()"""
            )
            until(
                """document.querySelector('.oz-save-status').textContent==='Saved' """
            )
    view.get_root().close()


SDK = Path(__file__).resolve().parents[1]
COMPOSED = {
    a["id"]: a["role"]
    for a in json.loads((SDK / "examples/delivery/documents.json").read_text())
}
SURFACES = {**ROLES, **COMPOSED}
SCHEMAS = {
    key: Draft202012Validator(
        json.loads(
            (SDK / "spec/schemas/display" / f"{file}-draft-1.schema.json").read_text()
        )
    )
    for key, file in [("application", "application"), ("intent", "interface-intent")]
}


def fixture(root):
    init(root, 10)
    with Host(root, 0):
        pass
    for name in ("office", "draw", "admin", "documents", "project"):
        apps = json.loads((SDK / f"examples/delivery/{name}.json").read_text())
        if name == "documents":
            schema = Draft202012Validator(
                json.loads(
                    (
                        SDK / "spec/schemas/display/delivery-document-v1.schema.json"
                    ).read_text()
                )
            )
            for source in apps:
                schema.validate(source)
        image = root.parent / name
        pin = bundle(image, apps)["pin"]
        admit(
            root,
            image,
            pin,
            [a["id"] for a in apps],
            ["alice"],
            capabilities=set(ROLES) | {"document", "workspace"},
        )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ozma_sdk.delivery",
            "admin-policy",
            root,
            "--user",
            "alice",
        ],
        check=True,
    )
    with sqlite3.connect(root / "host.sqlite") as db:
        for name in SURFACES.keys() - {"admin"}:
            marker = "Inspect " + name
            data = {
                "writer": {"runs": [{"text": marker}]},
                "sheets": {"cells": [[marker]]},
                "slides": {
                    "slides": [
                        {
                            "title": marker,
                            "body": "Shared content",
                            "background": "#ffffff",
                            "accent": "#006655",
                        }
                    ]
                },
                "canvas": {
                    "items": [
                        {
                            "id": "a",
                            "type": "text",
                            "x": 60,
                            "y": 60,
                            "w": 200,
                            "h": 50,
                            "text": marker,
                            "fill": "#006655",
                            "visible": True,
                        }
                    ]
                },
                "draw": {
                    "nodes": [
                        {
                            "id": "a",
                            "label": marker,
                            "x": 80,
                            "y": 80,
                            "w": 160,
                            "h": 70,
                        }
                    ],
                    "edges": [],
                },
            }
            if name in COMPOSED:
                data[name] = data["writer"]
            value = (
                json.dumps({"files": [{"name": marker, "data": data[name]}]})
                if name in data
                else json.dumps([{"label": marker, "value": "2026-12-22"}])
                if name in ("contacts", "calendar")
                else marker
            )
            db.execute(
                "INSERT OR REPLACE INTO state VALUES(?,?,1,?)", ("alice", name, value)
            )


def check(root, url, peer_url, out):
    creds = json.loads((root / "accounts.json").read_text())
    port = urlsplit(url).port

    def api(path, body=None, method=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(
                method or ("POST" if body else "GET"),
                path,
                json.dumps(body) if body else None,
                {
                    "Authorization": "Basic "
                    + base64.b64encode(("alice:" + creds["alice"]).encode()).decode(),
                    "Content-Type": "application/json",
                    "X-Ozma-Action": "1",
                },
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError((path, response.status))
            return json.loads(response.read())
        finally:
            conn.close()

    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    checks = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        context = b.new_context(
            http_credentials={"username": "alice", "password": creds["alice"]},
            viewport={"width": 1100, "height": 720},
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{port}/login")
        for name in sorted(SURFACES):
            plan = api("/plan?app=" + name)
            app = plan["app"]
            for key, schema in SCHEMAS.items():
                schema.validate(app[key])
            role, operation = verify(app)
            assert name == app["id"] and role == SURFACES[name]
            path = "/invoke/admin" if operation == "overview" else "/state/" + name
            args = (
                dict(
                    operation=operation,
                    args={},
                    principal="alice",
                    revision=plan["revision"],
                )
                if operation == "overview"
                else None
            )
            value = api(path, args)
            with (
                page.expect_response(lambda r: r.url.endswith(path)) as read,
                page.expect_response(
                    lambda r: "/plan?" in r.url and "app=" + name in r.url
                ) as load,
            ):
                page.locator(".oz-sidebar").get_by_text(
                    app["title"], exact=True
                ).click()
            web = load.value.json()
            assert (plan["pin"], plan["revision"], app) == (
                web["pin"],
                web["revision"],
                web["app"],
            )
            assert read.value.ok
            observed = read.value.json()
            if args:
                assert observed["apps"] == value["apps"]
                page.locator(".oa-tabs").get_by_text("Applications").click()
                expect(page.locator(".oa-body")).to_contain_text("Writer")
            else:
                assert observed == value
                expect(
                    page.locator(".oz-editor,.oz-records,.oz-office-status").first
                ).to_be_visible()
            expect(page.locator('[data-intent="delivery-inspect"]')).to_be_visible()
            marker = "Writer" if args else "Inspect " + name
            probe = f"""(()=>{{const el=document.querySelector('[data-intent="delivery-inspect"]'),marker={json.dumps(marker)};return !!el && (el.innerText.includes(marker)||[...el.querySelectorAll('input,textarea,select')].some(e=>e.value===marker||e.selectedOptions?.[0]?.text===marker))}})()"""
            page.wait_for_function(probe, timeout=5000)
            page.screenshot(path=out / f"{name}-web.png")
            commands = []
            if name in DOCUMENTS or name in COMPOSED:
                groups = resolve_commands(app)
                commands = [
                    [c["id"], c["label"]] for g in groups for c in g["commands"]
                ]
                assert (
                    commands
                    and page.locator("[data-command]").evaluate_all(
                        "bs=>bs.map(b=>[b.dataset.command,b.textContent])"
                    )
                    == commands
                )
                # GTK buttons consume exactly the same records without a WebView.
                events = []
                pending = []
                handlers = {k: lambda key=k: events.append(key) for k, _ in commands}
                bar, buttons = build(
                    groups, handlers, lambda cmd, accept: pending.append(accept)
                )
                assert [[k, b.get_label()] for k, b in buttons.items()] == commands
                for key, button in buttons.items():
                    button.emit("clicked")
                    if key == "delete":
                        assert key not in events
                        pending[0]()
                        pending[0]()
                assert events == list(buttons)
            checks.append((name, app["title"], probe, commands))
            if name == "notes":
                with page.expect_response(
                    lambda r: (
                        r.url.endswith("/state/notes") and r.request.method == "PUT"
                    )
                ) as write:
                    page.locator(".oz-editor").fill("Inspect notes from Chromium")
                assert write.value.ok
                expect(page.locator(".oz-save-status")).to_have_text("Saved")
            print(name, operation, plan["pin"][:12], flush=True)
        project = api("/plan?app=project")
        offer_schema = Draft202012Validator(
            json.loads(
                (
                    SDK / "spec/schemas/display/workspace-offers-v1.schema.json"
                ).read_text()
            )
        )
        for surface in project["workspace"]["surfaces"]:
            offer_schema.validate(
                api("/plan?app=project&surface=" + surface["id"] + "&view=offers")
            )
        from ozma_sdk.document_workspace import surface_selector

        selections = []
        native_nav, native_buttons = surface_selector(
            project["workspace"], selections.append
        )
        native_buttons["budget"].emit("clicked")
        assert selections == ["budget"]
        for key, schema in SCHEMAS.items():
            schema.validate(project["workspace"][key])
            schema.validate(project["app"][key])
        page.locator("aside.oz-sidebar").get_by_text("Project Workspace").click()
        nav = page.locator(".oz-surfaces")
        expect(nav.locator("button")).to_have_count(4)
        expect(nav.locator("button")).to_have_text(
            [b.get_label() for b in native_buttons.values()]
        )
        page.locator(".oz-paper").fill("Shared overview")
        nav.get_by_text("Budget").click()
        cell = page.get_by_label("Cell A1", exact=True)
        cell.fill("42")
        cell.press("Enter")
        nav.get_by_text("Overview").click()
        expect(page.locator(".oz-paper")).to_have_text("Shared overview")
        expect(page.locator(".oz-readings dd")).to_have_text(["42", "0"])
        from ozma_sdk.document_workspace import linked_values

        native_readings = linked_values(api("/plan?app=project"))
        assert (
            native_readings.get_first_child().get_text()
            == "Budget · A1: 42 · At open · v1"
        )
        nav.get_by_text("Design").click()
        page.get_by_role("button", name="Rectangle", exact=True).click()
        nav.get_by_text("Briefing").click()
        expect(nav.locator(".active")).to_have_text("Briefing")
        expect(page.locator(".oz-readings dd")).to_have_text(["42", "1"])
        page.get_by_role("button", name="＋ Add slide").click()
        nav.get_by_text("Overview").click()
        expect(page.locator(".oz-paper")).to_have_text("Shared overview")
        expect(page.locator(".oz-readings dd")).to_have_text(["42", "2"])
        assert (
            linked_values(api("/plan?app=project")).get_last_child().get_text()
            == "Briefing slides: 2 · At open · v1"
        )
        page.screenshot(path=out / "project-web.png")
        # A target's offline grant must never retain the source's reading.
        page.locator(".oz-actions summary").first.click()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_text("Keep offline", exact=True).click()
        expect(page.get_by_text("Remove device copy", exact=True)).to_have_count(1)
        cached = page.evaluate("ozmaOffline.lastCollection()")
        assert cached["app"]["id"] == project["app"]["id"] and "readings" not in cached
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator(".oz-actions summary").first.click()
        page.get_by_text("Remove device copy", exact=True).click()
        expect(page.get_by_text("Keep offline", exact=True)).to_have_count(1)
        for surface in ("overview", "budget", "design", "briefing"):
            plan = api("/plan?app=project&surface=" + surface)
            verify(plan["app"])
            assert api("/state/" + plan["app"]["id"])["version"] == 1
        checks.append(
            (
                "project",
                "Project Workspace",
                "document.querySelector('.oz-paper')?.innerText.trim()==='Shared overview'",
                [],
            )
        )
        desktop(f"http://127.0.0.1:{port}/login", creds, checks, out)
        second = b.new_page(
            http_credentials={"username": "alice", "password": creds["alice"]}
        )
        # Separate process and origin: neither BroadcastChannel nor the
        # delivery process's in-memory channel can wake the first client.
        second.goto(peer_url.rstrip("/") + "/login")
        second.locator("aside.oz-sidebar").get_by_text("Project Workspace").click()
        second.locator(".oz-surfaces").get_by_text("Budget").click()
        other_cell = second.get_by_label("Cell A1", exact=True)
        expect(other_cell).to_have_value("42")
        other_cell.fill("58")
        other_cell.press("Enter")
        expect(page.locator(".oz-readings dd").first).to_have_text("58", timeout=4000)
        second.close()
        # A second writer changes Budget while Overview stays mounted.
        source = api("/plan?app=project&surface=budget")
        path = "/state/" + source["app"]["id"]
        old = api(path)
        collection = json.loads(old["value"])
        collection["files"][0]["data"]["cells"][0][0] = "73"
        paper = page.locator(".oz-paper")
        original = paper.element_handle()
        # Keep an unsaved edit through the refresh by delaying the owner receipt.
        page.evaluate("""() => {
            const original = window.fetch;
            const gate = new Promise(resolve => window.releaseWrite = resolve);
            window.fetch = async (...args) => {
                if (args[1]?.method === 'PUT') {
                    window.fetch = original;
                    document.body.dataset.holdingWrite = 'true';
                    await gate;
                }
                return original(...args);
            };
        }""")
        paper.fill("Still editing")
        expect(page.locator("body")).to_have_attribute("data-holding-write", "true")
        with page.expect_response(
            lambda r: (
                "watch=1" in r.url
                and r.status == 200
                and r.headers.get("x-ozma-watch") == "resume"
            ),
            timeout=4000,
        ):
            api(
                path,
                dict(
                    principal="alice",
                    revision=source["revision"],
                    version=old["version"],
                    value=json.dumps(collection),
                ),
                "PUT",
            )
        expect(page.locator(".oz-readings dd")).to_have_text(["73", "2"], timeout=4000)
        assert original.evaluate("node => node.isConnected")
        expect(paper).to_have_text("Still editing")
        page.evaluate("window.releaseWrite()")
        expect(page.locator(".oz-office-status")).to_have_text("Saved")
        reading = page.locator(".oz-readings dd").first.element_handle()
        with page.expect_response(
            lambda r: (
                "view=readings" in r.url and "since=" in r.url and r.status == 204
            ),
            timeout=16000,
        ):
            pass
        assert reading.evaluate('node => node.isConnected && node.textContent === "73"')
        page.context.set_offline(True)
        expect(page.locator(".oz-readings dd")).to_have_count(0)
        page.context.set_offline(False)
        expect(page.locator(".oz-readings dd")).to_have_text(["73", "2"])
        with sqlite3.connect(root / "host.sqlite") as db:
            db.execute(
                "DELETE FROM grants WHERE name=? AND app=?",
                ("alice", source["app"]["id"]),
            )
        expect(page.locator(".oz-readings dd")).to_have_text(["2"], timeout=16000)
        expect(paper).to_have_text("Still editing")
        page.locator(".oz-sidebar").get_by_text("Notes", exact=True).click()
        expect(page.locator(".oz-editor")).to_have_value("Saved from desktop")
        assert api("/state/notes")["version"] == 3
        # Exercise the shared workspace in native GTK, without a WebView.
        for name in sorted(DOCUMENTS | COMPOSED.keys()):
            plan = api("/plan?app=" + name)
            path = "/state/" + name
            before = api(path)
            changes = []
            consents = []
            writes = []

            def persist(payload, complete):
                result = api(
                    path,
                    dict(
                        principal="alice",
                        revision=plan["revision"],
                        version=before["version"],
                        value=payload,
                    ),
                    "PUT",
                )
                writes.append(result["version"])
                complete(True)

            header, buttons, dispatch = document_controls(
                plan["app"],
                before["value"],
                persist,
                lambda cmd, accept: consents.append(accept),
                changes.append,
            )
            buttons["new"].emit("clicked")
            assert header.status.get_text() == "Unsaved changes"
            buttons["delete"].emit("clicked")
            header.picker.set_selected(0)
            header.picker.set_selected(1)
            consents[0]()
            header.picker.set_selected(0)
            assert (
                len(changes[-1]["documents"]) == 2 and changes[-1]["data"] is not None
            )
            assert not writes
            header.picker.set_selected(1)
            dispatch(
                dict(type="rename", id=changes[-1]["selected"], name="Created in GTK")
            )
            assert not buttons["commit"].get_visible()
            loop = GLib.MainLoop()

            def check_saved():
                if writes:
                    loop.quit()
                    return False
                return True

            GLib.timeout_add(25, check_saved)
            deadline = GLib.timeout_add_seconds(5, loop.quit)
            loop.run()
            if writes:
                GLib.source_remove(deadline)
            assert (
                writes == [before["version"] + 1]
                and header.status.get_text() == "Saved"
            )
            page.locator(".oz-sidebar").get_by_text(
                plan["app"]["title"], exact=True
            ).click()
            picker = page.get_by_label("Switch document")
            expect(picker.locator("option")).to_have_text(
                ["Inspect " + name, "Created in GTK"]
            )
            picker.select_option(index=1)
            expect(page.locator(".oz-office-status")).to_have_text("Saved")
            if name in COMPOSED:
                assert api(path)["version"] == before["version"] + 1
                page.locator(".oz-paper").fill("Private " + name)
                expect(page.locator(".oz-office-status")).to_have_text("Saved")
        for name in COMPOSED:
            value = api("/state/" + name)
            assert value["version"] == 3, value
            saved = json.loads(value["value"])["files"]
            assert saved[0]["name"] == "Inspect " + name
            with page.expect_response(lambda r: r.url.endswith("/state/" + name)):
                page.locator(".oz-sidebar").get_by_text(
                    api("/plan?app=" + name)["app"]["title"], exact=True
                ).click()
            expect(
                page.get_by_label("Switch document").locator("option").first
            ).to_have_text("Inspect " + name)
            page.get_by_label("Switch document").select_option(index=1)
            expect(page.locator(".oz-paper")).to_have_text("Private " + name)
        assert not errors, errors
        b.close()


def check_routing(owner, origin, budget, budget_url, out):
    from ozma_sdk.workspace_access import issue, revoke
    from ozma_sdk.document_workspace import linked_values

    consumer = owner.parent / "independent"
    init(consumer, 10)
    project = owner.parent / "funded-project.ozro"
    pin = bundle(
        project, json.loads((SDK / "examples/delivery/funded-project.json").read_text())
    )["pin"]
    admit(
        consumer,
        project,
        pin,
        ["project"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    from ozma_sdk.delivery import stage_provider

    studio = owner.parent / "studio.ozro"
    studio_pin = bundle(
        studio, json.loads((SDK / "examples/delivery/studio.json").read_text())
    )["pin"]
    admit(
        owner,
        studio,
        studio_pin,
        ["studio"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    stage_provider(consumer, studio, studio_pin, "studio")

    def install(root, name):
        image = owner.parent / (name + ".ozro")
        definition = [
            a
            for a in json.loads(
                (SDK / "examples/delivery/published-operations.json").read_text()
            )
            if a["id"] == name
        ]
        definition[0]["bindings"][0]["measure"]["freshness"]["maxAgeMs"] = 7000
        if name == "operations":
            definition[0]["refreshMs"] = 5000
        pin = bundle(image, definition)["pin"]
        admit(
            root, image, pin, [name], ["alice"], capabilities=["workspace", "document"]
        )
        return image, pin

    _, operations_pin = install(consumer, "operations")
    watch_image = owner.parent / "freezer-watch.ozro"
    watch_pin = bundle(
        watch_image,
        json.loads((SDK / "examples/delivery/temperature-queue.json").read_text()),
    )["pin"]
    admit(
        consumer,
        watch_image,
        watch_pin,
        ["freezer-queue"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    _, watch_token = issue(
        consumer, "alice", "freezer-queue", "overview", "air", 180, publish=True
    )
    from ozma_sdk.incidents import set_ack, set_response

    queue_scope = (consumer, "alice", "freezer-queue", "excursion")
    set_ack(*queue_scope, True)
    set_response(*queue_scope, True)
    from ozma_sdk import maintenance_dispatch as dispatch

    dispatch_image = owner.parent / "dispatch.ozro"
    dispatch_pin = bundle(
        dispatch_image,
        json.loads((SDK / "examples/delivery/temperature-dispatch.json").read_text()),
    )["pin"]
    admit(
        consumer,
        dispatch_image,
        dispatch_pin,
        ["freezer-dispatch"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    dispatch_scope = (consumer, "alice", "freezer-dispatch", "excursion")
    set_response(*dispatch_scope, True)
    for role in ("control", "execute"):
        dispatch.grant(*dispatch_scope, role, True)
    _, dispatch_token = issue(
        consumer, "alice", "freezer-dispatch", "overview", "air", 180, publish=True
    )
    conditions = owner.parent / "conditions.ozro"
    condition_pin = bundle(
        conditions,
        json.loads((SDK / "examples/delivery/temperature-conditions.json").read_text()),
    )["pin"]
    admit(
        consumer,
        conditions,
        condition_pin,
        ["temperature-conditions"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    _, condition_token = issue(
        consumer,
        "alice",
        "temperature-conditions",
        "overview",
        "air",
        180,
        publish=True,
    )
    monitor = owner.parent / "monitor.ozro"
    definition = json.loads(
        (SDK / "examples/delivery/temperature-window.json").read_text()
    )
    for b in definition[0]["bindings"]:
        b["measure"]["freshness"]["maxAgeMs"] = 90000
    monitor_pin = bundle(monitor, definition)["pin"]
    admit(
        consumer,
        monitor,
        monitor_pin,
        ["temperature-window"],
        ["alice"],
        capabilities=["workspace", "document"],
    )
    _, monitor_token = issue(
        consumer, "alice", "temperature-window", "overview", "air", 180, publish=True
    )
    cold, cold_pin = install(owner, "cold-store")
    stage_provider(consumer, cold, cold_pin, "cold-store")
    _, air_token = issue(owner, "alice", "cold-store", "report", "air", 180)
    air_secret = consumer / "air.token"
    air_secret.touch(mode=0o600)
    air_secret.write_text(air_token)
    handle, token = issue(owner, "alice", "studio", "review", "published-slides", 120)
    secret = consumer / "slides.token"
    secret.touch(mode=0o600)
    secret.write_text(token)
    with sqlite3.connect(budget / "host.sqlite") as db:
        finance_pin = db.execute("SELECT pin FROM apps WHERE id='finance'").fetchone()[
            0
        ]
    stage_provider(consumer, budget / (finance_pin + ".ozro"), finance_pin, "finance")
    _, budget_token = issue(budget, "alice", "finance", "report", "allocation", 120)
    budget_secret = consumer / "budget.token"
    budget_secret.touch(mode=0o600)
    budget_secret.write_text(budget_token)
    budget_password = json.loads((budget / "accounts.json").read_text())["alice"]
    headers = {
        "Authorization": "Basic "
        + base64.b64encode(("alice:" + budget_password).encode()).decode(),
        "Content-Type": "application/json",
        "X-Ozma-Action": "1",
    }

    def owner_request(method, path, body=None, endpoint=budget_url, auth=None):
        conn = http.client.HTTPConnection(
            "127.0.0.1", urlsplit(endpoint).port, timeout=5
        )
        try:
            conn.request(
                method,
                path,
                json.dumps(body) if body is not None else None,
                auth or headers,
            )
            response = conn.getresponse()
            assert response.status == 200
            return json.loads(response.read())
        finally:
            conn.close()

    source = owner_request("GET", "/plan?app=finance&surface=ledger")
    owner_request(
        "PUT",
        "/state/" + source["app"]["id"],
        dict(
            principal="alice",
            revision=source["revision"],
            version=0,
            value=json.dumps(
                {
                    "files": [
                        dict(
                            name="Budget",
                            slot="primary",
                            data={"cells": [[], ["", "7300.50"]]},
                        )
                    ]
                }
            ),
        ),
    )
    password = json.loads((owner / "accounts.json").read_text())["alice"]
    headers["Authorization"] = (
        "Basic " + base64.b64encode(("alice:" + password).encode()).decode()
    )
    import time

    _, publish_token = issue(
        owner, "alice", "cold-store", "report", "air", 180, publish=True
    )
    owner_headers = dict(headers, Authorization="Bearer " + publish_token)

    def publish(version, value):
        result = owner_request(
            "POST",
            "/observations",
            dict(
                publisher="freezer-3-probe",
                observedAtMs=time.time_ns() // 1000000,
                quality="good",
                value=value,
            ),
            endpoint=origin,
            auth=owner_headers,
        )
        assert result == {"version": version + 1}

    decks = owner_request("GET", "/plan?app=studio&surface=decks", endpoint=origin)
    owner_request(
        "PUT",
        "/state/" + decks["app"]["id"],
        dict(
            principal="alice",
            revision=decks["revision"],
            version=0,
            value=json.dumps(
                {"files": [dict(name="Launch", data={"slides": [{}, {}]})]}
            ),
        ),
        endpoint=origin,
    )
    config = consumer / "routes.json"
    config.write_text(
        json.dumps(
            dict(
                schema="org.ozma.workspace-routes/1",
                routes=[
                    dict(
                        principal="alice",
                        workspace="operations",
                        surface="overview",
                        binding="temperature",
                        pin=operations_pin,
                        provider=dict(
                            workspace="cold-store",
                            surface="report",
                            binding="air",
                            pin=cold_pin,
                        ),
                        origin=origin.rstrip("/"),
                        tokenFile=air_secret.name,
                        maxBytes=8192,
                    ),
                    dict(
                        principal="alice",
                        workspace="project",
                        surface="overview",
                        binding="budget-total",
                        provider=dict(
                            workspace="finance",
                            surface="report",
                            binding="allocation",
                            pin=finance_pin,
                        ),
                        origin=budget_url.rstrip("/"),
                        tokenFile=budget_secret.name,
                        maxBytes=8192,
                        pin=pin,
                    ),
                    dict(
                        principal="alice",
                        workspace="project",
                        surface="overview",
                        binding="slides",
                        provider=dict(
                            workspace="studio",
                            surface="review",
                            binding="published-slides",
                            pin=studio_pin,
                        ),
                        origin=origin.rstrip("/"),
                        tokenFile=secret.name,
                        maxBytes=8192,
                        pin=pin,
                    ),
                ],
            )
        )
    )
    Draft202012Validator(
        json.loads(
            (SDK / "spec/schemas/display/workspace-routes-v1.schema.json").read_text()
        )
    ).validate(json.loads(config.read_text()))
    creds = json.loads((consumer / "accounts.json").read_text())
    with Host(consumer, 0):
        pass  # Bootstrap the disposable host schema before starting Rust.
    with subprocess.Popen(
        [
            os.environ["OZMA_NATIVE_DELIVERY"],
            consumer,
            "0",
            "--workspace-routes",
            config,
        ],
        stdout=subprocess.PIPE,
        text=True,
    ) as host:
        try:
            url = json.loads(host.stdout.readline())["url"].rstrip("/")
            headers["Authorization"] = (
                "Basic "
                + base64.b64encode(("alice:" + creds["alice"]).encode()).decode()
            )
            inventory = owner_request(
                "GET", "/plan?app=operations&surface=inventory", endpoint=url
            )
            owner_request(
                "PUT",
                "/state/" + inventory["app"]["id"],
                dict(
                    principal="alice",
                    revision=inventory["revision"],
                    version=0,
                    value=json.dumps(
                        {
                            "files": [
                                dict(
                                    name="Inventory",
                                    slot="primary",
                                    data={"cells": [["", "125"]]},
                                )
                            ]
                        }
                    ),
                ),
                endpoint=url,
            )
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
                page = browser.new_page(
                    http_credentials={"username": "alice", "password": creds["alice"]}
                )
                page.goto(url + "/login")
                page.locator("aside.oz-sidebar").get_by_text(
                    "Project Workspace"
                ).click()
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["AUD 7300.50 · 2026-Q4", "2"]
                )
                expect(page.locator(".oz-readings small").last).to_have_text(
                    "Remote · v1"
                )
                plan = page.evaluate(
                    "async () => (await fetch('/plan?app=project')).json()"
                )
                assert (
                    token not in json.dumps(plan)
                    and budget_token not in json.dumps(plan)
                    and linked_values(plan).get_first_child().get_text()
                    == "Approved budget: AUD 7300.50 · 2026-Q4 · Remote · v1"
                    and linked_values(plan).get_last_child().get_text()
                    == "Briefing slides: 2 · Remote · v1"
                )
                page.screenshot(path=out / "remote-web.png")
                page.locator("aside.oz-sidebar").get_by_text("Cold Room").click()
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["Unavailable"] * 4
                )
                stamp = time.time_ns() // 1000000 - 1000
                for i, value in enumerate(["-18.00", "-17.00", "-19.00", "-16.00"]):
                    owner_request(
                        "POST",
                        "/observations",
                        dict(
                            publisher="freezer-3-probe",
                            observedAtMs=stamp + i - (56000 if i == 0 else 0),
                            quality="good",
                            value=value,
                        ),
                        endpoint=url,
                        auth=dict(headers, Authorization="Bearer " + monitor_token),
                    )
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-16.00 Cel", "-19.00 Cel", "-16.00 Cel", "-17.50 Cel"]
                )
                summary = page.evaluate(
                    "async () => (await fetch('/plan?app=temperature-window')).json()"
                )
                assert (
                    "-17.50 Cel" in linked_values(summary).get_last_child().get_text()
                )
                page.screenshot(path=out / "history-web.png")
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-16.00 Cel", "-19.00 Cel", "-16.00 Cel", "-17.33 Cel"],
                    timeout=8500,
                )
                page.screenshot(path=out / "window-web.png")
                page.locator("aside.oz-sidebar").get_by_text("Freezer Checks").click()
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["Unavailable"] * 3
                )
                now = time.time_ns() // 1000000

                def publish_sample(age, value, credential=condition_token):
                    owner_request(
                        "POST",
                        "/observations",
                        dict(
                            publisher="freezer-3-probe",
                            observedAtMs=now - age,
                            quality="good",
                            value=value,
                        ),
                        endpoint=url,
                        auth=dict(headers, Authorization="Bearer " + credential),
                    )

                for age, value in [
                    (45000, "-20.00"),
                    (25000, "-16.00"),
                    (5000, "-18.00"),
                ]:
                    publish_sample(age, value)
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-18.00 Cel", "-18.00 Cel", "0 samples"]
                )
                publish_sample(1000, "-14.00")
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-14.00 Cel", "-17.00 Cel", "1 sample"]
                )
                publish_sample(100, "-21.00")
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-21.00 Cel", "-17.80 Cel", "2 samples"]
                )
                condition_plan = page.evaluate(
                    "async () => (await fetch('/plan?app=temperature-conditions')).json()"
                )
                assert (
                    "2 samples"
                    in linked_values(condition_plan).get_last_child().get_text()
                )
                page.screenshot(path=out / "conditions-web.png")
                page.locator("aside.oz-sidebar").get_by_text(
                    "Freezer Dispatch", exact=True
                ).click()
                for age in (45000, 25000, 5000):
                    publish_sample(age, "-15.00", dispatch_token)
                page.get_by_role("button", name="Suspend job", exact=True).click()
                expect(page.locator(".oz-job")).to_have_text(
                    "Job 3 · suspended · Attempt 0", timeout=16000
                )
                page.screenshot(path=out / "suspended-web.png")
                suspended = page.evaluate(
                    "async () => (await fetch('/plan?app=freezer-dispatch')).json()"
                )

                def job_control(body, complete):
                    complete(
                        owner_request(
                            "POST", "/maintenance/control", body, endpoint=url
                        )
                    )

                controls = linked_values(suspended, control=job_control)
                resume = next(
                    c
                    for c in controls
                    if getattr(c, "get_label", lambda: None)() == "Resume job"
                )
                resume.emit("clicked")
                expect(page.locator(".oz-job")).to_have_text(
                    "Job 3 · pending · Attempt 0", timeout=16000
                )
                result = json.loads(
                    subprocess.check_output(
                        [
                            os.environ["OZMA_NATIVE_DELIVERY"],
                            "dispatch",
                            "due",
                            consumer,
                            "--principal",
                            dispatch_scope[1],
                            "--workspace",
                            dispatch_scope[2],
                            "--binding",
                            dispatch_scope[3],
                            "--ledger",
                            owner.parent / "requests.sqlite",
                        ]
                    )
                )
                assert result[0]["state"] == "completed"
                expect(page.locator(".oz-receipt")).to_have_text(
                    "Accepted by local-ledger", timeout=16000
                )
                page.screenshot(path=out / "dispatch-web.png")
                now = time.time_ns() // 1000000
                page.locator("aside.oz-sidebar").get_by_text(
                    "Freezer Queue", exact=True
                ).click()
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["Unavailable"] * 3
                )
                for age in [45000, 25000, 5000]:
                    publish_sample(age, "-15.00", watch_token)
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-15.00 Cel", "3 samples", "Sustained"]
                )
                incident_status = page.locator(".oz-incident")
                receipt_text = "Maintenance request 3 recorded locally"
                expect(page.locator(".oz-maintenance")).to_have_text(receipt_text)
                expect(page.locator(".oz-job")).to_have_text(
                    "Job 3 · pending · Attempt 0"
                )
                expect(incident_status).to_have_text(
                    "Incident 3 · open · Unacknowledged"
                )
                page.screenshot(path=out / "sustained-web.png")
                watch_plan = page.evaluate(
                    "async () => (await fetch('/plan?app=freezer-queue')).json()"
                )

                def acknowledge(body, complete):
                    complete(
                        owner_request("POST", "/incidents/ack", body, endpoint=url)
                    )

                native_incident = linked_values(watch_plan, acknowledge)
                assert (
                    native_incident.get_last_child()
                    .get_prev_sibling()
                    .get_prev_sibling()
                    .get_prev_sibling()
                    .get_text()
                    == "Job 3 · pending · Attempt 0"
                )
                assert (
                    native_incident.get_last_child()
                    .get_prev_sibling()
                    .get_prev_sibling()
                    .get_text()
                    == receipt_text
                )
                page.get_by_role("button", name="Acknowledge", exact=True).click()
                expect(incident_status).to_have_text("Incident 3 · open · Acknowledged")
                # Repeat from a previously rendered GTK control; the receipt must be idempotent.
                native_incident.get_last_child().emit("clicked")
                assert (
                    native_incident.get_last_child().get_prev_sibling().get_text()
                    == "Incident 3 · open · Acknowledged"
                )
                page.screenshot(path=out / "acknowledged-web.png")
                from ozma_sdk import worker_access

                worker_handle, credential = worker_access.issue(
                    *queue_scope, "shift-one", 120
                )
                worker_secret = consumer.parent / "remote-worker.token"
                worker_secret.touch(mode=0o600)
                worker_secret.write_text(credential)
                worker_state = consumer.parent / "remote-worker-state"
                worker_state.mkdir(mode=0o700)
                worker = [
                    os.environ["OZMA_NATIVE_DELIVERY"],
                    "remote-maintenance",
                    "--origin",
                    url,
                    "--credential",
                    worker_secret,
                    "--state",
                    worker_state,
                    "--worker",
                    "shift-one",
                    "--pin",
                    watch_pin,
                ]
                lease = json.loads(subprocess.check_output([*worker, "claim"]))
                assert lease["worker"] == "shift-one"
                expect(page.locator(".oz-job")).to_have_text(
                    "Job 3 · running · Attempt 1", timeout=16000
                )
                page.screenshot(path=out / "running-web.png")
                receipt = json.loads(
                    subprocess.check_output([*worker, "finish", "completed"])
                )
                assert receipt["worker"] == "shift-one" and worker_access.revoke(
                    consumer, worker_handle
                )
                assert receipt["state"] == "completed" and receipt["id"] == lease["id"]
                expect(page.locator(".oz-job")).to_have_text(
                    "Job 3 · completed · Attempt 1", timeout=16000
                )
                publish_sample(100, "-16.00", watch_token)
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-16.00 Cel", "3 samples", "Not sustained"]
                )
                expect(incident_status).to_have_text(
                    "Incident 3 · recovered · Acknowledged"
                )
                page.screenshot(path=out / "cleared-web.png")
                publish(0, "-18.50")
                page.locator("aside.oz-sidebar").get_by_text(
                    "Operations", exact=True
                ).click()
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-18.50 Cel", "125 cases"]
                )
                quantities = page.evaluate(
                    "async () => (await fetch('/plan?app=operations')).json()"
                )
                assert air_token not in json.dumps(quantities)
                native_values = linked_values(quantities)
                assert (
                    native_values.get_first_child().get_text()
                    == "Freezer 3: -18.50 Cel · Remote · v1"
                )
                page.screenshot(path=out / "quantity-web.png")
                desktop(
                    url + "/login",
                    creds,
                    [
                        (
                            "remote",
                            "Project Workspace",
                            "document.querySelector('.oz-readings dd')?.textContent==='AUD 7300.50 · 2026-Q4' && document.querySelectorAll('.oz-readings dd')[1]?.textContent==='2' && document.querySelectorAll('.oz-readings small')[1]?.textContent==='Remote · v1'",
                            [],
                        ),
                        (
                            "conditions",
                            "Freezer Checks",
                            "document.querySelectorAll('.oz-readings dd')[2]?.textContent==='2 samples'",
                            [],
                        ),
                        (
                            "sustained",
                            "Freezer Queue",
                            "document.querySelector('.oz-job')?.textContent==='Job 3 · completed · Attempt 1' && document.querySelector('.oz-incident')?.textContent==='Incident 3 · recovered · Acknowledged'",
                            [],
                        ),
                        (
                            "dispatch",
                            "Freezer Dispatch",
                            "document.querySelector('.oz-receipt')?.textContent==='Accepted by local-ledger'",
                            [],
                        ),
                        (
                            "quantity",
                            "Operations",
                            "document.querySelector('.oz-readings dd')?.textContent==='-18.50 Cel' && document.querySelectorAll('.oz-readings dd')[1]?.textContent==='125 cases'",
                            [],
                        ),
                        (
                            "history",
                            "Cold Room",
                            "Array.from(document.querySelectorAll('.oz-readings dd'),el=>el.textContent).join(',')==='-16.00 Cel,-19.00 Cel,-16.00 Cel,-17.33 Cel'",
                            [],
                        ),
                    ],
                    out,
                )
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["Unavailable", "125 cases"]
                )
                assert "Unavailable" in native_values.get_first_child().get_text()
                page.screenshot(path=out / "expired-web.png")
                publish(1, "-17.25")
                expect(page.locator(".oz-readings dd")).to_have_text(
                    ["-17.25 Cel", "125 cases"], timeout=12000
                )
                page.screenshot(path=out / "recovered-web.png")
                page.locator("aside.oz-sidebar").get_by_text(
                    "Project Workspace"
                ).click()
                expect(page.locator(".oz-readings dd").last).to_have_text("2")
                revoke(owner, handle)
                expect(page.locator(".oz-readings dd").last).to_have_text(
                    "Unavailable", timeout=16000
                )
                expect(page.locator(".oz-readings dd").first).to_have_text(
                    "AUD 7300.50 · 2026-Q4"
                )
                browser.close()
        finally:
            host.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "host"
        fixture(root)

        def server(directory=root):
            return subprocess.Popen(
                [os.environ["OZMA_NATIVE_DELIVERY"], directory, "0"],
                stdout=subprocess.PIPE,
                text=True,
            )

        with server() as proc, server() as peer:
            try:
                origin = json.loads(proc.stdout.readline())["url"]
                check(
                    root,
                    origin,
                    json.loads(peer.stdout.readline())["url"],
                    args.output,
                )
                budget = Path(tmp) / "budget"
                init(budget, 10)
                image = Path(tmp) / "finance.ozro"
                pin = bundle(
                    image,
                    json.loads((SDK / "examples/delivery/finance.json").read_text()),
                )["pin"]
                admit(
                    budget,
                    image,
                    pin,
                    ["finance"],
                    ["alice"],
                    capabilities=["workspace", "document"],
                )
                with Host(budget, 0):
                    pass
                with server(budget) as budget_host:
                    try:
                        check_routing(
                            root,
                            origin,
                            budget,
                            json.loads(budget_host.stdout.readline())["url"],
                            args.output,
                        )
                    finally:
                        budget_host.terminate()
            finally:
                peer.terminate()
                proc.terminate()
