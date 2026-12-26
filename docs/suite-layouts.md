# Productivity suite: measured workflows

The browser and the GTK/WebKit shell use the same layout selector. Ozma native
means the original Ozma command bar in that shell. Independent GTK controls
have a separate presenter. Layout changes do not alter document permissions,
the admitted command bindings, the selected document or the save driver.

## Contract boundary

New packages include `org.ozma.document-operations/1`. The compiler binds
command families, subjects and operations into the application revision. For
example `sum` targets `surface.sum`, whose operation is
`sum-contiguous-above-or-left` on an `empty-cell`. `append-row` is distinct
from insertion at a selection. Editing operations produce local previews;
the existing save task still owns durable content updates. Layout names, tab
positions and colors are host preferences and grant no permissions.

Python admission reconstructs both records. Rust independently reconstructs
the vocabulary for composed document surfaces. A changed subject, family,
target or operation invalidates the pair. An older pinned package can retain
its original command bar; republish it to expose the new surface operations
in menus and ribbons. No DOM lookup by caption or button position is required.

Run `PYTHONPATH=python OZMA_CHROMIUM=/path/to/chrome python3 tools/check_office_browser.py`
from the SDK checkout. The script builds a disposable package, opens it in
Chromium, drives visible controls and checks the resulting document state.
Each row is one outcome per layout. A missing button, timeout or wrong result
fails the run. The denominator is this published set of tasks, not every feature
in Microsoft 365 or Google Workspace.

| Expected outcome | Office ribbon | Google Docs-style | Ozma native |
|---|---|---|---|
| Selected text becomes bold | Home → Font → Bold | Format → Bold | Bold |
| Bold is removed | Home → Undo | Edit → Undo | Undo |
| Bold is restored | Home → Redo | Edit → Redo | Redo |
| Download contains the edited text | File → Export JSON | File → Export JSON | More → Export JSON |
| Sum of 42 and 8 displays 50 | Home → Editing → AutoSum | Insert → AutoSum | AutoSum |
| Replacing 8 with 9 updates 50 to 51 | Edit A2 | Edit A2 | Edit A2 |
| Grid gains one row at the end | Insert → + Row | Insert → + Row | + Row |
| A new slide becomes editable | Home → Slides → Add slide | Insert → Add slide | Add slide |
| Presentation displays the new title | Slide Show → Present | Slide Show → Present | Present |
| Canvas gains one rectangle | Insert → Rectangle | Insert → Rectangle | Rectangle |

### Edition 2 measurements

The same browser test now checks these additional results in every layout.
Count one outcome per numbered item. The ten baseline outcomes plus these
twenty give 30 per layout, 90 across all three. These are functional checks
against a selected vocabulary. They do not measure market-wide feature parity.

| Editor | Additional outcomes | Entry points |
|---|---|---|
| Writer | 1 underline selection, 2 strike selection, 3 clear formatting, 4 numbered list | Home / Format / editing tools |
| Writer review | 5 comment on selected text, 6 resolve it, 7 reopen comments after reload, 8 save a named version, 9 restore its content after an intervening edit and reload | Review and History / editing tools |
| Sheets | 10 average = 25.5, 11 minimum = 9, 12 maximum = 42, 13 numeric count = 2 for 42 and 9 | Home / Insert / spreadsheet tools |
| Slides | 14 duplicate with independent title, 15 move earlier, 16 move later, 17 decline deletion without losing the duplicate, 18 confirm deletion while preserving the original | Slide / slide tools |
| Canvas | 19 duplicate a selected shape, 20 move the selected copy to the back and back to the front | Arrange / shape tools |

Edition 2 extends the original `org.ozma.document-operations/1` profile.
`resolve-comment` and `restore-version` take an integer object ID. Opening a
panel and acting on a specific entry are separate operations. Restore and
slide deletion require confirmation. Local review changes use the same save,
undo and recovery path as document edits. Reverting content keeps review
metadata. The original and edition 1 packages retain their admitted vocabulary.

Comments retain a literal quote, not a live range after subsequent edits.
Review data travels with the document, including JSON exports. Anyone with
document read access can see it. There is no separate reviewer identity or
live shared thread. Limits are 256 comments, ten named run snapshots and
256 KiB of UTF-8 review JSON. Snapshots are user-created, not an audit log.
The aggregate buttons use a contiguous range above or to the left of an empty
cell. Arbitrary multi-range selection and full spreadsheet compatibility
remain open. The independent GTK presenter does not implement this full set.

