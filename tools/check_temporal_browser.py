"""Exercise admitted motion, retained Studio slides, input and reduced motion."""

import os
from importlib.resources import files
from statistics import median

from playwright.sync_api import sync_playwright
from ozma_sdk.program_layout import presentation
from ozma_sdk.temporal import Timeline
from ozma_sdk.widget_intent import compile_tree


def check():
    nodes = [
        dict(id=k, parent=p, role=r, label=k, visible=True, enabled=True)
        for k, p, r in [
            ("root", None, "window"),
            ("marker", "root", "label"),
            ("still", "root", "label"),
        ]
    ]
    spec = dict(
        schema="org.ozma.temporal/1",
        durationMs=300,
        easing="smoothstep",
        tracks=[
            {"target": "marker", "property": prop, "from": a, "to": b}
            for prop, a, b in [
                ("x", -10, 80),
                ("y", 0, 10),
                ("rotation", 0, 30),
                ("scale", 1, 1.1),
                ("opacity", 1, 0.3),
            ]
        ],
    )
    assets = presentation(compile_tree("scene", nodes, timeline=spec))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("OZMA_CHROMIUM"))
        page = browser.new_page()
        errors = []
        requests = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: requests.append(req.url))
        page.set_content('<div id="host"></div><div id="slides"></div>')
        page.add_script_tag(content=assets["script"])
        page.add_script_tag(
            content=files("ozma_sdk").joinpath("delivery_assets/design.js").read_text()
        )
        times = [i * 1000 / rate for rate in (60, 120, 240) for i in range(rate + 1)]
        values = page.evaluate(
            """([spec,times])=>{const player=ozmaTemporal.compile(spec);return times.map(t=>player.sample(t))}""",
            [spec, times],
        )
        sampler = Timeline(spec)
        if os.getenv("OZMA_RUST_TIMELINE"):
            import subprocess, json

            for easing in ("linear", "smoothstep"):
                for reduced in (True, False):
                    profile = dict(spec, easing=easing)
                    output = subprocess.check_output(
                        [os.environ["OZMA_RUST_TIMELINE"]],
                        input=json.dumps(
                            dict(spec=profile, times=times, reducedMotion=reduced)
                        ).encode(),
                        timeout=10,
                    )
                    rust = json.loads(output)
                    reference = Timeline(profile)
                    assert len(rust) == len(times)
                    for t, actual in zip(times, rust):
                        for k, v in reference.sample(t, reduced_motion=reduced)[
                            "marker"
                        ].items():
                            assert abs(actual["marker"][k] - v) < 1e-9
            print("Rust/Python samples:", len(times) * 4)
        for t, value in zip(times, values):
            for k, v in sampler.sample(t)["marker"].items():
                assert abs(value["marker"][k] - v) < 1e-9
        page.evaluate(
            """records=>{
          window.effects=[];window.ui=ozmaCommandBar.present(document.querySelector('#host'),records,{authorize:()=>{effects.push('auth');return false},dispatch:()=>effects.push('task')});
          window.still=document.querySelector('#host span:last-child');
          window.deck=ozmaSlides(document.querySelector('#slides'),{slides:[{title:'A',body:'One'},{title:'B',body:'Two'}]},()=>effects.push('save'),(_,fn)=>fn);
          window.before=JSON.stringify(deck.getData());window.frames=[];
          function tick(t){frames.push(t);if(frames.length<22)requestAnimationFrame(tick)}requestAnimationFrame(tick);
          document.querySelector('.ozd-primary').click();
          window.first=document.querySelector('.ozd-present-body');
          window.initial=first.style.opacity;
          const stage=document.querySelector('.ozd-stage');const start=performance.now();
          stage.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
          window.inputMs=performance.now()-start;
        }""",
            assets["records"],
        )
        page.wait_for_function(
            "frames.length===22 && document.querySelector('.ozd-present-body').style.opacity==='1'"
        )
        result = page.evaluate(
            """()=>({unchanged:JSON.stringify(deck.getData())===before,retained:still?.isConnected&&!still.style.transform,retired:initial===first.style.opacity,title:document.querySelector('.ozd-present-title').textContent,effects,frames,inputMs})"""
        )
        assert (
            result["unchanged"]
            and result["retained"]
            and result["retired"]
            and result["title"] == "B"
            and result["effects"] == []
        ), result
        assert (
            page.get_by_text("marker", exact=True).evaluate("e=>e.style.opacity")
            == "0.3"
        )
        page.emulate_media(reduced_motion="reduce")
        page.keyboard.press("ArrowLeft")
        assert page.evaluate(
            "document.querySelector('.ozd-present-title').textContent==='A' && document.querySelector('.ozd-present-body').style.opacity==='1' && effects.length===0"
        )
        page.keyboard.press("Escape")
        page.evaluate("ui.destroy();deck.destroy()")
        page.emulate_media(reduced_motion="no-preference")
        changed = page.evaluate(
            """async spec=>{
          const scene=document.createElement('div'),targets=Object.create(null),dirty=new Set();
          document.body.append(scene);
          for(let i=0;i<1000;i++){
            const el=document.createElement('span');el.textContent=String(i);el.style.display='inline-block';
            scene.append(el);targets['item'+i]=el;
          }
          const original=Array.from(scene.children);
          const observer=new MutationObserver(records=>records.forEach(r=>dirty.add(r.target)));
          observer.observe(scene,{attributes:true,subtree:true,attributeFilter:['style']});
          const stop=ozmaTemporal.play(spec,targets);
          await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
          observer.disconnect();stop();
          return [dirty.size,original.filter((el,i)=>el===scene.children[i]).length];
        }""",
            dict(
                spec,
                tracks=[
                    {"target": f"item{i}", "property": "x", "from": 0, "to": 100}
                    for i in range(16)
                ],
            ),
        )
        assert changed == [16, 1000], changed
        assert not errors and not requests, (errors, requests)
        frames = result["frames"]
        gaps = [b - a for a, b in zip(frames, frames[1:])]
        print(
            "Cross-runtime samples:",
            len(times),
            "median/max rAF gap ms:",
            round(median(gaps), 2),
            round(max(gaps), 2),
            "synthetic key handler ms:",
            round(result["inputMs"], 3),
            "network/tasks/saves: 0",
        )
        browser.close()


if __name__ == "__main__":
    check()
