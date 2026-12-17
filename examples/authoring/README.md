# Widget and app authoring examples

- [`temperature-widgets.json`](temperature-widgets.json) defines a reusable widget set.
- [`hall-controls.json`](hall-controls.json) composes two logical app windows
  with a data subscription and an intent action, and shows an optional
  alternate representation. The manifest does not contain deployment
  endpoints, credentials, or grants. Both manifests are valid without a
  `representation` section; renderer defaults then apply.

For a clean local checkout, create an isolated environment and install the
SDK's test-only authoring dependencies before validating either package:

```sh
python3 -m venv /tmp/ozma-authoring-env
/tmp/ozma-authoring-env/bin/python -m pip install -r tools/authoring-requirements.txt
/tmp/ozma-authoring-env/bin/python tools/validate-authoring.py examples/authoring/*.json
```

The requirements file is for SDK validation, not an app runtime dependency.
Install the SDK Python package separately with `python -m pip install ./python`;
its packaged contract bindings have no runtime dependencies. `@ozma/sdk` is a
separate local TypeScript tarball, not published to npm; see the
[TypeScript install guide](../../typescript/README.md).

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

## Bind a task to a service operation

An application task names the exact contract ID, revision and operation. Keep
its permission and confirmation policy on the task; a widget hint is
presentation only. The executable [application interaction fixture](../../conformance/golden/application-interaction.json)
shows a read-only `nodes.inspect` task and a confirmed `focus.activate` write.
Run the task/contract and complete package/manifest join checks from the SDK
root:

```sh
python3 -m unittest conformance.suites.core.test_application_interaction \
  conformance.suites.core.test_application_composition_join -v
```

The complete-join vector is synthetic and proves record consistency only. It
does not grant access, install a package, or qualify a host renderer/provider.
For a same-origin HTTP JSON/SSE client, use the reviewed
[`webService` service binding](../../spec/prose/profiles/web-service.md) and
its pinned route map; do not infer endpoints from operation names. Focused
client checks are `cd typescript && npm test`.

## Describe a device or provider

Start from an existing [device-characterization example](../device-characterization/actuator.json)
and its evidence fields. Validate the shared examples and refusal vectors with
`python3 -m unittest conformance.suites.device.test_characterization -v`.
A characterization is an evidence-backed claim, not a device driver, grant,
commissioning result or provider qualification. Use the provider's separately
pinned operation declaration and record native/fault evidence per the
[qualification matrix](../../docs/contract-coherence.md#data-and-device-qualification);
never treat simulator fixtures or unavailable hardware as a pass.
