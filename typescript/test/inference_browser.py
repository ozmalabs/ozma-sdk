"""Run after npm ci && npm run build. Uses local assets and Playwright Chromium."""

import os
import tempfile
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from ozma_sdk import inference_mesh as im
from playwright.sync_api import sync_playwright

# Original ONNX opset 11 fixtures: Cast + Unsqueeze input_ids for embeddings;
# Cast positions to logits for classification. No trained weights.
EMBED = "CAg6tgEKJAoJaW5wdXRfaWRzEgZmbG9hdHMiBENhc3QqCQoCdG8YAaABAgooCgZmbG9hdHMSBmhpZGRlbiIJVW5zcXVlZXplKgsKBGF4ZXNAAqABBxIHZml4dHVyZVobCglpbnB1dF9pZHMSDgoMCAcSCAoCCAEKAggCWiAKDmF0dGVudGlvbl9tYXNrEg4KDAgHEggKAggBCgIIAmIcCgZoaWRkZW4SEgoQCAESDAoCCAEKAggCCgIIAUIECgAQCw=="
CLASSIFY = "CAg6dQokCglwb3NpdGlvbnMSBmxvZ2l0cyIEQ2FzdCoJCgJ0bxgBoAECEgdmaXh0dXJlWhUKA2lkcxIOCgwIBxIICgIIAQoCCAJaFwoJcG9zaXRpb25zEgoKCAgHEgQKAggCYhQKBmxvZ2l0cxIKCggIARIECgIIAkIECgAQCw=="
ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/provider.js":
            source = (
                (ROOT / "dist/inference-web.js")
                .read_bytes()
                .replace(
                    b"onnxruntime-web/wasm",
                    b"/node_modules/onnxruntime-web/dist/ort.wasm.min.mjs",
                )
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.end_headers()
            self.wfile.write(source)
        else:
            super().do_GET()


def mesh_dispatch(page):
    """Exercise a real local mesh reservation and reconcile a WASM receipt."""
    with tempfile.TemporaryDirectory() as tmp:
        mesh = im.Mesh(
            Path(tmp) / "owner.sqlite", clock=lambda: int(time.time() * 1000)
        )
        spec = im.materialize(
            mesh="fixture",
            expires_ms=mesh.clock() + 60000,
            models={
                "local/test": {
                    "context": 64,
                    "capabilities": ["embedding"],
                    "quality": {"general": 8000, "embedding": 8000},
                }
            },
            accounts={"test": {"window": "test", "budget": 1, "used": 0}},
            pools={"cpu": {"slots": 1, "busy": 0, "queue_ms": 0, "shadow_per_s": 0}},
            offers={
                "browser": {
                    "model": "local/test",
                    "provider": "web.wasm",
                    "account": "test",
                    "pool": "cpu",
                    "system": "page",
                    "local": True,
                    "input_rate": 0,
                    "output_rate": 0,
                    "ttft_ms": 1,
                    "tokens_s": 100,
                    "switch_ms": 0,
                    "disclosure": "full",
                    "enabled": True,
                }
            },
        )
        revision = mesh.publish(spec, expected=None)
        calls = []

        def dispatch(actor, name, offer, binding, demand):
            assert (actor, name, offer, binding["model"]) == (
                "tester",
                "fixture",
                "browser",
                "local/test",
            )
            calls.append(demand["id"])
            return page.evaluate(
                """async ([request,bytes,offer,revision])=>{
              const {webInference}=await import('/provider.js')
              const model=webInference('/node_modules/onnxruntime-web/dist/',{offer,revision,task:'embedding',
                width:1,maxTokens:2,timeoutMs:30000,load:async()=>Uint8Array.from(atob(bytes),c=>c.charCodeAt(0))})
              try {return await model.dispatch([1,2],[],request)} finally {await model.close()}
            }""",
                [demand, EMBED, offer, revision],
            )

        owner = mesh.bind(
            "tester",
            authorize=lambda *_: True,
            permitted=lambda *_: True,
            admit=lambda *_: True,
            dispatch=dispatch,
            local_only=True,
        ).resolve("inference:fixture", "tester")
        demand = {
            "schema": im.REQUEST,
            "revision": revision,
            "id": "mesh-1",
            "task": "embedding",
            "input": 2,
            "output": 1,
            "capabilities": ["embedding"],
            "deadline_ms": mesh.clock() + 30000,
        }
        owner.read(demand)
        assert not calls
        response = owner.propose(demand)
        assert (
            response["state"] == "completed"
            and response["result"] == "[1]"
            and calls == ["mesh-1"]
        ), response


def main():
    with (
        ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Handler, directory=str(ROOT))
        ) as server,
        sync_playwright() as pw,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM"), args=["--disable-gpu"]
        )
        try:
            page = browser.new_page()
            page.goto(origin + "/")
            result = page.evaluate(
                """async ([embed, classify]) => {
              const run = async (origin, bytes, task) => {
                const {webInference} = await import(origin+'/provider.js')
                let loads = 0
                const model = webInference('/node_modules/onnxruntime-web/dist/', {
                  task, offer:'fixture', revision:'r1', maxTokens:2, width:1, labels:2, timeoutMs:30000,
                  load:async()=>{ loads++; return Uint8Array.from(atob(bytes),c=>c.charCodeAt(0)) }
                })
                const positions = task==='embedding'?[]:[0,1]
                const request = {schema:'org.ozma.inference-demand/1',revision:'r1',id:'fixture-1',task,
                  input:2,output:model.capabilities().output,capabilities:[task],deadline_ms:Date.now()+30000}
                const [receipt, vector] = await Promise.all([model.dispatch([4,5],positions,request),model.infer([4,5],positions)])
                await model.close()
                return [loads, receipt.id, receipt.offer, JSON.parse(receipt.result), [...vector]]
              }
              const source = `onmessage = async ({data}) => {try {postMessage(await (${run})(...data))} catch(e){postMessage(String(e))}}`
              const worker = new Worker(URL.createObjectURL(new Blob([source],{type:'text/javascript'})))
              const pending = new Promise((resolve,reject)=>{worker.onmessage=e=>resolve(e.data); worker.onerror=reject; setTimeout(()=>reject(Error('worker timeout')),35000)})
              worker.postMessage([location.origin,classify,'classification'])
              return [await run(location.origin,embed,'embedding'),await pending]
            }""",
                [EMBED, CLASSIFY],
            )
            assert result == [
                [1, "fixture-1", "fixture", [1], [1]],
                [1, "fixture-1", "fixture", [0, 1], [0, 1]],
            ], result
            mesh_dispatch(page)
            print("Browser, worker and Ozma Inference mesh WASM dispatch passed")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