Run `node tools/check_review.cjs` for the headless review reducer and
`PYTHONPATH=python python3 -m pytest -q conformance/suites/python/test_document_operations.py`
for revision, operation, confirmation and downgrade rejection tests.

The test also checks switching without remounting Writer, retention of text,
preference after reload, narrow-screen overflow, Ctrl+F1 ribbon collapse and
expand, and Alt+/ command search followed by an actual download. The native
baseline also covers offline recovery, version conflicts, cycles and SVG export.

### Edition 3: selected ranges, formatting and review

New packages add fourteen semantic operations. The Chromium test runs these
fourteen additional outcomes in each layout (44 per layout including the
earlier baseline, 132 total). The independent GTK and Qt checks cover a
smaller subset. A user preference cannot supply missing package operations.

| Outcomes | Office ribbon | Docs-style | Ozma native | Observable result |
|---|---|---|---|---|
| 1–2 | Home | Format | Editing tools | Georgia and 24 px are retained on the selected text after save and reload. |
| 3–7 | Home | Format | Editing tools | Center, right and left alignment, indent and outdent update the active paragraph. |
| 8–9 | Review / History | Review / History | Editing tools | A reply with the current principal label survives reload; Compare shows changed text against a named version. |
| 10–14 | Grid | Grid | Sheet tools | Sum A1:A2 into A3, insert a row and column, delete the inserted column and row. The result moves with its references and stays 51. |

Enter an inclusive range such as `A1:B3` in **Cell range**, or focus a cell
for a single-cell selection. Insertion adds one row above or column to the
left. Deletion covers the selected rows or columns and requires confirmation.
Removing a referenced cell produces `#REF!`; removing part of a range shrinks
its endpoints. Sum requires an empty destination below the range. The shared
`grid_ops.js` reducer takes zero-based, ordered `row`, `column`, `endRow` and
`endColumn` coordinates. It supports the suite's bounded A1 formula grammar,
not absolute references, named ranges or references across worksheets.

`document_operations.GridOperations` runs that same reducer in JavaScriptCore
without a browser. Use `wire_grid_buttons` to connect GTK4 or PyQt5 controls.
Supply an authorization callback `(event, application_revision)`, a separate
confirmation callback for deletion and an owner callback accepting the new
grid. Only an explicit `True` from the owner advances local state. The owner
must check the current stored document version and permissions at commit.

Writer formatting supports individual text selections and single blocks.
The allowed font families are Arial, Georgia and monospace; sizes are 12,
16, 24 and 32 px. A reply's author is a display label in editable data, not
an authenticated signature. Compare trims the common Unicode prefix and suffix
and displays the changed interval. It does not compare style or track edits.

### SDK-only interchange and merge

`widget_odf.export_odf(model, 'odt'|'ods', authorized=True)` returns bytes.
`import_odf(data, authorized=True)` accepts the SDK's restricted ODF 1.2 ZIP
profile and resets the model revision to zero. Use a separate authorization
decision for each direction. ODT supports literal runs with bold and italic;
ODS uses a header row and literal strings, including strings starting with `=`.
The importer requires the emitted manifest, stored entries and known styles.
General LibreOffice files, spreadsheet formulas, review metadata and Office XML
formats require separate adapters. No browser file menu is implied by this API.

`widget_merge.preview` compares two scoped `DocumentStore` peers with an
explicit common snapshot and exact version maps. Both branches must directly
follow that snapshot. Independent cell or run edits can merge. Structural
changes and competing edits to a slot remain conflicts. `apply` recomputes the
preview, checks authorization against the proposed model, then transactionally
writes only the left store. The other store remains a separate branch. Exchange
and retention remain operator-managed. See `test_widget_merge.py` for examples.

### Writer edition 4: shared formatting and suggested edits

Writer now declares text ranges as `start` and `end` in UTF-16 code units
over concatenated text leaves, excluding block separators. End is exclusive.
Font family, font size and suggested replacement also require `value`.
The renderer maps the DOM selection to these arguments. The shared reducer
returns detached runs, and the host restores the selection after painting.
Canvas also uses edition 4; Sheets and Slides retain edition 3. Older Writer packages retain their own
task sets. Rebuild an old package to expose suggestion decisions.

