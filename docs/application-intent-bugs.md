# Application intent SDK bugs

Use the [agent instructions and issue template](../AGENTS.md). These are local
SDK bug records. No external tracker ticket is implied.

## INTENT-001 — Application admission depends on editor kinds — open

**Reproduction:** declare a new delivery kind that uses the existing rich-text
role and state tasks. `delivery.validate`, `delivery_intent.ROLES` and the
`suite.js` adapter mapping still depend on recognized kinds. A new application
should resolve using its capabilities without edits to a host. Until supported,
reject unknown bindings. Close when two differently named applications with the
same supported roles pass admission and run through unchanged web and native
adapters, with no effects on selection.

## INTENT-002 — Save policy is limited to Office delivery — open

**Reproduction:** declare a different idle delay for Notes or Markdown. Their
`suite.js` editor still uses a local timer. The Office `org.ozma.document-save/1`
extension is a bounded migration; the SDK lacks a general negotiated lifecycle
profile. Do not claim custom save behavior on those editors. Close when a shared
schema and resolver cover all editable surfaces, unsupported requirements are
refused, and changing just the intent changes the write trace on both hosts.
One settled edit should produce one acknowledged write, with zero overwrites
after a conflict.

## INTENT-003 — Native surface support is incomplete — open

**Reproduction:** mount Writer using `document_controls` without WebKit. The
collection controls work, but the native adapter cannot resolve rich-text editing
and formatting from intent alone. The desktop shell currently uses WebKit.
Report that limitation and withhold unsupported native actions. Close with
equivalent selection, formatting, undo and save traces on independent renderers,
including one owner write for a committed edit and none for selection.

## INTENT-004 — Reauthentication on offline-shell restart — open

**Reproduction:** enable device storage, reload offline, close the persistent
Chromium profile and reopen `/login` with Playwright `http_credentials`. The
navigation returned 401 on restart. Supplying a fresh Authorization header in
the disposable test restores the draft. Keep authentication required. Do not
cache credentials or substitute cached private data for an online denial.
Close after interactive reauthentication works on restart without injected
headers and a different principal cannot read or publish the draft online.
