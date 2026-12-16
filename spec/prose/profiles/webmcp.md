# WebMCP application binding — draft 1 (2026-12-16)

Optional browser-local projection of [application tasks](application-interaction.md).
The [editor's draft snapshot](https://github.com/webmachinelearning/webmcp/blob/fe892a911b288eec5dd3248d584de62117f08522/index.bs)
and [Chrome implementation](https://developer.chrome.com/docs/ai/webmcp) differ.
This profile covers imperative tools with natural language properties. It does
not require WebMCP for application startup, introduce a server or expose a
general MCP endpoint. No change to the application wire schemas is required.

## Contract

Use `webMcpBinding` from [@ozma/sdk](../../../typescript/src/webmcp.ts) with
schema-validated, reviewed definitions. Bind a single explicit task per call.
Only `read`, `call` and `write` with object arguments and object-form JSON
Schemas qualify. Names are identical ASCII task keys (1–128 letters, digits,
`_`, `-`, `.`); do not rename unsupported names implicitly. Use only values
which round-trip via JSON in the browser. Supply a synchronous, non-mutating,
non-coercing JSON Schema validator with offline references. Never compile
schemas supplied by a discovered page as trusted application contracts.

| Ozma → browser | Browser → Ozma |
|---|---|
| Name = task key, description = operation purpose. Copy input and output schemas. | Require exactly one matching name, expected origin and source window, and structurally equal schemas. Preserve the actual `Tool` handle. Ignore prose and annotations for policy. |
| `readOnlyHint` only for reads with explicit `effects: []`. Omission means unknown. `consequentialHint` for other operations or confirmation. | Keep the pinned task's original permissions, confirmation and service binding. A discovered tool never grants a right or adds a new task. |
| Callback validates input, allocates an interaction ID and asks the host to authorize before dispatch. Return just validated output; reject failed calls without private service diagnostics. | Submit validated arguments only after approval; parse `executeTool` JSON text and check the result. The host correlates the returned value to its own request ID. |

The binding is deliberately **not a lossless service export**. Preserve the
original pinned application and service as sidecars. Failure codes, identity,
authorization, receipts and deduplication cannot be reconstructed from WebMCP.
The application owns outstanding IDs, confirmation UI, replay protection and
service-side authorization. A rejection, invalid result or abort after dispatch
is not evidence that a write failed. Reconcile before retry. Never loop an
import back to its own export.

## Example

```ts
import { webMcpBinding, type WebMcpHost } from '@ozma/sdk';

const host: WebMcpHost = {
  toolManager: (window as Window & WebMcpHost).toolManager,
  modelContext: (document as Document & WebMcpHost).modelContext,
};
const scope = new AbortController();
window.addEventListener('pagehide', () => scope.abort(), { once: true });
const inspect = webMcpBinding(app, service, 'nodes.inspect', validate);
// Provider: authorize checks instance, grant, target and any required consent.
const mode = await inspect.register(host, scope.signal, authorize, dispatch);
// Consumer (alternative role): use the trusted owning window and exact origin.
const invoke = await inspect.bind(host, location.origin, window, scope.signal);
const result = await invoke(request, authorize);
```

`authorize(request, task, signal)` must resolve to true only for the exact
approved invocation. `dispatch(request, task, signal)` resolves to the operation
output, not a wire envelope. Use a secure, trusted application document. The
browser callback does not authenticate a remote agent. Do not expose secrets
or depend on event origin alone. No additional origins are requested. Abort
the scope on navigation, document replacement, tool change, logout or grant
revocation. Revalidate after restoration. Do not retry failed registration in
another API variant. An unavailable registration is a normal capability result.

## Evidence

- `cd typescript` and `npm ci` then `npm test`: draft `window.toolManager`
  registration with nested properties, approval/denial, cancellation, invalid
  data, pinned reverse binding, schema drift, ambiguous and absent tools.
- From SDK root after building, with Playwright installed:
  `python3 conformance/webmcp_browser.py --chromium /path/to/chrome`.
  Chrome for Testing 159.0.8154.6 on Linux: unavailable at defaults; with
  `WebMCP,WebMCPv2` Blink flags, `document.modelContext` flat registration,
  `tool.window`, one synthetic `nodes.inspect` dispatch and zero tools after
  abort. No live controller was contacted. Draft `tool.source` and ToolManager
  are covered by test doubles, not this browser run. Declarative HTML forms,
  cross-origin tools, streaming subscriptions and agent clients are unqualified.