In **Review** (or the native editing tools), select text and choose **Suggest
replacement**. Review the quote and proposed text in **Suggestions**. Acceptance
and rejection require separate confirmation against the selected suggestion.
Pending proposals are stored with the document. A single edit before the range
shifts the offsets; overlap invalidates the anchor. This uses a common prefix
and suffix, so multiple edits may conservatively invalidate a larger interval.
Reviewers should inspect ambiguous repeated text. A displayed author in the
document remains editable. Use the separate `review_owner.ReviewOwner` API for
host-authenticated comments, replies and resolution. Its session resolver and
policy callback are trusted host dependencies; it does not authenticate labels
inside imported documents or replicate receipts through document export.

The browser test adds four outcomes per layout: an inert proposed replacement,
pending state recovered after reload, rejection retaining the original, and
acceptance replacing the selection. It also dismisses each confirmation before
approving and checks that the suggestion remained pending. The seven formatting
outcomes from edition 3 now exercise the shared reducer. They count only once.
Two additional outcomes cover centering two paragraphs across a reload and
aligning two shapes while leaving other shapes unchanged. This brings the
benchmark to 50 outcomes per layout. In Canvas, check the layers to include
and choose **Align left edges** under Arrange or in the native toolbar. Only
visible layers participate. This selection is local to the mounted Canvas.

### Connected private stores

`widget_replication.ReplicaPair` takes two distinct trusted stores in the same
principal and application scope, a list of up to 128 document IDs, a private
conflict directory and `authorize(principal, app_id, action, side, key)`.
Only `True` permits the action. Call `tick(connected=...)` from the host event
loop. Each eligible tick checks one document in round-robin order, transfers a
pinned OzmaPack when one side is absent or one version behind, and stops on
divergence or missing history. Pending drafts never leave the device. The host
can call `heartbeat(side,key)` and `present(side,key)` for opt-in presence;
observations expire after three intervals and permissions are checked again on
read. This API takes already connected store handles. It does not start a public
listener, authenticate a remote peer or automatically merge conflicts.

### Retained revisions

For a new document, use `widget_history.History(store).commit` from version
zero for every save. `revision(id, version)` reconstructs earlier models from
digest-checked reversible deltas. `merge(id, peer, base_version, expected_version,
authorize)` compares two branches with a matching retained base and commits
disjoint cell or run changes to the local branch. The caller needs trusted read
access to both stores. Writes require explicit policy approval. Conflicts leave
both stores intact. History stops at 50 entries or the byte budget; there is no
automatic compaction. Snapshot replication returns `history-required` for
divergent history-managed documents so it cannot silently break their chains.

### Native Writer controls

`writer_operations.WriterOperations(app, data, owner, authorize=policy)` uses
the same seven formatting operations in JavaScriptCore. Call `dispatch` with
the operation, start, end and optional font value. `wire_writer_buttons` takes
a mapping of operations to GTK4 or PyQt5 buttons, the adapter and a selection
callback. The owner must verify the stored version and accept the result with
`True`. Suggestion decisions and Canvas alignment still require the browser
presenter or the GTK/WebKit shell.

### Office XML interchange

`widget_ooxml.export_ooxml(model, 'docx'|'xlsx', authorized=True)` exports
document paragraphs with bold and italic runs or a table of literal strings.
`import_ooxml(raw, authorized=True)` reads the canonical SDK profile only.
Both directions require explicit authorization. The importer rejects compressed
parts, unknown relationships, active content and general third-party files.
Use a separate application policy before passing `authorized=True`. These
APIs operate on widget models and are separate from the browser file menus.

### Slide interchange

`slide_interchange.export_odp(slides, authorized=True)` accepts one to 100
explicit `{title, body}` pairs. The corresponding importer accepts only the
canonical literal profile. `export_pptx` additionally requires `converter` to
be the absolute path of a trusted LibreOffice executable. It converts only
the internally generated ODP in a temporary profile. No uploaded presentation
is passed to the converter. Both exports omit themes and speaker notes by
requiring an explicit literal projection. PPTX import is outside this profile.

### Edition 5: exchanging documents and arranging shapes

