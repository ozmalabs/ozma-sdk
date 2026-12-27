# Interface intent and translation delivery plan

2026-12-17 · Proposed extension to the [delivery DAG](sdk-delivery-dag.md).
[Draft specification](../spec/prose/profiles/interface-intent.md). The [work packages](#work-packages) describe the initial gates.
See the local SDK checkpoints below for partial implementation and remaining
consumer tests. Keep these results separate from the original 28-node counts. Start with fixtures against pinned candidates; require actual
consumer evidence before marking an integration qualified.

## GTK and Qt libraries: widgets to intent

The SDK now includes `ozma_sdk.gtk_intent` and `ozma_sdk.qt_intent` for
capture and reconstruction of supported widget trees. Both use `ozma_sdk.widget_intent` to
emit revision-bound Application IR and InterfaceIntent. Call on the toolkit UI
thread after constructing and showing the form. Use stable, unique GTK widget
names or Qt object names. Unnamed controls receive positional IDs; avoid binding
those IDs across changes in layout or membership.

```python
from ozma_sdk import gtk_intent, qt_intent

bindings = {"save": {"contract": "org.example.editor", "revision": "1",
                     "operation": "save", "permissions": ["write"],
                     "confirmation": True}}
gtk_records = gtk_intent.translate(gtk_root, "editor", bindings=bindings)
qt_records = qt_intent.translate(qt_root, "editor", bindings=bindings)
```

The initial subset covers windows, groups, labels, text entries, toggles and
buttons. Budget: 256 nodes and 32 levels. The `org.ozma.widget-import/1`
extension records the ordered nodes and diagnostics for unsupported, inactive
and unbound controls. Unbound widgets produce no executable controls. The
importer never calls signal handlers or reads editable field contents. Captions,
placeholders, names and window titles are included; review them for sensitive
data before distribution. A task declaration grants no execution authority.

**Evidence:** `test_widget_intent.py` compares equivalent GTK4 and PyQt5 forms,
checks both JSON schemas and excludes password and editable values. PyQt6 and
PySide6 support is unqualified. See the [native build and API](../native/widget-intent/README.md)
for GTK4 C and Qt5 C++ snapshots that use the shared Rust compiler.

### Live bridge checkpoint

`gtk_intent.render(records)` and `qt_intent.render(records)` construct new
toolkit controls. Use the destination toolkit's UI thread and initialize its
application first. GTK4 and PyQt5 support a common subset of simple forms.
Groups use a generic layout. Lists, trees, tables, ranges, progress, choices
and multiline editors preserve structure only; data, ranges and behavior need
separate bindings. Unsupported controls fail rendering. Menus are Qt-only.
The libraries do not reproduce original geometry, styling or application code.

```python
from ozma_sdk.widget_stream import apply, authorized_dispatch

view = None
def receive(frame):
    global view
    view = apply(view, frame)

stop = gtk_intent.watch(gtk_root, 'editor', receive, bindings=bindings)
# Supply trusted owner callbacks. The owner checks authority and revision again
# in the same transaction as any effect.
dispatch = authorized_dispatch(view, current_revision, authorize, confirm, invoke)
qt_root = qt_intent.render(view, dispatch=dispatch)
# Call stop() before destroying the GTK root.
```

GTK property notifications and Qt events schedule a coalesced observation on
the UI thread. A periodic fallback checks metadata every 250 ms by default
(50–60,000 ms). The
initial frame starts from an empty base. Later frames use OzmaDelta JSON edits
indexed by widget ID, including order and revision. Gaps require a fresh
snapshot. This is sampled state: transient events between samples may be lost.
The example shows the two APIs; across processes transport frames through an
authenticated channel. For automatic remounting, pass frames to
`widget_destination.Destination(toolkit, app_id, mount=swap, dispatch_factory=bind,
preserve=['name']).receive` on the destination UI thread. `swap(old, new)` owns
the container and old-root disposal; `bind(records)` supplies a trusted dispatch
function. Compatible metadata frames update existing controls in place. For
stable named box layouts the Python GTK and Qt destinations can insert/remove
labels and groups and reorder or reparent existing children. The supported
children are groups, labels, text inputs, buttons and toggles. Changed bindings,
added interactive controls or unsupported layouts require a new tree. Previous callbacks are
fenced after the swap. Preserve only stable, explicitly trusted entry or
toggle names within the same principal. Leave `preserve` empty for private fields.
Keep task policies local and approved. A matching revision checks consistency,
not publisher identity. Only pass a trusted dispatch function. The helper calls
`authorize(app_id, task_id, permissions)`, then `confirm(widget_id, value)` if
required and `invoke(revision, task_id, value)` on success. Buttons send null,
toggles send a boolean and single-line inputs submit on Enter. The owner handles
durable idempotency and lost replies. A missing callback leaves actions unbound.

For same-process handoff, `widget_session.Drafts(records, ['name'])` has
`capture(records, {'name': entry})` and `restore(records, {'name': new_entry})`.
It transfers local text, selection and focus requests for explicitly named entries
at the same revision. It refuses password entries and conflicting destination
drafts. Never serialize this object, accept arbitrary source widgets or use it
across principals. For explicit restart recovery, open
`widget_session.DraftStore(path, principal, app_id)` in a trusted local
directory. `version, navigation = store.load(drafts)` loads a matching revision
and field set. After capture, use `version = store.save(drafts, version, ids)`
with up to 64 stable navigation IDs. `store.clear(version)` leaves a versioned
tombstone. Close the store on shutdown. Stale writes fail; preserve unsaved
local edits and review the competing version. SQLite stores text in plaintext
with owner-only file permissions. Recheck grants before restore. Only the host
can decide which navigation IDs remain valid.

### Explicit read-only models

`widget_models.render_model(model, toolkit, dispatch=None, *, gtk_tree_ids=False)`
renders with `toolkit='gtk'` or `toolkit='qt'`. It supports
bounded, versioned `table` (columns/rows), `tree` (nested nodes), `menu`
(enabled items) and `document` (paragraphs of literal text runs with bold and
italic flags) models. Supply a nonnegative integer `revision`. Menu callbacks
receive `(revision, item_id)` for the owner to authorize. These models require
explicitly provided data; toolkit observation does not scrape document text,
table cells or tree members. Arbitrary rich formatting and native C/C++
data-model translation remain open.

GTK4 read-only trees retain one backing column by default, so `(label,) = row`
continues to work. Only pass `gtk_tree_ids=True` when all consumers of that
tree accept `(label, node_id)` rows. Column 0 is still the only displayed
column. The option requires a boolean; enabling it for other models or Qt
raises `ValueError`. PyQt5 trees retain IDs in column zero's `Qt.UserRole`.
IDs are mutable model-local metadata, not authorization or table row keys.

### Editing and multi-document recovery

`widget_edit.editable_table(model, toolkit, emit)` presents editable cells.
GTK Commit and Qt Ctrl+Return emit a proposal. Apply only through a trusted
owner. `propose_edit(model, proposal, authorize)` validates the exact model
revision, builds a reversible OzmaDelta change and requires an explicit `True`.
Supported edits are `cell`, `rename`, `move` (with the prior parent in `before`),
`replace_run` and `insert_paragraph`. Re-render with the committed model before
more edits. The [native editors](../native/widget-intent/README.md) also support
tree renames and styled run replacements. The generic viewers remain read-only.

```python
from ozma_sdk.widget_archive import DocumentStore

with DocumentStore(source_db, principal, app_id) as source:
    version = source.save('orders', table, expected_version=0)
    version = source.edit('orders', proposal, version, authorize_edit)
    pin = source.export(image, authorize=may_export,
                        active_navigation={'document': 'orders'})
with DocumentStore(target_db, principal, app_id) as target:
    target.import_archive(image, pin=pin, authorize=may_import,
                          expected_versions={'orders': 0})
```

Use dedicated trusted directories. The private SQLite database and read-only
OzmaPack image contain plaintext documents. Verify the pin independently and
transport over an authorized channel. Recheck local identity and policy before
passing the boolean export/import decisions. The edit callback receives
principal, app ID, document ID and change request. Archives carry up to 128
documents within a 2 MiB payload. Navigation uses `route`, `document` and
`selection` IDs. Restore requires exact destination versions for all incoming
documents. Existing documents accept identical replay or a single successor
whose predecessor digest matches. A conflict aborts the batch. For missed
versions, restore to a separate database and reconcile explicitly. This is
operator-mediated exchange; it does not transfer credentials or auto-merge.

### Durable edits and disconnected exchange

Construct `widget_autosave.WidgetAutosave(store, document_id, authorize)` only
after the user opts into private local storage. Pass each explicit edit to
`propose`, update the view from its returned model, call `tick()` from the
event loop and forward `event('leave')`, `event('close')` and other declared
flush events. The shared save policy supplies idle and maximum delays. The
session immediately journals the draft, then checks authorization again for
the accumulated delta. A successful flush commits and removes the exact draft
in one transaction. A competing draft fails the token check. A changed base
retains a durable `conflict`; review it against the current model before
calling `resolve(expected_version, merged_model)` with an advanced revision.

For disconnected peers, keep a trusted copy of the last shared `store.load(id)`
for each document, or `None` for a new document. For example:

```python
from ozma_sdk import widget_sync

pin = widget_sync.export(source, path, bases={'orders': None}, authorize=may_send)
widget_sync.apply(target, path, pin=pin, authorize=may_receive,
                  expected_bases={'orders': {'version': 0, 'hash': None}},
                  conflict_dir=private_directory)
```

Transfer the pinned image through an approved channel. For subsequent changes
use the shared version and SHA-256 of the normalized model serialized as UTF-8
JSON with sorted keys, literal Unicode and compact separators. List only changed
documents in `expected_bases`. Each existing document advances one store version
per exchange. List-valued changes carry the prior and new list. A conflict
rolls back the batch and retains the image in the private directory. Identical
replay is safe. Operators manage retention and reconcile missed versions using
separate snapshot recovery. No background network connection is opened.

**Remaining gates:**

1. Extend T0 with toolkit versions, widget provenance, typed ranges, tables,
   text editors and explicit losses for custom drawing and opaque subtrees.
2. Extend T2 with opt-in signal observers, revisioned patches, focus and
   selection, permission withdrawal, reconnection and feedback-loop prevention.
3. Expand the tested GTK → Qt → GTK form round trip to the full pilot and
   compare durable effect counts and recovery under disconnects.
4. Qualify GTK and Qt accessibility through T4 and run native C/C++ consumers
   alongside the Python bindings. Keep Qt Designer file import as a separate T1 gate.

## Shared pilot and oracle

The [world and workspace track](world-workspace-plan.md) extends this trace
to mixed terminals, illustrated conversations, embodied agents and physical
objects. Its evidence gates are separate from I0–I5 and T0–T4.

Use two nodes both labelled Studio in different meshes. Initially A is active,
B is selectable. Select B, edit a draft, change layout and reorder rows. B stays
selected, A active, draft intact, zero effects. Disable B before confirmation:
refuse. Re-enable under a new revision: old confirmation fails. Confirm freshly
and activate once. Lose the reply, then reconcile from the owner: B becomes
active with exactly one effect. Remount with reused row IDs and revoke access:
old input fails, hidden values disappear. Repeat in both translation directions.

Record instance, scoped entity, generation, state before/after, normalized
interaction, rule outcomes, owner receipt and effect count for each step.
Compare authorized traces with the headless core, allowing presentation-only
differences. A refused unsupported step is a negative test, not parity.

## Work packages

| ID | Needs | Lead | Deliverable and exit check |
|---|---|---|---|
| I0 | A1 candidate | SDK | Pin application, identity, authoring, attention and translation examples. Map reused fields and gaps. Register draft companion, vocabulary, host snapshot and resolution evidence schemas with offline references. Validate positive pilot and duplicate, dangling, stale and unknown-rule negatives. |
| I1 | I0 | SDK | Contract IR codecs and independent reference checker. Round-trip both revision directions, preserve opaque fields, refuse downgrade that loses a guard. Exercise all/any, inactive and unknown conditions, alternatives and unassessed witnesses. |
| I2 | I1, R2 candidate | SDK + controller | Portable Rust resolver and verifier, native and WASM. Test zero-step reachability, split vs indivisible groups, single writer with mirrored views, continuous feedback, held input on remap and preference stability. Distinguish conflict, unknown and budget exhaustion. |
| T0 | I0 | SDK | Directional adapter matrix, capture/provenance and per-feature loss records. Pin static, reactive, terminal and visual inputs. Test static effect vs reactive read-only, stale review and inferred control refusal. |
| T1 | T0, I1 | SDK | Inert HTML form and Qt Designer `.ui` subsets. Round-trip unchanged bytes; edit labels, ranges and disabled state; independently parse both outputs. Preserve unknown extensions or refuse conflicts. Signal-only handlers stay unbound. |
| T2 | T0, I1 | Ozagia + SDK | Live Svelte/DOM bridge on a non-production console slice. Test snapshot/patch gaps, focus, property-only changes, duplicate events, reorder, reconnect, permission loss and exactly one owner effect. Compare source-driven and Ozma-driven transitions. |
| I3 | I2, A3 pilot | Controller | Same Rust core headless, native Widget IR, locally executing browser WASM, PTY and piped CLI. Run shared trace; change theme and topology during editing. Demonstrate local navigation offline and explicit refusal of unmet continuous feedback. |
| I4 | I2, A2 pilot | OzmaOS | Advertise topology, input, feedback, audience and mode changes. Disconnect a display during handoff; verify no dual writer, no stale activation and redaction. Record memory, latency and fallback on an 8 GB class host; identify simulations. |
| I5 | I2, media owner fixture | Media | Bind playback, decoder and audio destination by identity. Remove a turning encoder, change destination and withdraw a feedback channel. Verify confirmed state, cancelled deltas, no retargeting and partial availability. |
| T3 | T1, T2, I3 | SDK + consumer leads | Import → Ozma → different target and back, including a typed CLI source. Supply explicit test handlers for executable subsets. Compare edited outputs and traces; reject static-only live feedback, visual-only activation and source-dependent standalone claims. |
| T4 | T3, I4 | OzmaOS + platform owners | Qualify AT-SPI, UI Automation and macOS AX separately on native hosts. Verify exported accessibility semantics and live source actions, revocation and opaque regions. Keep untested platforms unassessed. |
| IQ | I3–I5, T3, Q1/Q2 readers | SDK + consumers | Publish candidate evidence locally by adapter, version, direction, host and mode. Independent reader checks binding witnesses and traces, including deliberately corrupted evidence. Require T4 separately for each native bridge claim. |

## Local SDK checkpoint — I2 native/WASM verifier

State remains `candidate` for SDK-local reference checks; this does not establish a controller consumer, renderer, host authority or qualified integration.

| Work | Revision and command | Result and limitation |
|---|---|---|
| I2 Rust resolver/verifier | SDK base `7cc44e9e12fc1c915cd908d514e6aacca0d3a7ba`; boundary hardening `ae097194acb1977202ae5b8dfe6e82ea3e598c1f`; test cleanup `b67670561516f78f03fb57ef97cac4285a4c0136`. After cleanup, `cargo test --locked --manifest-path rust/Cargo.toml -p ozma-interaction --test interface_intent` → 9 passed with no warning; `cargo check --locked --manifest-path rust/Cargo.toml -p ozma-interaction --target wasm32-unknown-unknown` passed; `rustfmt --edition 2021 --check rust/ozma-interaction/src/interface_intent.rs rust/ozma-interaction/tests/interface_intent.rs` passed. Focused `interface_intent` integration test has 9 cases. Verifier covers pinned snapshot/references, topology, witnesses, supported group constraints, active mandatory bindings and bounded work; candidate-plan selection is deterministic. Fixture SHA-256 `f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9fa3`. | Candidate only; plan generation, full predicate family, zero-step reachability, continuous feedback, preference/remap behavior, true mirrors, renderer and consumer evidence remain open. |
| T1 bounded source adapters | SDK base `7cc44e9e12fc1c915cd908d514e6aacca0d3a7ba`; boundary hardening `ae097194acb1977202ae5b8dfe6e82ea3e598c1f`. HTML/Qt fixtures; `python3 -m unittest conformance.suites.core.test_interface_translation -v` → 5 passed; independent Node fixture reader → 1 passed at base. Covers unchanged bytes, independent parse after edits, Qt opaque-extension retention, active signal refusal and malformed/multi-form/wrong-label/range-bound refusal. | One inert HTML numeric form and buddy-linked Qt QSpinBox subset; no general interchange, task binding or external framework qualification. T1 remains open. |

## Local SDK checkpoint — I0, I1 and T0

State remains `candidate` for local review only; these rows do not change the
original delivery-DAG node count or qualify any host/provider.

| Work | Revision and command | Result and limitation |
|---|---|---|
| I0 shared intent and trace | SDK commit `025969f299d83e4dd892fed785a282759ce569f6` on `review/contract-coherence`; fixture `conformance/golden/interface-intent-i0.json`, SHA-256 `f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9e48749fa3`; predicate vocabulary SHA-256 `6f2638483410e7d8f607eae7d85bb73ba061d8eabdf7cad1b845ae857f0638a8`. `python3 -m unittest conformance.suites.core.test_interface_intent_i0 -v`. | Draft companion, vocabulary, generation-bound host snapshot, resolution and directional translation-evidence schemas registered in `spec/registry.json`; fixture references application, identity, authoring, attention and existing source/report examples offline. Duplicate ID, dangling reference, stale generation, unknown predicate, revocation and exactly-one-effect/owner-reconciliation cases pass. Both directions are represented by the normalized trace; adapters are declared candidate inputs/losses, not independent translation runs. Result is schema/reference evidence only, not a renderer/provider qualification. |
| I1 reference semantics | `python3 -m unittest conformance.suites.core.test_interface_intent_i1 -v`. | Independent Python oracle exercises all/any precedence, unknown/unassessed witnesses, inactive vs unknown conditions, mandatory fail-closed, opaque field preservation, and refusal when downgrade removes a `must` guard. No production codec or cross-language reader yet. |
| T0 directional matrix | Included in I0 shared fixture, validated by `test_interface_intent_i0.py`. | Static HTML import/export, reactive DOM import/export, terminal import/export and visual snapshot import are recorded per mode and direction. Explicit losses separate `unsupported`, `unassessed` and `inapplicable`; none is marked admitted. This is a planning/evidence matrix, not source capture or adapter execution. |

Follow-up: one named consumer must add its independently captured source and
normalized expected/actual trace to the shared fixture before claiming parity.
Keep I3/I4/I5/T1–T4/IQ open until their named owner supplies required runtime or
consumer evidence. I2's Rust code is a candidate verifier, not a resolver,
production rule checker or consumer qualification. T1's bounded parser/editor
is candidate subset evidence, not general HTML/Qt interchange. Existing R1/R2,
G1/G2, Q1/Q2 and release approvals are unchanged.

## Execution and handoff

1. SDK starts I0 and the shared trace. Consumers can prepare captured fixtures
   and expected refusals in parallel. Keep framework dependencies optional and
   out of the portable core. Assign one owner per shared fixture.
2. After I0, run I1 and T0 in parallel. After I1, parallelize resolver, static
   import and live bridge work as their other prerequisites permit. Feed I3
   evidence into A3, T2 into A4 and browser-specific checks into A5. Existing
   A3/A4/A5 gates do not depend on IQ; avoid circular prerequisites.
3. Each lead records exact source and adapter revisions, command, environment,
   fixture digest, expected and actual traces, residuals and rollback path in
   its own ledger. Link evidence here before changing a node to candidate.
   Qualification needs independent review; human usability and accessibility
   trials remain distinct from machine trace checks.
4. Roll back by disabling the candidate adapter, retiring bindings and returning
   to the original authorized surface if still valid. Never replay actions or
   downgrade required semantics. Existing publication, main merge, tag and
   production pin approvals remain in force.
