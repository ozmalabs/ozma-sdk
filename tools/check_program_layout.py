"""Exercise a non-document application through each shared layout."""

import os
from playwright.sync_api import sync_playwright, expect
from ozma_sdk.widget_intent import compile_tree
from ozma_sdk.program_layout import presentation


def program():
    nodes = [
        dict(id=k, parent=p, role=r, label=l, visible=True, enabled=True)
        for k, p, r, l in [
            ("main", None, "window", "Dispatch desk"),
            ("jobs", "main", "group", "Jobs"),
            ("route", "jobs", "text-input", "Route"),
            ("schedule", "jobs", "button", "Schedule"),
            ("fleet", "main", "group", "Fleet"),
            ("release", "fleet", "button", "Release vehicle"),
        ]
    ]
    tasks = {
        k: dict(
            contract="org.example.dispatch",
            revision="1",
            operation=k,
            permissions=["fleet.write"],
            confirmation=k == "release",
        )
        for k in ("route", "schedule", "release")
    }
    return presentation(compile_tree("dispatch-desk", nodes, tasks))


if __name__ == "__main__":
    assets = program()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("OZMA_CHROMIUM"))
        page = browser.new_page()
        page.set_content("<main></main>")
        page.add_style_tag(content=assets["style"])
        page.add_script_tag(content=assets["script"])
        page.evaluate(
            """records=>{
          window.records=records;window.calls=[];window.permitted=true;window.approved=false;
          window.ui=ozmaCommandBar.present(document.querySelector('main'),records,{
            principal:'operator',authorize:r=>permitted&&r.task.permissions[0]==='fleet.write',confirm:()=>approved,
            dispatch:r=>{calls.push(r);return true;}});
        }""",
            assets["records"],
        )
        field = page.get_by_label("Route")
        field.fill("North")
        field.press("Tab")
        for mode in ["office", "docs", "native"]:
            page.get_by_label("Suite layout").select_option(mode)
            expect(field).to_have_value("North")

            def invoke(group, label):
                if mode == "office":
                    page.get_by_role("button", name=group, exact=True).click()
                if mode == "docs":
                    menu = page.locator("summary").filter(has_text=group)
                    if not menu.evaluate("el=>el.parentElement.open"):
                        menu.click()
                page.get_by_role("button", name=label, exact=True).click()

            page.evaluate("approved=false")
            invoke("Jobs", "Schedule")
            invoke("Fleet", "Release vehicle")
            page.evaluate("approved=true")
            invoke("Fleet", "Release vehicle")
            page.evaluate("permitted=false")
            invoke("Jobs", "Schedule")
            page.evaluate("permitted=true")
        assert (
            page.evaluate("calls.map(r=>r.task.operation)")
            == ["route"] + ["schedule", "release"] * 3
        )
        assert page.evaluate("calls[0].arguments.value") == "North"
        page.evaluate("records.application.revision='stale'")
        invoke("Jobs", "Schedule")
        assert page.evaluate("calls.length") == 7
        page.evaluate('''data=>{
          const i=data.intent;
          i.extensions={'org.ozma.command-bar/1':{labels:{manage:'Manage',route:'Route',schedule:'Schedule',release:'Release vehicle'}}};
          i.groups=[{id:'manage',relations:['affinity'],members:['route','schedule','release']}];
          const host=document.querySelector('main');
          ozmaCommandBar.present(host,data);
        }''',assets['records'])
        for layout in ['native','office','docs']:
            page.get_by_label('Suite layout').select_option(layout)
            if layout=='docs':page.locator('summary').click()
            action=page.get_by_role('button',name='Schedule')
            expect(action).to_be_visible();expect(action).to_be_disabled()
        browser.close()
        print(
            "Dispatch desk: three layouts, preserved input, task dispatch, confirmation, revocation and stale revision passed"
        )
