# Live application identity companion (draft 1)

The [identity companion](../../schemas/display/application-identity-draft-1.schema.json),
`org.ozma.application-identity/1`, associates live app and binding identities
with nodes in an existing [Application Graph v1](../../schemas/display/application-graph-v1.schema.json).
It leaves the v1 schema and existing app/window definitions intact. Consumers
may use a definition-only graph without this companion. A companion is for
the graph snapshot delivered alongside it: `graph_revision` must match, and
each `node_id` refers to exactly one node in that snapshot. A revision number
is not a globally unique graph selector; do not join independently obtained
graphs by revision alone. Use the [app authoring profile](app-authoring.md)
for application definitions and [C1](../core/session-plan.md) for planning and
interaction authority.

## Identities and scope

* **Definition:** `app_id` is the application registry ID. `window_id` is
  the logical window from that definition; the legacy default is `main`.
* **Running instance:** `instance` contains `app_id`, `host` (a scoped
  resource), and the opaque host-issued `instance_id`. Equality uses all
  fields. The host owns execution and state. A replacement app process must
  not inherit an old ID unless the host asserts and preserves that same
  runtime's identity; receiver reconnects do not create or retire runtimes.
* **Window:** `window` pairs the full instance with the logical `window_id`.
  Two running instances can each have a different `main` window. The window
  retains its identity while its receiver or display changes.
* **Presentation binding:** `presentation_binding` pairs the full window,
  an instance-local `binding_id`, the scoped `receiver`, and its logical
  `display_id`. The instance plus `binding_id` identifies the binding; the
  ID is unique across that instance's windows for the lifetime of the
  instance. Receiver and host may have different scopes. `display_id` is
  not a native monitor index, capture track, graph port or interaction
  endpoint. Bindings grant no control or other permission.

Logical identifiers are case-sensitive, 1–128 code points, with at least
one non-whitespace character and no U+0000–U+001F characters. Consumers
preserve the exact strings. Graph node IDs are opaque graph-local keys,
not portable substitutes for structured references.

## Companion joins and binding lifecycle

Application rows name an application node and an `instance`; window rows
name a window node and a `window`, with an optional `presentation_binding`.
For a window row the parent application row must identify the same instance;
the v1 `application_id` and `window_id` must agree. A binding must match the
row's full window, and `display_id` must match the v1 node's selected display.
Reject conflicting node, instance, window, or binding identities within a
companion. Unrelated legacy graph nodes need no companion rows.

The graph shows at most the binding selected for that window in the current
view. It is not an inventory of all bindings; independent views can present
the same window with different bindings. The registry treats re-registration
of an identical active binding as idempotent; it rejects changed attributes
under the same ID and reuse of a retired ID. Prepare a replacement with a
new binding ID while keeping the `WindowRef`; retiring the old binding
does not retire the runtime. Binding identity does not prescribe an atomic
cutover, media continuity, or input handoff.

## Mapping the runtime projection

The Ozma runtime at [`de5b3581e`](https://github.com/ozmalabs/ozma/tree/de5b3581ec1153f01202ba5499c4dd646fb386ba)
uses `controller/app_identity.py` for the three structured references,
`controller/ozma_apps.py::OzmaAppRegistry` for instance snapshots and
bindings, and `controller/native_ui_sets.py::compile_application_graph`
for projection into existing Remote Display IR frames. The binding and
placement routes are under `/api/v1/apps/{app_id}/remote-display-ir`; an
instance lookup combines the path `app_id` with `host_scope`,
`host_resource_id` and `instance_id`. `binding_id` selects a view within
that instance. When the compiler
has a runtime selector it emits experimental `instance`, `window` and
`presentation_binding` fields on graph nodes under the v1 marker. These
fields are outside strict v1. `project_controller_graph` extracts those
exact fields into the companion, joining via each existing `node.id` and
retaining the v1 fields including placement. Do not parse the controller's
`app-instance:[…]` or `window-instance:[…]` IDs to recover live identity.
The draft companion is an SDK projection; the runtime's HTTP payloads are
unchanged, and a v1-only consumer of an experimental live graph needs the
projected graph.

Legacy frames omit the live fields, continue to use definition/window
IDs, and read saved `window_targets` and `window_placements` by app and
logical window. The controller keeps placement and frame-delta bookkeeping
per live binding; it neither migrates saved geometry into a runtime nor
writes live placement into a definition-level slot. Unbinding or replacing
the presentation leaves the host-owned snapshot separate. Keep deltas
on the binding stream that owns their base; a new binding can start with
a keyframe. A snapshot and its companion do not prove the frame rendered
successfully or that interaction actions are supported.

See the runtime's [C3 integration plan](https://github.com/ozmalabs/ozma/blob/de5b3581ec1153f01202ba5499c4dd646fb386ba/docs/core-build-integration-plan.md)
and the SDK [fixture](../../../conformance/golden/application-identity-draft-1.json).
The standalone run checks two instances, same-window rebind, legacy v1,
and malformed or stale joins. The optional cross-consumer run exercises
projection against the runtime's actual controller compiler and Pydantic
models (requires Pydantic v2).

```sh
python3 -m unittest discover -s conformance/suites/core -p 'test_core_application_identity.py' -v
OZMA_RUNTIME_ROOT=/path/to/ozma python3 -m unittest discover -s conformance/suites/core -p 'test_core_application_identity.py' -v
```