Writer, Sheets and Canvas advance to edition 5. Slides retains edition 3.
The three layouts expose **File → Export literal DOCX** in Writer and
**File → Export literal XLSX** in Sheets. Export runs locally. DOCX contains
paragraph text without styles, annotations or review metadata. XLSX adds
lettered column headers and writes formula source as literal text. The
browser uses the SDK's generated package parts. Run `python tools/build_office_parts.py
--check` to check them. Browser import remains JSON or plain text.

Canvas supports left, right, top and bottom edge alignment plus horizontal
distribution of three or more left edges. Check the visible layers in the
inspector before invoking Arrange. `writer_operations.ShapeOperations` runs
the same reducer through JavaScriptCore with an authorized owner. Layer
selections remain local. `SuggestionOperations` also exposes the proposal
and confirmation workflow to native callers with a trusted session resolver.

The browser benchmark adds three end results per layout: open the downloaded
DOCX with the SDK and read the two paragraphs, reopen the XLSX and verify
literal formula source and cell values, and verify the selected layers share
a top edge. This gives 53 outcomes per layout, 159 across the three layouts.
The other new alignment operations have separate reducer coverage.

### Owner receipts, autosave and transport

Python and Rust delivery owners record `reviewSubmitter` in the digest-bound
state ledger for saved snapshots containing suggestions. It identifies the
authenticated uploader only. Imported author names and decision states remain
editable. For individual authenticated decisions, `ReviewOwner.submit` accepts
`suggest` with a JSON `replace_run` proposal, followed by `accept` or `reject`
using the proposal sequence as subject. Acceptance requires additional `write`
authority and commits the changed model and receipt in one transaction. The
browser does not automatically submit to this separate widget store.

Pass `History(store, rolling=True)` as `history=` to `WidgetAutosave` and
`ReviewOwner` to retain their authorized writes. At capacity, rolling history
replaces older entries with a verified checkpoint and keeps a recent suffix.
Earlier revisions can become unavailable; default history still stops at its
budget. Supply `histories=(left_history,right_history)` to `ReplicaPair` for
one verified successor per tick. Missing ancestry stops catch-up.

`widget_transport.pull` accepts a trusted HTTPS URL, bearer token, independently
supplied OzmaPack pin, exact expected bases, private conflict directory and
authorization callback. Call it from a worker with its own store connection.
Connection and import require separate policy approval. The peer must serve
a fixed-length OzmaPack response without redirects. Optional `history=` admits
only contiguous revisions. The loopback TLS test exercises denial, revocation
and successful import. Network discovery, remote presence and simultaneous
editing are outside this pull API.

## New programs outside the document suite

Use `ozma_sdk.program_layout.presentation(records)` with the output of
`widget_intent.compile_tree`. Serve the returned `script` and `style` as
trusted static assets and deliver `records` separately as JSON. The host
must authenticate the principal, admit the program and enforce permissions
and revision checks again at the owner. The layout selector shares the suite's
per-principal preference. No editor kind or program-specific stylesheet is
required.

```js
const view = ozmaCommandBar.present(host, records, {
  principal: session.principal,
  authorize: request => policy.allows(request),
  confirm: request => window.confirm(`Run ${request.task.operation}?`),
  dispatch: request => owner.invoke(request),
});
```

Callbacks can return promises and must return `true` for success. Without
dispatch and authorization the controls are disabled. A new record revision
requires remounting. `view.destroy()` detaches the presenter.

Window and group labels supply command group names. Buttons become ribbon
commands, disclosure menu items or native grouped actions. Text fields and
toggles keep their values when the layout changes. Unsupported display roles
are labels only. Hosts with their own admitted InterfaceIntent can provide
affinity groups, `org.ozma.command-bar/1` labels and an optional `content` DOM
node for the working area. This presenter supports one-shot buttons, boolean
toggles and string inputs; arbitrary rule vocabularies need separate support.

See `tools/check_program_layout.py` for a dispatch desk with Jobs and Fleet
commands, independent of the document workflow benchmark.

### Context, command search and structured data

Use `presentation(records, rules=rules, models=models)` to validate the
program before passing `records`, `rules` and `models` to the browser.
Command rules use control IDs. They describe conditions on host-supplied
facts, independent of the layout:

```python
rules = {
    'publish': {'primary': True, 'shortcut': 'p', 'when': {'ready': True}},
    'inspect': {'visible_when': {'selected': True}},
}
```

```js
const ui = ozmaCommandBar.present(host, assets.records, {
  rules: assets.rules, models: assets.models, principal,
  state: {ready: false, selected: false},
  authorize, confirm, dispatch, commitModel,
});
ui.setState({ready: true, selected: true});
```

Each state update replaces the prior facts. Missing facts fail closed, including
conditions expecting `false`. Empty command groups disappear. The first visible
command defaults to primary unless overridden. `Alt+/` focuses **Find command**
inside the program. Enter invokes a unique enabled match. `Alt+Shift+P` invokes
the example publish command. Search, shortcuts and direct clicks share policy
and confirmation checks. The host must enforce current authority at commit.

For structured content, key `models` by visible table, tree or text-area node
ID, using the matching table, tree or document model. Without `commitModel`,
models are read-only. With a handler, `authorize` must also recognize requests
containing `appId`, `revision`, `model` (node ID) and `proposal`. Have the
owner validate the proposal through `widget_edit.propose_edit` and return the
accepted next model or `false`. The browser supports cell changes, tree renames
and text-run replacements. An explicit model binding is separate from the
authority to invoke commands.

### Independent native command bars

`program_native.ProgramBar('gtk4'|'qt5', records, rules=rules, state=facts,
authorize=policy, confirm=confirm, dispatch=owner)` exposes a stable `.root`.
Use `.set_layout('office'|'docs'|'native')` for tabs, menus or grouped controls
and `.set_state(facts)` for context changes. Each rebuild retires the previous
callbacks. Pass an existing toolkit widget as `working_area` to retain it
across changes, including pending input in `widget_edit.editable_table`.
Enter in native search activates a unique matching command. Accelerators use
Alt+Shift plus the declared letter. Both paths use the normal activation checks.

Browser programs and the document suite read the same per-principal layout
on mount within one browser profile and origin. Mounted views do not update
live. If browser storage rejects a change, a warning appears and the current
page remembers the choice across program switches. Reloading can lose it.
A successful selection clears that fallback. The GTK/WebKit delivery shell
uses an ephemeral session; do not rely on persistence across restarts.

An explicit host `preference` takes precedence on mount. For a host-managed
preference, pass `preference` and `onLayout` (Python: `on_layout`) to bridge
the choice to a trusted settings store. No preference grants task authority.
Cross-device synchronization is the responsibility of that store.

Run `tools/check_program_journeys.py` for two program trees, gated actions,
shortcut and search dispatch, the 360-pixel viewport and preference reuse.
`tools/check_program_models.py` sends edits from each browser presentation
to the Python proposal validator. `test_program_native.py` exercises real
GTK4 and Qt5 controls, confirmation, stale controls and revocation under Xvfb.

### Portable program command profile

For a new program, compile the rules into the admitted revision:

```python
records = compile_tree('inventory', nodes, tasks, command_rules={
    'verify': {'domain': 'Inventory', 'shortcut': 'v'},
    'archive': {'requires': ['verify'], 'shortcut': 'a'},
})
assets = presentation(records)
```

`org.ozma.program-commands/1` stores the source rules, ordered groups and
normalized conditions. Changing any of them changes the expected revision.
Admission reconstructs the profile and rejects cycles and unknown prerequisites.
Commands inherit a shared domain from their prerequisites when unambiguous;
otherwise the widget hierarchy supplies the default grouping. Hosts supply
`completed.verify` only after successful verification. Use the `facts=` callback
on `widget_stream.authorized_dispatch` to check fresh state at the owner.
Never treat a client fact as authority. Legacy records keep their original
revision and may still use host-supplied presentation rules.

The Python planner and browser consume the same compiled groups and conditions.
Each host evaluates changing facts locally. Browser tables support filtering
and sortable column headings. Editing a sorted result targets its original
model row. Filters and sort direction survive accepted replacements. Compact
containers and coarse pointers receive larger touch targets; forced colors
use an outline for the primary command and active tab.

`program_settings.LayoutSettings(db, resolve_session, authorize)` stores one
choice per principal across applications. Read with `read(session)` and write
with `write(session, layout, expected_version)` using the version from the last
read. A stale writer must refresh. Keep the SQLite connection and session
resolution in a trusted host. A shared service can supply the same settings to
different devices; this SDK does not start a remote settings service.

`program_terminal.TerminalProgram` uses the same planned groups. Call
`render(width, height, page)` before `invoke(control_id)`. It exposes only
commands on that page and requires explicit owner authorization. Its text
budget counts Unicode characters, not terminal display columns.

### Arbitrary-program benchmark

Run `PYTHONPATH=python xvfb-run -a python3 tools/check_program_parity.py` with
Playwright Chromium, GTK4 and PyQt5. The fixture packages a new inventory
program in a pinned OzmaPack, reopens it, and checks the following journey:

| Host | Presentations | Expected task log per presentation |
|---|---|---|
| Chromium | Native, ribbon, menus | Archive blocked; Verify followed by Archive |
| GTK4 | Native, tabs, menus | Same sequence via command search |
| Qt5 | Native, tabs, menus | Same sequence via command search |
| Plain text | 24 × 4 initial view | Same sequence by control ID |

This measures ten executions of one workflow. `program_transition.TransitionOwner`
commits both transitions and their receipts to SQLite. The benchmark closes
and reopens the connection after each transition and checks the new status
and receipt count. Each presentation uses an isolated fixture principal. The
script prints the largest observed transition plus reopen time and final file
size. These are local observations, not hardware performance guarantees.
The native hosts also read a browser-selected layout through a trusted callback.

### Resource and model contracts

Declare producer and consumer relationships once on the application:

```python
records = compile_tree('inventory', nodes, tasks,
    resources={'verification': dict(domain='Inventory', producer='verify',
                                    consumers=['archive'])},
    model_contracts={'stock': dict(permission='stock.write', columns=[1],
                                  required=True, maxLength=80)})
