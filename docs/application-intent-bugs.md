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

## INTENT-002 — Save policy coverage and negotiation — open

Notes and Markdown now use `org.ozma.document-save/1` with the five Office
editors. `test_document_workspace.py` exercises custom timing and raw text.
**Remaining reproduction:** request a custom save policy on a Contacts or
Calendar record. Those surfaces still commit from explicit actions, and the
SDK lacks a general negotiated lifecycle profile. Close when a shared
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

## INTENT-004 — Reauthentication on offline-shell restart — fixed in Chromium

**Reproduction:** enable device storage, reload offline, close the persistent
Chromium profile and reopen `/login` with Playwright `http_credentials`. The
navigation previously returned 401 on restart. `sw.js` now hands the challenge
back to browser navigation once. `tools/check_office_recovery.py` verifies
that Bob sees an empty collection, Alice recovers her own draft, and an owner
conflict preserves both versions. No Authorization header is injected by the
test. The opted-in browser profile is still a shared offline trust boundary;
this check covers online application behavior, not local disk isolation.
