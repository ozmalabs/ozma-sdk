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
record pair. Rust reconstructs the inspection records and checks every field.
Additional Python task bindings are outside this native profile. Authenticate
the source independently.

A supplied callback receives the ID, event (`activate`, `toggle`, `submit`)
and a string (empty, `true` or `false`, or submitted entry text). GTK also
supplies `user_data`. Strings are borrowed during the call. Keep callback state
alive until widget disposal. Treat events as untrusted input. The host must
check revision, principal, permission and confirmation before effects. Do not
log submitted text. `make check` compares a Qt → GTK → Qt round trip and checks
exactly one button notification at each destination.
