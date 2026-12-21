# Reviewing paragraphs and cells

Run with `PYTHONPATH=python` in the SDK checkout. The host authenticates each actor and supplies both policy callbacks. This example uses fixed names for a disposable document.

```python
from tempfile import TemporaryDirectory
from pathlib import Path
from ozma_sdk.delta_structure import create
from ozma_sdk.ozma_delta import Sheet, Structured

def authorize(resource, actor, action):
    return action in {'writer': ('read', 'edit'), 'owner': ('read', 'review', 'disclose')}.get(actor, ())

def valid(state):
    return state['blocks'][1]['rows'][0][0]['text'].isdigit()

with TemporaryDirectory() as tmp:
    base = create('budget-42', ['Forecast'], [[['10', 'private note']]])
    doc = Structured(Path(tmp) / 'db', base, authorize=authorize, validate=valid)
    snapshot = doc.snapshot('writer')
    sheet = Sheet(snapshot, snapshot['blocks'][1]['id'])
    edits = sheet.paste('A1', [['12']])
    proposal = doc.propose('writer', snapshot['revision'], edits)
    doc.review('owner', proposal, True)
    cell = sheet.target('A1')
    assert doc.disclose('owner', lambda actor, target: target == cell) == {cell: '12'}
```

Addresses resolve against the supplied snapshot. Each changed paragraph or cell has a stable ID. One decision covers the entire batch. Independent targets can advance; touching a target since checkout invalidates a proposal even if the text later reverts. On contract failure the proposal remains pending. `disclose` takes a trusted host policy and returns selected accepted values. Keep `snapshot` and `reviews` restricted: they expose full content. Without explicit bindings, values are strings. CSV output prefixes formula-like strings with an apostrophe.

## Importing a Word review from SharePoint

Map a drive and item to a resource in trusted host configuration. Keep the original package and a trusted paragraph-only snapshot of the exact export. Install `defusedxml`. `GraphDrive(drive_id, token_provider).download(item_id)` returns `(etag, data)`; the callback supplies a current bearer token. Pass `propose_word(doc, actor, snapshot, data)` to submit supported tracked text as one pending batch. The submitting principal owns it. Word author strings confer no permissions. Base text must match; untracked changes and tables are unsupported. Comments and styling stay in the source package. This path does not write back automatically.

`drive.upload(item_id, etag, data)` replaces the entire file. Use only for separately authorized, complete bytes. It checks metadata and sends `If-Match`; verify conditional write behavior with your tenant before enabling writes. Inspect the remote item after any uncertain response. The reference limits transfers to 1 MiB, allows a restricted set of ID characters and follows one HTTPS content redirect to a SharePoint or 1drv subdomain without the bearer token. The tests use mocked Graph responses and real DOCX bytes. They do not establish Office fidelity or tenant interoperability.

## Structural decisions and historical reports

`doc.propose_blocks(actor, revision, operations)` creates a pending proposal against the current revision. Each insertion supplies a valid paragraph or table block with fresh IDs. For example, `{'op':'insert', 'block':block, 'before':None}` appends. Move with `{'op':'move','id':block_id,'before':other_id}` or delete with `{'op':'delete','id':block_id}`. Review through `doc.review`. New proposals retain a private baseline until decision. At acceptance, disjoint edits can be rebased even after reopening the database. Changed targets, competing insertions at the same gap or missing anchors can require a new proposal. Older proposals without stored baselines require their original revision. Removed block and cell IDs are retired. Text proposals can follow a moved block by identity.

Give a trusted publisher the `publish` permission. `doc.project(actor, ledger)` emits proposal and decision metadata, excluding text and actor names. Recording starts on upgrade. Use `delta_history.project_run(worker, ledger, parents=[decision_point])` for a causally related execution. Repeat with identical root parents for idempotent publication. `delta_history.counts(ledger, through=point)` counts transitions by scope, kind and status in inclusive ledger order. It counts events, not current outstanding work. Existing signed subscriptions can replicate the selected scopes and their prerequisites. Treat resource names, node names and timing as sensitive metadata.

## Office projections and change notifications

