# Web service binding and Ozagia console — draft 1

The [binding](../../schemas/core/web-service-draft-1.schema.json) projects a
pinned [service contract](../../schemas/core/service-contract-v1.schema.json)
to same-origin HTTP. An application selects a task, resolves its service ID,
revision and operation, then uses the route by operation key. A server reverses
the unique method/path pair to the same operation. Keep bindings in the trusted
deployment, never in a widget, model response or untrusted page. This is the
web service itself; [WebMCP](webmcp.md) is optional tool presentation.

## Protocol

- Require exact contract ID/revision, distinct routes and schema-valid records.
  Validate named arguments before dispatch and on receipt. GET accepts only
  scalar query fields of reads/subscriptions, one per name, percent-encoded.
  Parse numbers and booleans according to the input schema. POST carries one
  UTF-8 JSON object. Refuse ambiguous members, redirects and undeclared inputs.
  A POST can be a preview: HTTP method alone does not determine effects.
  Only an explicit `effects: []` on a read permits classifying a lost reply as
  effect-free. Every GET route also requires explicit `safeGet: true` evidence
  in the trusted route binding; it may bind only a read or subscription and does
  not override declared effects. Existing reviewed GET mappings are not proof
  of safe replay. Route `subject` metadata maps one input field to the matching
  field in JSON responses and SSE snapshots; when configured, the output must
  contain that subject and equal the named input. Never hardcode service-specific
  field names.
- The browser supplies session cookies to the same origin. Never put credentials
  in URLs, task inputs, fixtures, model context or storage logs. Host verifies
  Origin, principal, role, target and policy independently of the client.
  Named-session POST requires the configured CSRF header. Local token mode is
  an explicitly configured operator path, never fallback after OIDC failure.
- Require the declared status and JSON schema. Reject duplicate object member
  names before parsing, including nested provider errors. Preserve additional
  provider fields as private data; declared outputs are minimum projections, not
  a disclosure allowlist. Preserve status, provider code, optional retryability
  and validated retry-after metadata separately from effect uncertainty; the
  binding never retries. On lost/invalid success or uncertain effect reconcile
  with the authoritative owner. Request correlation is not an idempotency key.
- `snapshot-sse` uses GET `text/event-stream`. Validate each decoded `{event,data}`
  against the subscription output. Comments are heartbeats, `snapshot` replaces
  the visible state for its configured subject, `problem` reports degraded service and `end`
  closes the binding. This is not a sequence of terminal interaction replies.
  On loss reauthorize and request a fresh snapshot; no cursor is implied.
  Check permission before headers and throughout the stream. Close on end,
  revocation, navigation or account change and invalidate cached private rows.

## Ozagia binding

Use the [console contract](../../contracts/ozagia-console-draft-1.json),
[route table](../../contracts/ozagia-console-web-draft-1.json), [application](../../../conformance/golden/ozagia-application.json)
and optional [hints](../../../conformance/golden/ozagia-hints.json) together.
`session` is host-only. Mode, selection and draft changes are local. `auto`
resolves visibly to setup, project or agentic; it never chooses a wider grant.
Permissions in the fixture are logical requirements to map to provider checks,
not new Ozagia roles. System access is required for the legacy status, graph
and research routes. The code graph is not an authoritative setup graph.

Preview and submit preserve the same request, session, intent and idempotency
key. Bind review to actor, scope, policy version and digest. Preserve provider
reauthentication and WebAuthn challenges outside the model. A 201 submit may
create an approval request instead of starting work. Only a distinct authorized
approver can decide against the reviewed digest; only the requester can
withdraw. Cancel targets an active session, not a pending request. Inspect
the journal and receipt after loss. No inferred write or automatic model call.

The [repository-context service](../../contracts/repository-context-draft-1.json)
remains a separate numeric loopback HTTPS client with leaf pin, bearer grant
and approved files. Retain the existing [inference request](../../contracts/inference/request.schema.json)
and [result](../../contracts/inference/result.schema.json). Never transfer those
credentials to the console, WebMCP or a browser. The legacy graph listener,
MCP server, research CLI and agent socket are not browser routes.

## Consumer and evidence

```ts
import { webService } from '@ozma/sdk';
// Prevalidate both documents. validate is a synchronous offline JSON Schema check.
const client = webService(binding, service, validate);
const runs = await client.call('runs', {}, {signal});
const stream = client.stream('events', {id});
// Host opens stream.url and passes each decoded event to stream.accept(type, data).
// POST requires approvePost(name, args) returning {csrf} or explicit {localOperator:true}.
```

The Rust `ozma-interaction` crate supplies wire types for Axum, WASM and native
consumers. The TypeScript client is a browser transport, not a policy engine.
Run `npm test` in `typescript`, `cargo test --locked` in `rust/ozma-interaction`,
and the SDK core conformance suite. To exercise a reviewed Ozagia source tree,
from its root with test dependencies and `jsonschema` installed:

```sh
PYTHONPATH=src:tests .venv/bin/python -m pytest -q "$SDK/conformance/ozagia_console_provider.py" -o markers=runs_default
```

2026-12-16: local Ozagia `aed0994` plus working changes. The optional probe
checks all 16 bound method/path pairs, including a real disposable HTTP server,
agent socket, simulated model and sign-in, SSE, duplicate submit, withdrawal,
stale approval and CSRF refusal. [Residual inventory](../../../conformance/golden/ozagia-console-residuals.json)
accounts for another 53 method/path pairs found statically; they are not
callable through this draft. Recheck dynamic routing, auth, downloads and
assets separately. No production identity provider, Rust server, or complete
site parity is claimed.
