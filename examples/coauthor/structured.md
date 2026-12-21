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

Addresses resolve against the supplied snapshot. Each changed paragraph or cell has a stable ID. One decision covers the entire batch. Independent targets can advance; touching a target since checkout invalidates a proposal even if the text later reverts. On contract failure the proposal remains pending. `disclose` takes a trusted host policy and returns selected accepted values. Keep `snapshot` and `reviews` restricted: they expose full content. The table shape is fixed, values are strings and formulas are never evaluated. CSV output prefixes formula-like strings with an apostrophe.

## Importing a Word review from SharePoint

Map a drive and item to a resource in trusted host configuration. Keep the original package and a trusted paragraph-only snapshot of the exact export. Install `defusedxml`. `GraphDrive(drive_id, token_provider).download(item_id)` returns `(etag, data)`; the callback supplies a current bearer token. Pass `propose_word(doc, actor, snapshot, data)` to submit supported tracked text as one pending batch. The submitting principal owns it. Word author strings confer no permissions. Base text must match; untracked changes and tables are unsupported. Comments and styling stay in the source package. This path does not write back automatically.

`drive.upload(item_id, etag, data)` replaces the entire file. Use only for separately authorized, complete bytes. It checks metadata and sends `If-Match`; verify conditional write behavior with your tenant before enabling writes. Inspect the remote item after any uncertain response. The reference limits transfers to 1 MiB, allows a restricted set of ID characters and follows one HTTPS content redirect to a SharePoint or 1drv subdomain without the bearer token. The tests use mocked Graph responses and real DOCX bytes. They do not establish Office fidelity or tenant interoperability.
