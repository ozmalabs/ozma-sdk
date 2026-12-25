"""Browser smoke checks for retained Ozma scene geometry and motion."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def check():
    root = Path(__file__).resolve().parents[1]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("OZMA_CHROMIUM"))
        page = browser.new_page(viewport={"width": 800, "height": 600})
        errors = []
        cdp = page.context.new_cdp_session(page)
        paints = []
        cdp.on("LayerTree.layerPainted", lambda event: paints.append(event["clip"]))
        cdp.send("LayerTree.enable")
        trace = []
        cdp.on("Tracing.dataCollected", lambda events: trace.extend(events["value"]))
        cdp.send(
            "Tracing.start",
            {"categories": "devtools.timeline,cc", "transferMode": "ReportEvents"},
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_content('<div id="host"></div>')
        page.emulate_media(reduced_motion="no-preference")
        page.add_script_tag(
            path=str(root / "python/ozma_sdk/delivery_assets/temporal.js")
        )
        page.add_script_tag(path=str(root / "python/ozma_sdk/delivery_assets/scene.js"))
        result = page.evaluate("""() => {
          const host=document.querySelector('#host');
          const scene={schema:'org.ozma.scene/1',width:800,height:600,nodes:[
            {id:'box',kind:'rect',x:10,y:20,width:40,height:30,color:'#123456',text:'',scale:1,rotation:0,opacity:1,parent:null},
            {id:'label',kind:'text',x:5,y:8,width:60,height:20,color:'#000000',text:'retained',scale:1,rotation:0,opacity:1,parent:'box'}]};
          const mounted=window.mounted=ozmaScene.mount(host,scene), nodes=host.querySelectorAll('[data-ozma-id]');
          const spec={schema:'org.ozma.temporal/1',durationMs:80,easing:'linear',tracks:[{target:'box',property:'x',from:10,to:50}]};
          mounted.play(spec); return {count:nodes.length,text:host.textContent,svg:host.querySelector('svg').getAttribute('viewBox')};
        }""")
        assert result == {"count": 2, "text": "retained", "svg": "0 0 800 600"}, result
        page.wait_for_function(
            "document.querySelector('[data-ozma-id=box]').getAttribute('transform').startsWith('translate(50 ')",
            timeout=3000,
        )
        result = page.evaluate("""() => {
          const host=document.querySelector('#host'), box=host.querySelector('[data-ozma-id="box"]');
          const transform=box.getAttribute('transform'), metrics=window.mounted?.metrics();
          return {transform,connected:box.isConnected,metrics};
        }""")
        # Keep the root geometry in place and verify the animation's final position.
        assert result["transform"].startswith("translate(50 "), result
        complete = []
        cdp.once("Tracing.tracingComplete", lambda event: complete.append(True))
        cdp.send("Tracing.end")
        import time

        deadline = time.monotonic() + 10
        while not complete and time.monotonic() < deadline:
            page.wait_for_timeout(20)
        assert complete
        print(
            "Trace events:",
            {
                name: sum(e["name"] == name for e in trace)
                for name in ("Paint", "RasterTask", "DrawFrame", "CompositeLayers")
            },
        )
        assert (
            result["metrics"]["changedNodes"] == 1
            and result["metrics"]["damageBounds"]["width"] >= 40
        )
        print(
            "Chromium paint events:",
            len(paints),
            "summed clip area px²:",
            sum(p["width"] * p["height"] for p in paints),
            "last SVG damage bounds:",
            result["metrics"]["damageBounds"],
        )
        assert page.evaluate("""()=>{
          const box=document.querySelector('[data-ozma-id=box]');
          mounted.apply({box:{x:77}});
          const old=box.getAttribute('transform');
          mounted.retarget({schema:'org.ozma.temporal/1',durationMs:120,easing:'linear',tracks:[{target:'box',property:'x',from:0,to:240}]});
          return box.getAttribute('transform')===old;
        }""")
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function(
            "document.querySelector('[data-ozma-id=box]').getAttribute('transform').startsWith('translate(240 ')"
        )
        page.evaluate("mounted.destroy()")
        from ozma_sdk.widget_intent import compile_tree
        from ozma_sdk.program_layout import presentation

        scene = dict(
            schema="org.ozma.scene/1",
            width=100,
            height=100,
            nodes=[
                dict(
                    id="ball",
                    kind="ellipse",
                    parent=None,
                    text="",
                    color="#006600",
                    x=0,
                    y=0,
                    width=10,
                    height=10,
                    scale=1,
                    opacity=1,
                    rotation=0,
                )
            ],
        )
        frames = [
            dict(delayMs=10, durationMs=100, easing="linear", to={"ball": {key: 30}})
            for key in ["x", "y"]
        ]
        assets = presentation(
            compile_tree(
                "demo",
                [
                    dict(
                        id="main",
                        parent=None,
                        role="window",
                        label="Demo",
                        visible=True,
                        enabled=True,
                    )
                ],
                scene=scene,
                keyframes=frames,
            )
        )
        page.add_script_tag(content=assets["script"])
        page.evaluate(
            "records=>window.ui=ozmaCommandBar.present(document.querySelector('#host'),records,{authorize:()=>false,dispatch:()=>{throw Error()}})",
            assets["records"],
        )
        assert (
            page.locator("g[data-ozma-id=ball]")
            .get_attribute("transform")
            .startswith("translate(30 30)")
        )
        page.evaluate("ui.destroy()")
        page.emulate_media(reduced_motion="no-preference")
        page.evaluate(
            """records=>{
          window.runner=ozmaSceneSequence.mount(document.querySelector('#host'),records.intent.extensions['org.ozma.scene/1'],{fpsCap:30});
          window.ball=document.querySelector('g[data-ozma-id=ball]');
          window.updates=0;
          new MutationObserver(changes=>updates+=changes.length).observe(ball,{attributes:true,attributeFilter:['transform']});
        }""",
            assets["records"],
        )
        page.wait_for_function(
            "ball.getAttribute('transform').startsWith('translate(30 30)')",
            timeout=5000,
        )
        assert page.evaluate("ball.isConnected && updates>0 && updates<=9")
        print("Capped sequence transform updates:", page.evaluate("updates"))
        page.evaluate("runner.destroy()")
        assert not errors, errors
        browser.close()
    print(
        "Scene browser check: retained geometry, text, transform animation; no page errors"
    )


if __name__ == "__main__":
    check()
