# Application, interaction and presentation hints — draft 1

An application defines what can happen. A presentation suggests how to ask.
A local Rust application can execute under native widgets, browser WASM, a
terminal or a noninteractive process. A remote application may use the same
tasks; execution location is independent of display, input and transport.

The proposed [interface intent profile](interface-intent.md) binds mandatory
operational constraints to application revisions separately from optional hints.

## The four layers

1. [Application](../../schemas/display/application-draft-1.schema.json) defines
   local and service-owned state slots and named tasks. Resolve each task by
   exact `(contract, revision, operation)` in a pinned
   [service contract](../../schemas/core/service-contract-v1.schema.json).
   Use its purpose, input, output, failures, effects, assumptions and recovery
   rules. Inputs in this profile are named objects. Require an explicit adapter
   for scalar signatures; never guess the wrapper field name. Resolve packaged
   schema references offline from the same snapshot. Use `inputFrom` for
   service dependencies. Bind a successful result to `updates` only when the
   destination is service-owned and its value schema matches the output.
2. [Interaction](../../schemas/display/interaction-draft-1.schema.json) is a
   typed local transition, invocation, return or failure. Input must validate
   before dispatch and results against the selected operation before use.
   A local transition can only change a local slot. Editing selection, changing
   view, restoring drafts and rendering never invoke a task implicitly.
3. [Presentation hints](../../schemas/display/presentation-hints-draft-1.schema.json)
   are optional. Resolve every binding against the exact application revision.
   Names and stable task IDs are case-sensitive. Labels, ordering, key bindings,
   control kinds, natural language and physical affordances carry no authority.
   Consumers may ignore hints. Offer defaults from the contract when absent.
   A missing capability, ambiguous command or unsupported mandatory constraint
   requires an explicit unavailable result, never a weaker substitute.
4. Resolve into existing [Widget IR](../../schemas/display/ir-v1.schema.json),
   [authoring packages](app-authoring.md), terminal views, command grammars or
   other controls. A widget hint refers to a widget ID in the associated
   package. Resolve it before use, preserve its required constraints, and
   fall back to another admissible view if absent. The graphical package is
   optional. No fake window is needed for a CLI. For live windows retain
   [application identity](application-identity.md); execution and grants are
   still governed by the [portable runtime](portable-app-runtime.md).

## Binding and execution rules

Validate JSON without duplicate keys and resolve schemas offline. Keep the
application, service contracts and optional hints in one reviewed snapshot;
do not merge documents by a matching display label or revision alone. Bind
interaction records to a trusted running instance, caller and session out of
band. The IDs in a message are not proof. Only accept configured operations;
never interpret presentation text, arguments or assets as code or endpoints.
Imported definitions require the same trust review as authored definitions.

Check current service permissions, target scope and preconditions on every
operation. `confirmation: true` requires an explicit decision bound to that
caller, action, target, arguments and current state before effects. Neither an
input event nor a wire flag proves consent. Providers may require stronger
policy. When no acceptable mechanism exists, refuse. Denial changes no service
state. Do not reuse a request ID within an instance/session. Correlate each
terminal outcome to one outstanding task and ID; reject stale or duplicate
responses. A correlation ID is not a durable idempotency guarantee. Serialize
updates to the same slot or use provider revisions to exclude stale writes.
The reference trace reader has no provider revision evidence, so it rejects a
second outstanding update to one slot. It does not determine whether a failed
operation is safe to retry.
On lost replies reconcile against the provider before another mutation. Never
replay a trace against a live provider. On disconnect mark cached state stale;
on sign-out discard caller-specific state. Retain the same selected entity,
drafts and pending identities across layout changes within a session.

## Bidirectional profiles and research

Compatibility is semantic within the specified subset. Import maps an external
definition or interaction to the shared model; export projects back to that
format. Preserve non-encodable source metadata separately with a translation
report or reject it. Never infer missing grants, confirmation, effect types or
service identity from a control. Reject unknown major versions. Legacy Widget
IR and application graphs continue to work without these companions.