* `export_xlsx(sheet, {'A1':'integer','A2':'integer'}, {'B2':'=SUM(A1:A2)'})` uses optional `openpyxl` and an existing grid containing the named cells. `delta_xlsx.dependencies(sheet, formulas)` maps formula cells to stable input IDs. `read_xlsx(data, sheet)` requires `defusedxml` and the trusted original table snapshot. It accepts a single rectangular worksheet in the exported inline-string subset and returns edits, types and formulas for [typed review](#typed-review-and-word-ingestion). `evaluate(sheet, types, formulas)` computes exact integer rectangular SUMs in dependency order, ignores text and booleans in ranges and rejects cycles and results over 15 digits. It implements no other Excel functions.
* `patch_docx(data, [{'paragraph':0,'run':0,'before':'old','after':'new'}])` uses optional `lxml` to edit direct body paragraphs and direct runs. The unchanged ZIP parts retain their contents, including embedded objects. The document XML is reserialized. Use a trusted source package, retain the original and independently review the result. This function does not sanitize attachments or implement full Word editing.
* `GraphChanges(path, drive, subscription=subscription_id, client_state=secret)` consumes one drive delta page per `tick()`. `events(after=seq)` returns changes and deletions. `download(seq)` checks the downloaded version against the recorded event before returning `(item, etag, data)`. Map that item to an authorized resource before proposing changes. Protect the SQLite file including continuation tokens. Use a single thread per connection and close it after use. A host can forward a validated notification to `notify(subscription_id, client_state)` to wake `wait(timeout)`; periodically poll even without notifications. The adapter does not register a webhook, handle tenant-specific resync or automatically accept remote changes.
* `GraphWebhook(drive, callback, client_state)` manages `create(expiration)`, `renew(subscription, expiration)` and `delete(subscription)`. The host supplies a public HTTPS callback, performs Graph validation and routes notifications to `receive(payload, changes)`. Registration and delivery have only been tested with mocked Graph responses. Schedule renewals before expiration and continue periodic polling.
* `media(data)` lists package media digests. `replace_media(data, path, expected_digest, replacement)` replaces one PNG or JPEG with matching format markers. It checks the previous digest and retains unrelated part contents. It does not decode or sanitize images. `media_resource(authority, document_id, path)` is stable while the package path remains assigned to the same object.

## Device-authenticated grid

Install `cryptography` and use a browser supporting Web Crypto Ed25519. From the SDK checkout run:

```sh
PYTHONPATH=python python3 examples/coauthor/grid.py ./grid-data
```

Open `http://127.0.0.1:8791/` in two separate browser profiles. Tabs in one profile share a nonextractable device key stored in IndexedDB under a Web Lock. Verify each displayed device ID and public key with the intended participant. In a separate terminal enroll each profile, substituting the displayed values:

```sh
PYTHONPATH=python python3 examples/coauthor/grid.py ./grid-data --enroll Alice DEVICE_ID PUBLIC_KEY
```

Click **Load latest**, change a paragraph and budget, then **Propose changes**. Refresh the other profile and accept or reject the batch. Reload after a decision. The demo grants each enrolled principal read, edit and review access including self-review. Use `Devices.revoke(device)` on the host before **Forget local identity**; removing local storage alone does not revoke keys held by other tabs. The 60-second single-use challenge covers the resource, action and exact request payload. This loopback example provides no hosted identity federation. Run `PYTHONPATH=python python3 examples/coauthor/check_grid.py` with Playwright Firefox for the two-user test.

## Typed review and Word ingestion

Pass `bindings={table_id: {'types': types, 'formulas': formulas}}` to `doc.propose` with the corresponding cell edits, covering every table. A binding-only proposal may pass `[]`. Acceptance requires the same revision and stores accepted types, formulas, dependency IDs and calculated values together. `doc.typed_snapshot(actor)` reads those values. Ordinary edits recalculate within the acceptance transaction. Keep table identities fixed for a typed document; shape changes requiring replacement bindings need a separate migration.

`OfficeSync(path, changes).tick(resolve)` consumes one previously recorded Graph event. Resolve each authorized item to `(document, authenticated_actor, trusted_export_snapshot)` or return `None`. A receipt pinned to drive, item and ETag allows replay after a crash between proposal creation and cursor advancement. Inspect `outcomes(drive_id)` for deletions, unmapped items, stale documents and conflicts. These require host action; a deletion never deletes the authoritative document automatically.
