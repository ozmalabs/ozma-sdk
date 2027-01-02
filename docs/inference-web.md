# Ozma Inference browser and worker provider

`@ozma/sdk/inference-web` is an optional TypeScript entry point. Install
`onnxruntime-web@1.22.0` in the host and serve `ort-wasm-simd-threaded.mjs`
and `ort-wasm-simd-threaded.wasm` from its `dist` on the application's origin.
Use a trusted path without redirects. The host supplies verified model bytes
and tokenizer output. Only the single-threaded WASM CPU backend is enabled.
The default SDK entry point has no ONNX dependency.

```ts
import { webInference } from '@ozma/sdk/inference-web'

const model = webInference('/runtime/', {
  task: 'embedding', offer: 'local/minilm', revision: verifiedRevision,
  width: 384, maxTokens: 64, timeoutMs: 30000, load: loadVerifiedBytes,
})
const vector = await model.infer(tokenIds)
await model.close()
```

`capabilities()` describes the local offer without loading weights. `prepare()`
is optional. Calls share a lazy session per binding and serialize across bindings
in one realm. Each realm uses one runtime path. A failed request is never
automatically repeated. `close()` is terminal, releases the session after work
drains and rejects queued calls. Deadlines cover waiting, loading and inference;
they suppress late results but do not interrupt an active WASM kernel. Use a
dedicated worker for hard termination. The host owns application policy, asset
integrity, model selection, permissions, revocation and storage.

## Optional model packs

`webModelPack(policy, host, create)` manages a single optional upgrade. Declare
the stable ID, exact byte length, SHA-256, same-origin URL, dedicated cache
namespace and trial limits (`memoryGiB`, `threads`, `iterations`, `maxMs`).
The host supplies origin, optional Cache Storage, device memory and thread
estimates, a monotonic millisecond clock and a session factory. A session must
load the verified Blob, probe with a fixed local example and support close.

Call `activate({source, mode, persist, signal})`. Automatic and bundled modes
only accept `source: 'saved'`. Explicit mode also accepts a Blob or `'download'`.
Automatic activation checks hardware before reading cached bytes, warms up once
and compares rounded mean probe time against the inclusive latency limit.
Missing hardware evidence or a slow trial leaves the bundled provider selected.
The host handles rejected activations and displays the returned reason. A corrupt
saved pack remains removable. Persisting a new pack requires explicit opt-in;
failed storage leaves the verified session available temporarily. Aborting the
signal closes the session; it does not undo an already submitted cache write.
`remove()` deletes the entire dedicated cache. Do not share it across models.
`verifiedPack` also checks transferred data at the worker decoding boundary.

## Local profiles of `org.ozma.inference-demand/1`

`dispatch(ids, positions, demand)` accepts one admitted request. `task` and
the single capability must match the binding. The input count equals the
number of nonnegative token IDs, and output count equals the vector width or
label count. `deadline_ms` is absolute Unix time. Set the binding revision to
the trusted graph revision for mesh dispatch. Standalone `infer` generates
realm-local IDs and uses the host's model revision. Output units are scalar
values, not generated tokens. Use zero-rate local offers with sufficient
context for both counts. Profile limits: 8192 input IDs, 16384 output values,
300000 ms. The host may tighten these limits.

- `embedding`: batch one, int64 `input_ids`, all-ones `attention_mask` and
  optional zero `token_type_ids`. First output is float32 `[1,tokens,width]`.
  Mean pooling and L2 normalization produce one vector. Do not pass padding.
- `classification`: int64 `ids` and a strictly increasing vector of `positions`
  pointing into the input. `logits` must contain one finite float32 score per
  label. The host owns label ordering, thresholds and abstention.

The [mesh](inference-mesh.md) dispatch receipt contains `id`, `offer`, `input`,
`output`, `elapsed_ms` and a JSON vector encoded in `result`. `infer` returns
the decoded Float32Array. A trusted mesh host must perform authorization,
admission, input lookup, offer and revision binding, deduplication and settlement.
The provider is not an RPC endpoint or an accounting authority. Never trust a
remote browser receipt as evidence of usage without independent verification.
The graph-only contract remains unchanged.

From `typescript/`, run `npm ci && npm test`. With Python Playwright and Chromium
available, run `PYTHONPATH=../python python3 test/inference_browser.py` (optional
`CHROMIUM` executable override). The test executes two generated ONNX fixtures
in a page and worker, then routes a real Python mesh reservation through the
page, checking that preview dispatches zero times and proposal dispatches once.