| Boundary and source | Projection and reverse mapping | Evidence / limit |
|---|---|---|
| [OpenRPC](https://spec.open-rpc.org/) | One by-name method per task; descriptors from required/optional properties of a closed object. `info.title/version` identify the app, `x-ozma-task` carries the task binding and `x-ozma-state` the slots. Import against the exact service catalog; regenerate and compare signatures. | Canonical 1.3.2 subset only. Retain hints and service files alongside the document. Generic descriptions without policy need an explicit author-supplied mapping. Restrict payload schemas to the intersection of the two dialects and check the exported document against the released meta-schema. |
| [JSON-RPC 2.0](https://www.jsonrpc.org/specification) | Task ↔ method, arguments ↔ named params, string request ID ↔ id, value ↔ result. Failure uses `-32000`, declared failure name in message and typed detail in data. Recover response task from pending requests. | No batches, reserved `rpc.` methods, positional params or notifications. Transport failures are not application results. |
| Widget IR and [Gio.Action](https://docs.gtk.org/gio/iface.Action.html) | ActionRef key, params, permissions ↔ task, named arguments, required permissions. A native action name and typed variant activate that task. Map enabled state to availability, never a grant. | Canonical resolved ActionRef and one stateless GAction `a{ss}` vector; preserve static templates and unrelated fields in the source. Stateful GActions require a separate state binding. |
| [JSON Forms](https://jsonforms.io/docs/uischema/controls/), [DOM events](https://developer.mozilla.org/en-US/docs/Web/API/CustomEvent/detail), [ARIA buttons](https://www.w3.org/WAI/ARIA/apg/patterns/button/) | Bind edits by JSON Schema property scope. On explicit activation emit `ozma:interaction` with a cloned event in `detail`; route outcomes by ID. Use accessible names, keyboard activation and logical focus. | DOM event round trip in Node. JSON Forms is design guidance, not an arbitrary UI-schema importer. Browser runs the app locally; selection and filtering need no server UI. |
| [Ratatui model/update/view](https://ratatui.rs/concepts/application-patterns/the-elm-architecture/) | Project selected ID to current row and resolve input back by stable ID. Navigation and resize are local; explicit activation maps to one task. | Test backend with reordered rows. Restore terminal on exit; no dependency on colour alone. |
| [clap](https://docs.rs/clap/latest/clap/struct.Command.html), [argparse](https://docs.python.org/3/library/argparse.html), [CLI guidelines](https://clig.dev/) | Canonical argv is command tokens, `--`, then required string values in positional order. Omit executable, never shell-split or interpolate. Resolve an unambiguous command and reconstruct named arguments. Non-string or optional inputs use structured RPC instead. | CLI path stability is an interface promise once published. Structured mode emits one return/fail record on stdout, diagnostics on stderr, no colour or prompts. Exit 0 success, 2 usage, 3 denied, 4 unavailable, 5 uncertain, 1 other failure. |
| Voice, device, spatial and automation | Phrases, physical controls and anchored targets propose tasks with explicit arguments. Resolve ambiguity before confirmation. Present results as speech, device feedback or scene state. Automation uses typed calls. | Hint vectors only for voice, devices and spatial targets. No speech recognition or device qualification. |

## Reproduce

The [controller vector](../../../conformance/golden/application-interaction.json)
is illustrative, not a claim about deployed controller routes. It lists nodes,
selects locally, inspects a node, receives a denial and later confirms focus
from a separate invocation. The [reference tool](../../../tools/application_interaction.py)
checks records and replays data only. The [Rust crate](../../../rust/ozma-interaction)
provides Serde wire types, not an authorization engine or renderer.

```sh
python3 -m unittest discover -s conformance/suites/core -p test_application_interaction.py -v
node --test conformance/suites/core/application-consumer.mjs
cargo test --locked --manifest-path rust/ozma-interaction/Cargo.toml
cargo check --locked --manifest-path rust/ozma-interaction/Cargo.toml --target wasm32-unknown-unknown
```

PyGObject enables the live Gio test. For external signature validation set
`OPENRPC_META_SCHEMA` to the local [1.14.9 release](https://github.com/open-rpc/meta-schema/releases/tag/1.14.9)
`open-rpc-meta-schema.json` and `JSON_SCHEMA_TOOLS_META` to a local copy of
[its dependency](https://meta.json-schema.tools/). Normal runs require no network.
