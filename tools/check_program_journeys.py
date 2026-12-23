"""Exercise independent command-bar journeys across two compiled programs."""

import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from ozma_sdk.program_layout import presentation
from ozma_sdk.widget_intent import compile_tree


def programs():
    """Return distinct task trees with shared command-bar state semantics."""
    records = []
    rules = []
    for app, title, first, second in [
        ("journey-alpha", "Alpha console", "publish", "inspect"),
        ("journey-beta", "Beta console", "approve", "review"),
    ]:
        nodes = [
            dict(
                id="main",
                parent=None,
                role="window",
                label=title,
                visible=True,
                enabled=True,
            ),
            dict(
                id="work",
                parent="main",
                role="group",
                label="Work",
                visible=True,
                enabled=True,
            ),
            dict(
                id=first,
                parent="work",
                role="button",
                label=first.title(),
                visible=True,
                enabled=True,
            ),
            dict(
                id=second,
                parent="work",
                role="button",
                label=second.title(),
                visible=True,
                enabled=True,
            ),
        ]
        tasks = {
            command: dict(
                contract="org.example.journeys",
                revision="1",
                operation=command,
                permissions=["journey.execute"],
                confirmation=False,
            )
            for command in (first, second)
        }
        rules.append(
            {
                first: {"primary": True, "shortcut": "p", "when": {"ready": True}},
                second: {"visible_when": {"selected": True}},
            }
        )
        records.append(presentation(compile_tree(app, nodes, tasks), rules=rules[-1]))
    return list(zip(records, rules))


class QuietHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<main></main>")

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{server.server_port}/"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("OZMA_CHROMIUM"))
        context = browser.new_context(viewport={"width": 1100, "height": 800})
        page = context.new_page()
        page.goto(origin)
        journeys = programs()
        for index, (assets, rules) in enumerate(journeys):
            page.set_content("<main></main>")
            page.add_style_tag(content=assets["style"])
            page.add_script_tag(content=assets["script"])
            page.evaluate(
                """({records,rules,principal})=>{
                  window.calls=[]; window.facts={ready:false,selected:false};
                  window.ui=ozmaCommandBar.present(document.querySelector('main'),records,{
                    principal,rules,state:facts,
                    authorize:()=>true,confirm:()=>true,
                    dispatch:r=>{calls.push(r.task.operation);return true;}
                  });
                }""",
                {
                    "records": assets["records"],
                    "rules": assets["rules"],
                    "principal": "same-operator",
                },
            )
            search = page.get_by_label("Find command")
            if index:
                expect(page.get_by_label("Suite layout")).to_have_value("docs")
            page.get_by_label("Suite layout").select_option("native")
            search.fill("unique-no-match")
            search.press("Enter")
            assert page.evaluate("calls.length") == 0
            search.fill("Publish" if index == 0 else "Approve")
            search.press("Enter")
            assert page.evaluate("calls.length") == 0  # gated until ready
            page.evaluate("ui.setState({ready:true,selected:false})")
            page.keyboard.press("Alt+Shift+p")
            assert page.evaluate("calls") == (
                ["publish"] if index == 0 else ["approve"]
            )

            conditional = "Inspect" if index == 0 else "Review"
            action = page.get_by_role("button", name=conditional, exact=True)
            expect(action).not_to_be_visible()
            page.evaluate("ui.setState({ready:false,selected:true})")
            expect(action).to_be_visible()
            page.evaluate("ui.setState({ready:false,selected:false})")
            expect(action).not_to_be_visible()

            for mode in ["office", "docs", "native"]:
                page.get_by_label("Suite layout").select_option(mode)
                page.evaluate("ui.setState({ready:true,selected:true})")
                search.fill(conditional)
                search.press("Enter")
                assert page.evaluate("calls.at(-1)") == conditional.lower()
                search.focus()
                page.keyboard.press("Alt+Shift+p")
                assert page.evaluate("calls.at(-1)") == (
                    "approve" if index else "publish"
                )
            assert page.evaluate("calls.length") == 7
            search.fill("keep this query")
            search.press("Tab")
            page.get_by_label("Suite layout").select_option("docs")
            expect(search).to_have_value("keep this query")
            page.set_viewport_size({"width": 360, "height": 740})
            expect(search).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")

        # A separate program instance for the same principal observes the
        # persisted suite-layout choice; this requires the non-opaque origin.
        page.set_content("<main></main>")
        assets, rules = journeys[0]
        page.add_style_tag(content=assets["style"])
        page.add_script_tag(content=assets["script"])
        page.evaluate(
            """({records,rules})=>ozmaCommandBar.present(document.querySelector('main'),records,{
              principal:'same-operator',rules,state:{ready:false,selected:false},
              authorize:()=>true,confirm:()=>true,dispatch:()=>true
            })""",
            {"records": assets["records"], "rules": rules},
        )
        expect(page.get_by_label("Suite layout")).to_have_value("docs")
        browser.close()
    server.shutdown()
    print(
        "Two independent program journeys: dispatch, rules, shortcut, search, layouts, mobile and shared preference passed"
    )
