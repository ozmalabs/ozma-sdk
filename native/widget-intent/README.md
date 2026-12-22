# Native GTK and Qt widget snapshots

Build on Linux with Cargo, GTK4 development headers, json-c, Qt5 Widgets,
pkg-config and a C/C++17 compiler. From the repository root:

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml -p ozma-widget-intent
make -C native/widget-intent all
make -C native/widget-intent check
```

The last command needs Xvfb, xauth and the Python SDK source for independent
verification. For a custom Cargo target directory pass `OUT=/absolute/path/release`
to make. Install `libozma_widget_intent.so` alongside `libozma_gtk.so` or
`libozma_qt.so` in a trusted library directory. Runtime capture requires no Python.

* GTK4: include `gtk_capture.h`, link `-lozma_gtk`, and call
  `char *json = ozma_gtk_intent(root, "editor", &error);`. On success release
  with `g_free(json)`. On failure handle the `GError`.
* Qt5 Widgets: include `qt_capture.h`, link `-lozma_qt`, and call
  `QByteArray json = ozmaQtIntent(root, "editor");`. Invalid inputs throw
  `std::invalid_argument`.

Use the GUI thread and stable unique names. The root counts toward the limit
of 256 nodes and 32 levels. Captions, names and placeholders are visible in the
output; review them before sharing. Editable values and handlers are excluded.
Native snapshots have an inspection task only. The SDK's [Python adapters](../../docs/interface-intent-plan.md)
provide optional local binding, rendering and observation. This is a semantic
subset; complex controls may have only a role or an unsupported diagnostic.

## Render a native snapshot

`ozma_gtk_render(records, dispatch, user_data, &error)` in `gtk_render.h`
returns an owned GTK4 root. Destroy top-level windows and release the returned
reference with `g_object_unref`. `ozmaQtRender(records, dispatch)` in
`qt_render.h` returns a caller-owned Qt5 root. Both take the complete JSON
record pair. Rust reconstructs the inspection records and supported task
bindings and checks every field. Authenticate the source independently.

A supplied callback receives the ID, event (`activate`, `toggle`, `submit`)
and a string (empty, `true` or `false`, or submitted entry text). GTK also
supplies `user_data`. Strings are borrowed during the call. Keep callback state
alive until widget disposal. Treat events as untrusted input. The host must
check revision, principal, permission and confirmation before effects. Do not
log submitted text. `make check` compares a Qt → GTK → Qt round trip and checks
exactly one button notification at each destination.

## In-place updates and dispatch

On the UI thread call `ozma_gtk_update(root, before, after, &error)` or
`ozmaQtUpdate(root, before, after)`. Both inputs are complete validated records
for the same application. The current widget inventory must match `before`.
Updates patch captions, placeholders, sensitivity and visibility in place.
Changed membership, order or widget types require a fresh render. Keep the
authorized binding set and current revision in the host; neither can be
recovered by scraping controls. Avoid reentrant widget changes during an update.

`ozma_gtk_watch(root, app_id, callback, data)` coalesces GTK notifications.
Call it with a null callback to detach. `ozmaQtWatch(root, appId, callback)`
returns a root-owned filter that can be deleted to detach. Watchers compare
inspection snapshots on the UI loop. Reattach after structural changes. They
do not log every transient event. Capture the initial snapshot separately.

The C ABI in `ozma_widget.h` supports these operations:

* `ozma_widget_bind(records, policy)` accepts a JSON map from widget ID to
  the same contract, revision, operation, permissions and confirmation fields
  as the Python compiler. Hidden or disabled controls receive no binding.
* `ozma_widget_difference(before, after)` and `ozma_widget_apply(before, frame)`
  exchange `org.ozma.widget-stream/1` with Python. Use the string `null` as
  the initial base. A null result indicates refusal; request a fresh snapshot.
* `ozma_widget_propose(records, event)` checks `{id, event, value, revision}`
  against the bound control. Supply the current record revision. Use empty text
  for activation, `true` or `false` strings for toggles, and text for submit.
  `ozma_widget_dispatch(records, event, owner, data)` delivers the validated
  proposal to a trusted owner and returns 1 only for explicit owner success.
  The owner must check grants, confirmation and current revision and provide
  idempotency. Treat proposals as sensitive. Do not throw across the C ABI.

Release returned C ABI strings with `ozma_widget_free`. The GTK convenience
capture functions return `g_free` strings instead. `make check` verifies native
updates, selection preservation, watcher delivery and Python/Rust delta exchange.

## Native structured editors

Use `ozma_gtk_edit(model, callback, data, &error)` from `gtk_edit.h` or
`ozmaQtEdit(model, callback)` from `qt_edit.h` on the UI thread. Pass an
explicit JSON table, tree or document from the SDK's `widget_models` profile.
`ozma_widget_model` validates the input (4 MiB maximum) and normalizes style
flags. Revisions must be integers in 0..2^53−1 for exact Qt5 JSON interchange.
The caller owns the resulting widget. Supply a null callback for read-only use.

Each field has an accessible name. Enter submits one JSON `cell`, `rename` or
`replace_run` proposal containing the prior value and revision. Style flags
survive replacement. Copy callback bytes before returning if needed later.
The trusted owner must validate and authorize proposals, then refresh the
editor with the new revision. Unsubmitted text still in the entry is local to the
widget until Enter. These controls edit single-line values; they do not import
arbitrary rich markup or extract private data from other applications.
