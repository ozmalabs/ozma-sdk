# Widget and app authoring examples

- [`temperature-widgets.json`](temperature-widgets.json) defines a reusable widget set.
- [`hall-controls.json`](hall-controls.json) composes two logical app windows
  with a data subscription and an intent action, and shows an optional
  alternate representation. The manifest does not contain deployment
  endpoints, credentials, or grants. Both manifests are valid without a
  `representation` section; renderer defaults then apply.

From the SDK root, install the validation dependencies in an isolated Python
environment with `python3 -m pip install -r tools/authoring-requirements.txt`,
then run `python3 tools/validate-authoring.py examples/authoring/*.json`.
Run the reference selection cases with
`python3 -m unittest discover -s conformance/suites/authoring -v`.
See the [authoring profile](../../spec/prose/profiles/app-authoring.md) for how
the host resolves bindings and selects a renderer. These are draft source
artifacts, not files accepted by the existing controller installer.

The separate [portable app runtime profile](../../spec/prose/profiles/portable-app-runtime.md)
defines the versioned SDK boundary for authenticated app context, capabilities,
private settings, bounded logs and typed results. See the
[`examples/runtime/` manifest](../runtime/dashboard-portable-app-v1.json). Its
envelope schema validator is `python3 tools/validate-portable-app.py`; this does
not qualify a host provider or turn an authoring package into an installed app.