```

Here `stock` is an active table and each command is a bound button. The
compiler derives Archive's prerequisite from `verification`. The resource
declaration describes a dependency, never a permission grant. The owner
checks actual inventory status, application identity and expected version.
For browser evaluation through the shared Python planner, pass the result of
`program_layout.projection(records, facts)` as `projection` and update through
`ui.setProjection(next)`. The browser rejects a different revision. Local
`setState` remains available for offline programs without a supplied projection.

In `org.ozma.program-models/1`, columns are zero-based writable indices; use
an empty list for tree and text-area contracts. Owners call
`program_contract.edit(records, key, model, proposal, revision=revision,
authorize=policy)` to validate the proposed cell, label or run replacement.
Store the returned model only after verifying its predecessor at commit.
Unlisted models in this profile are read-only. Legacy programs retain the
earlier explicit host binding API.

`program_table.NativeTable` filters and sorts GTK4 or Qt5 tables and commits
single-line edits on Enter. The callback receives original row coordinates.
`program_terminal.TerminalEditor` exposes numbered table, tree and document
entries on the rendered page. Both callbacks must return the accepted next
model; returning `False` rejects the edit. The terminal counts characters,
not rendered glyph widths. Browser hosts can request `mobile`, `accessible`
or `compact` using `profile`; these are CSS adaptations, not dedicated device
ports or certification with a screen reader.

### Shared settings service

Use `program_sync.LayoutSettingsService(settings).handle(session, request)`
behind an authenticated service. Each `LayoutClient(exchange)` calls `refresh()`
and `choose(layout)`. A version conflict preserves the pending choice. Use
`resolve(keep_local=True)` to retry or `resolve(keep_local=False)` to adopt
the server value. The host owns transport, session verification and storage;
clients cannot supply a principal in the request body.

### Declarative transitions

`compile_tree(..., transitions=spec)` binds a finite-state program to the
application revision. `tools/check_program_parity.py` provides a complete
example. A minimal specification for two bound buttons is:

```python
spec = {
    'schema': 'org.ozma.program-transitions/1',
    'domains': {'status': ['new', 'verified', 'archived']},
    'initial': {'status': 'new'},
    'forbidden': [],
    'transitions': {
        'verify': {'when': {'status': 'new'}, 'set': {'status': 'verified'}, 'invalidate': []},
        'archive': {'when': {'status': 'verified'}, 'set': {'status': 'archived'}, 'invalidate': []},
    },
}
```

Use `TransitionOwner(db, records, resolve_session, authorize, item='default')`
with a trusted resolver and a policy checking `(actor, operation)` including
`read`. A trusted host checks confirmation before calling `execute(session,
request, expected_version=version)`. Use `read(session)['facts']` for the
planner. The owner independently evaluates the current state and prerequisites
inside the write transaction. A stale version or ineligible command returns
`False`. `set` can change several fields together; any matching `forbidden`
pattern blocks the result. `invalidate` clears completion facts transitively
through dependencies. Receipts and state commit together. The transaction
boundary is one SQLite aggregate scoped by principal, app, revision and item.
Separate revisions require an explicit migration strategy. The original
inventory fixture remains available for compatibility.

### Generated program qualification

With Ozagia and the SDK installed, run `python tools/qualify_program.py
fixture.json new-journal-directory`. The input has `records` and `cases`.
Each case is an ordered list of `{control, accepted, state}` objects with the
complete expected state after each step. The runner uses isolated fixture
items, a synthetic principal and an allow-all fixture policy. It reopens the
database to verify results and receipts, records evidence for each scenario
and accepts the outcome only after all cases pass. This checks state semantics;
hosts need separate authorization and presentation checks. The parity script
reports driver process CPU and peak resident memory, excluding browser child
processes, plus database size and maximum observed commit/reopen latency.

### Typed fields, navigation and native editing

Optional `fields` in a table model contract maps string column indices to
`{'type':'decimal','min':'0','max':'100'}`, `{'type':'date'}` (ISO calendar
date), `{'type':'enum','values':['open','closed']}` or `{'type':'reference',
'column':0}` (same-row string equality). The owner validates the proposed
row before authorization. `program_editor.NativeEditor` provides single-line
GTK4 and Qt5 fields for tree labels and individual styled document runs.
Enter emits a proposal. The owner returns the exact accepted next model or
`False`. Existing multiline document runs use Ctrl+Enter.

`program_selection.SelectionStore` persists table coordinates, tree IDs or
document run coordinates alongside a model digest. A changed model, principal
or application revision cannot restore the previous selection. Browser hosts
can supply `selections` keyed by node ID and handle `onSelection` notifications.
Check the supplied model revision against the current owner before saving.

### Settings over HTTPS

`program_https.https_exchange(url, token, cafile=...)` plugs into `LayoutClient`.
`make_post_handler(service, resolve_session)` handles `/settings` behind a
TLS listener. The host must verify the bearer credential, supply a thread-safe
service connection and enforce request limits. The test uses a loopback TLS
listener with two clients and revoked access. No remote listener is installed.

### Atomic item batches, transfers and migration

Use `TransitionOwner.execute_many(session, steps, request_id=...)` with 1–32
distinct `(item, admitted_request, expected_version)` tuples in one SQLite
database, principal, application and revision. Set `authorize_item(actor,
item, operation)` when the principal has different access to different items.
Each item has independent state, completion facts and a version. A stale or
ineligible step rolls back the whole batch. The trusted host must confirm all
operations that require confirmation before submission.

`balances={'units': {'initial': 5, 'min': 0, 'max': 10}}` in the transition
profile adds bounded integer balances. An action can include `adjust={'units':
-3}` paired with another item's `adjust={'units': 3}`. Every balance must net
to zero across the batch. Use integer minor units. Initial values apply to
each new item; restrict creation through item authorization. These guarantees
cover a local batch, not a transaction between independent database owners.

`history(session, after=version)` returns at most 64 retained state snapshots.
`destination.migrate(session, source, expected_version=v, map_state=mapper)`
requires two owners sharing a connection, application ID, item and principal,
with distinct revisions and identical balance contracts. The trusted mapper
must produce valid destination state. Migration preserves the source history,
retires its writes, copies balances and clears prior completion facts. History
is retained by default. To bind migration to the destination revision, add
`migrations={source_revision: {'status': {'from':'phase', 'values':
{'pending':'open','closed':'done'}}, 'region': {'constant':'local'}}}` to its
transition profile and omit `map_state`. Every destination field needs a rule,
and a mapped field must cover its entire source domain. The owner rejects a
callback override whenever the profile declares migrations.

Set `history_limit` to 1–4096 in the profile for a rolling per-item window.
`checkpoint(session)` returns the latest evicted state and balances, or None.
`receipt_count` counts retained rows. The current version remains monotonic.
Compaction shares the write transaction with the batch. Idempotency keys remain
durable and require separate capacity planning. New databases use compact
primary-key tables; existing databases keep their original table layouts.

### Disconnected requests and generated cases

`program_queue.PendingQueue` persists admitted single-item commands privately
per principal. Use a separate queue connection. The host supplies a delivery
callback to `replay_one` that checks the current admitted revision and session,
then calls `execute` with the original expected version and request ID. A lost
reply can be retried with the same ID. An explicit `False` retains a conflict
for `conflicts(session)` and `acknowledge(session, request_id)`. Transport
exceptions retain pending work. Queue delivery is host-scheduled. For atomic
batches use `enqueue_many(session, records, steps, request_id=...)`; replay
calls `deliver(records, steps, request_id)` once per attempt. Dispatch to
`execute_many` after rechecking admission, authorization and confirmation.
`replace_conflict(session, old_id, records, steps, request_id=new_id)` replaces
a retained batch atomically after explicit review. Keep commands, items and
order unchanged and refresh expected versions from the current owner.

Omit `cases` from `tools/qualify_program.py` input to generate finite-state
cases. Breadth-first traversal covers each reachable state and completion set,
including rejected actions. It fails explicitly beyond 64 cases or 128 steps
per case. For balances the runner pairs opposite adjustments on two items,
checks conservation rejection and stale versions, then repeats the transfer
to the first numeric boundary. It verifies both sides after reopening SQLite.
This generator targets initially enabled, state-preserving pairs within 127
successful repetitions. Stateful setup and larger batches need separate tests.
The parity driver accepts optional
`OZMA_PROGRAM_BUDGET` JSON with positive `max_ms`, `cpu_seconds`, `rss_kib`
and `sqlite_bytes` limits. The CPU and RSS counters cover the driver process.
For Studio, see [Temporal presentation](temporal-presentation.md) for separate
scene evaluation and browser measurements. Calibrate budgets independently
on each target device.

### Selection and editing handoff

`program_handoff.SelectionHandoff(store, session, records, key, model)` bridges
the selection store to the existing browser `selections` and `onSelection`
options, or to a mounted `NativeEditor` via `attach(editor)`. Expose callbacks
through a trusted host bridge. Detach and rebind after revision or model
changes. Native tree and document fields persist focus coordinates. Existing
multiline runs use Ctrl+Enter for commit. `insert_paragraph` and `move_node`
require explicit owner acceptance and rebuild the fields in the same root.
`format_selection(bold=True, italic=False)` formats one native field selection.
`format_range(start, end, bold=..., italic=...)` spans runs and paragraphs,
using half-open Unicode code point offsets with one newline between paragraphs.
Both require a host accepting `format_range` through `widget_edit.propose_edit`.

`program_selection_sync.RemoteSelectionStore.https(url, token, cafile=...)`
can back the same handoff. Mount `make_selection_post_handler` at `/selection`
with a `SelectionSyncService` whose resolver supplies the current records and
model for the session. Clients send coordinates, identities and model digests.
Each client uses its own bearer credential. Reload to observe another client's
latest selection; the adapter does not push updates to mounted controls.

The Python and Rust delivery hosts accept authenticated `POST /settings` using their
existing identity and `X-Ozma-Action: 1` checks. Send the same read/write JSON
as `LayoutSettingsService`. Stale writes return 409. The separate HTTPS bearer
adapter remains available separately.

## Reference behavior and gaps

* [Word Home and Font](https://support.microsoft.com/en-us/word/word-for-new-users)
  and [Word shortcuts](https://support.microsoft.com/en-us/accessibility/word/keyboard-shortcuts-in-word):
  compare selection formatting and ribbon collapse. Full styles, KeyTips,
  tracked changes and DOCX round trips remain outside this check.
* [Excel basic tasks](https://support.microsoft.com/en-us/excel/basic-tasks-in-excel)
  and [Google Sheets SUM](https://support.google.com/docs/answer/3093669?hl=en):
  Ozma fills an empty cell using the contiguous range above, otherwise to
  the left. Adding a row appends it. Insertion at a chosen index with reference
  rewriting, pivot tables and XLSX round trips are separate gaps.
* [PowerPoint basic tasks](https://support.microsoft.com/en-us/powerpoint/basic-tasks-for-creating-a-powerpoint-presentation)
  and [Google Slides presentation](https://support.google.com/docs/answer/1696787?hl=en):
  compare creating and presenting slides. Master layouts, presenter notes and
  PPTX round trips are not covered.
* [Google Docs shortcuts](https://support.google.com/docs/answer/179738?hl=en):
  compare editing menus and Alt+/ tool search. Search covers available menu
  commands. Suggesting mode, threaded comments and shared revision history
  are separate work. JSON export and Canvas are Ozma-specific checks.

These are documented reference workflows. The automated run exercises Ozma;
it does not log in to the reference products or compare their screenshots.
