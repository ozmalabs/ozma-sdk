# Delivery UI design review

## One application UI across hosts

Define an interaction once. A host may supply reusable controls, input, window
management and platform integration. Keep application names, task wiring, menus,
validation and layout out of host adapters. A new host should need no changes
when a new application uses supported capabilities. Review both surfaces with
the same package and fixtures before declaring a feature portable.

`delivery.bundle` now includes Application IR and InterfaceIntent companions for
the ten roles in `delivery_intent.py`. The application revision identifies the
base manifest, while the package pin and manifest revision cover the complete
records. Admission checks the exact supported profile. The shared renderer maps
semantic content roles to editors and checks the service read/save bindings.
The service controls authorization. Administration declares overview only.
The other nine declare state read and save. Older packages remain supported.

### Document commands

Edit `python/ozma_sdk/contracts/document-commands.json` to change command labels,
ordering and grouping for the five document surfaces. `delivery_intent.py`
includes the resolved controls in the revision and emits Application tasks,
InterfaceIntent controls and affinity groups. Labels live in the
`org.ozma.command-bar/1` extension. Save references the existing service task;
the other commands resolve to fixed local handlers. Package data cannot supply
code. Delete requires consent. Rebuild packages after changing the profile;
admission accepts only the exact current profile and the original read/save
profile. For old packages the host supplies the same catalogue separately.

`delivery_assets/command_bar.js` and `command_bar.py` implement web and GTK
controls. The paired check compares button identities, labels and ordering in
Chromium, WebKit and GTK and exercises GTK callbacks with a recording handler.
The GTK control is tested independently; the desktop editor still uses WebKit.

This is partial intent coverage. Formatting execution, geometry, formulas, application
commands, offline sync, live projections and administrative mutations still
use the shared JS implementation. The GTK shell embeds WebKit and deliberately
has no app code. This verifies reuse across engines, not independent native
Widget IR rendering or full I3 qualification. Extend the shared intent and
widget contracts before implementing another renderer. Never fork the editors.

On Linux with PyGObject, GTK 4 and WebKitGTK 6.0:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery_desktop https://ozma-test.hrdwrbob.net/login
```

For paired screenshots use an isolated Xvfb display, Playwright Chromium,
Pillow with XCB, jsonschema, and a release build of ozma-delivery. Use `CHROMIUM`
to override the Playwright executable. The test creates a disposable database,
checks both schemas, compares web responses with owner data and checks a
Chromium → desktop → Chromium Notes round trip with exactly two writes.

```sh
PYTHONPATH=python OZMA_NATIVE_DELIVERY="$PWD/rust/target/release/ozma-delivery" \
  xvfb-run -a dbus-run-session -- python3 tools/check_delivery_intent.py /tmp/ozma-pairs
```

## Findings and direction

The [Nextcloud navigation guide](https://docs.nextcloud.com/server/latest/user_manual/en/webinterface.html#navigating-the-interface) separates persistent app shortcuts and identity from app-specific actions. The [ownCloud web interface](https://doc.owncloud.com/webui/next/classic_ui/webinterface.html) also uses a shared app switcher. Adopt that separation. Take the document title and page canvas from Google Docs and the compact command grouping of the Microsoft 365 simplified ribbon. Keep Ozma's admitted plan as the sole source of destinations. A shortcut must never imply access to search, sharing, or sync services the host doesn't provide.

At fd4c7f2, `suite.js` rebuilds navigation per plan; the permanent 220px column, repeated kind/title and revision consume substantial editor space. `office.js` puts an OS picker, document selector, destructive commands, exports and formatting together. All five editors already share one versioned `{files: [{name, data}]}` value. Switching documents preserves edits in memory; Save commits the collection. Preserve those semantics, including explicit save and conflict feedback. Leave the separate admitted Files and Gallery resource views available.

## Design and SDK gaps

- Put identity, app title and navigation in compact shared chrome. Keep app names visible and the active app programmatically identifiable. Let long navigation scroll independently on phones.
- Enter directly into work. Use the document name as a switcher, keep creation, save state, Save and editing tools close at hand. Move imports, downloads and destructive actions into a keyboard-accessible disclosure. Give Writer a readable paper width and leave room for wide grids and drawing surfaces.
- The delivery SDK has DOM helpers local to each script and inconsistent button, focus, spacing and status styles. Share CSS tokens and small native controls across editors. A new framework or public widget ABI would add packaging and offline-cache work without improving the current five mount functions. Future SDK work: consolidate lifecycle cleanup, dirty state and selection history behind a common editor contract before exposing third-party widgets.
- Qualify with Chromium: switch apps and documents, save/reload, export, keyboard dismissal, narrow viewport and load/conflict handling. Preserve generation checks, the existing payload and the host's asset allowlist.
