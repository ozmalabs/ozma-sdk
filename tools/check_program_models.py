"""Real-browser checks for the delivery program model renderer."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from ozma_sdk.program_layout import presentation
from ozma_sdk.widget_intent import compile_tree
from ozma_sdk.widget_edit import propose_edit


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "python/ozma_sdk/delivery_assets/program_models.js"
)


def main():
    executable = os.environ.get("OZMA_CHROMIUM")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable)
        page = browser.new_page()
        page.set_content("<main></main>")
        page.add_script_tag(path=str(SCRIPT))
        page.evaluate("""() => {
          const host=document.querySelector('main');
          window.m={type:'table',revision:4,columns:['A'],rows:[['<b>literal</b>']]};
          window.view=ozmaProgramModel(host,m);
        }""")
        expect(page.get_by_role("textbox")).to_have_value("<b>literal</b>")
        expect(page.get_by_role("searchbox", name="Filter table")).to_be_visible()
        assert page.get_by_role("textbox").is_disabled() or page.get_by_role(
            "textbox"
        ).evaluate("e=>e.readOnly")
        page.evaluate("""async () => {
          view.dispose();
          window.m={type:'table',revision:9,columns:['A'],rows:[['old']]};
          window.proposals=[];
          window.view=ozmaProgramModel(document.querySelector('main'),m,async p=>{proposals.push(p);return {...m,revision:10,rows:[[p.value]]};},{editable:true});
        }""")
        field = page.get_by_role("textbox")
        field.fill("new")
        field.press("Tab")
        page.wait_for_function("proposals.length===1")
        assert page.evaluate("proposals[0]") == {
            "revision": 9,
            "op": "cell",
            "row": 0,
            "column": 0,
            "before": "old",
            "value": "new",
        }
        page.evaluate("""() => {
          view.dispose();
          window.m={type:'table',revision:1,columns:['Name','Group'],rows:[['Zulu','x'],['Alpha','y'],['Beta','x']]};
          window.proposals=[];
          window.view=ozmaProgramModel(document.querySelector('main'),m,async p=>{proposals.push(p);return {...m,revision:2,rows:m.rows.map((r,i)=>i===p.row?[p.value,...r.slice(1)]:r)}},{editable:true});
        }""")
        filter_box = page.get_by_role("searchbox", name="Filter table")
        filter_box.fill("x")
        expect(page.get_by_role("textbox")).to_have_count(4)
        page.get_by_role("button", name="Sort by Name").click()
        page.get_by_role("textbox", name="Name row 3").fill("Aardvark")
        page.get_by_role("textbox", name="Name row 3").press("Tab")
        page.wait_for_function("proposals.length===1")
        assert page.evaluate("proposals[0].row") == 2
        expect(page.get_by_role("searchbox", name="Filter table")).to_have_value("x")
        expect(page.get_by_role("textbox")).to_have_count(4)
        page.evaluate("""() => {
          view.dispose();
          window.tree={type:'tree',revision:1,nodes:[{id:'n',label:'<img>',children:[]}]};
          view=ozmaProgramModel(document.querySelector('main'),tree,async p=>({...tree,revision:2,nodes:[{...tree.nodes[0],label:p.value}]}),{editable:true});
        }""")
        expect(page.get_by_role("textbox", name="n")).to_have_value("<img>")
        assert page.locator("img").count() == 0
        page.evaluate("""() => {
          view.dispose();
          window.doc={type:'document',revision:2,paragraphs:[[{text:'run',bold:true,italic:true}]]};
          view=ozmaProgramModel(document.querySelector('main'),doc);
        }""")
        expect(page.locator("p span")).to_have_text("run")
        assert page.locator("p span").evaluate(
            "e=>e.style.fontWeight==='bold' && e.style.fontStyle==='italic'"
        )
        nodes = [
            dict(id=k, parent=p, role=r, label=k, visible=True, enabled=True)
            for k, p, r in [
                ("desk", None, "window"),
                ("stock", "desk", "table"),
                ("locations", "desk", "tree"),
                ("brief", "desk", "text-area"),
            ]
        ]
        models = {
            "stock": {
                "type": "table",
                "revision": 1,
                "columns": ["SKU"],
                "rows": [["one"]],
            },
            "locations": {
                "type": "tree",
                "revision": 2,
                "nodes": [dict(id="depot", label="South", children=[])],
            },
            "brief": {
                "type": "document",
                "revision": 3,
                "paragraphs": [[dict(text="Draft", bold=True, italic=False)]],
            },
        }
        from ozma_sdk.program_contract import edit

        contracts = {
            k: dict(
                permission="inventory.write",
                columns=[0] if k == "stock" else [],
                required=True,
                maxLength=32,
            )
            for k in models
        }
        assets = presentation(
            compile_tree("logistics", nodes, model_contracts=contracts), models=models
        )

        def commit(request):
            key = request["model"]
            models[key] = edit(
                assets["records"],
                key,
                models[key],
                request["proposal"],
                revision=request["revision"],
                authorize=lambda expected: expected == request,
            )
            return models[key]

        page.expose_function("saveModel", commit)
        page.add_script_tag(content=assets["script"])
        page.evaluate(
            """({records,models})=>{window.allowed=true;window.ui=ozmaCommandBar.present(document.querySelector('main'),records,{models,selections:{locations:{id:'depot'}},onSelection:r=>window.lastSelection=r,authorize:()=>allowed,commitModel:saveModel})}""",
            {"records": assets["records"], "models": assets["models"]},
        )
        expect(page.get_by_label("depot")).to_have_attribute("data-selected", "true")
        page.get_by_label("SKU row 1").focus()
        assert page.evaluate("lastSelection.selection") == dict(row=0, column=0)
        for mode in ["office", "native", "docs"]:
            page.get_by_label("Suite layout").select_option(mode)
            for label in ["SKU row 1", "depot", "Paragraph 1 run 1"]:
                field = page.get_by_label(label, exact=True)
                old = field.element_handle()
                field.fill(mode)
                field.press("Tab")
                page.wait_for_function("old=>!old.isConnected", arg=old, timeout=3000)
                expect(field).to_have_value(mode)
        assert models["brief"]["paragraphs"][0][0] == dict(
            text="docs", bold=True, italic=False
        )
        field.fill("")
        field.press("Tab")
        expect(field).to_have_value("docs")
        page.evaluate("allowed=false")
        field.fill("denied")
        field.press("Tab")
        expect(field).to_have_value("docs")
        expect(
            page.get_by_label("brief", exact=True).get_by_role("status")
        ).to_contain_text("denied")
        browser.close()
    print(
        "Program models: literal rendering, read-only default, edit proposal, tree and document passed"
    )


if __name__ == "__main__":
    main()
