# Offline document review and selective delivery

From the SDK checkout set `PYTHONPATH=python`. Use a new database for this example:

```python
import json
from pathlib import Path
from ozma_sdk.ozma_delta import Anchor, Document, Resource, export_docx
from ozma_sdk.delta_offline import checkout, replace

brief = Resource('team.example', 'document', 'meeting-42')
doc = Document('brief.db', 'Brief\nMeet Monday', resource=brief)
author = doc.join('Alice')
reviewer = doc.join('Bob', review=True)
base = doc.state(author)
anchor = Anchor.capture(brief, base, 11, 17)
branch = checkout(base)
replace(branch, 11, 17, 'Friday')
Path('draft.json').write_text(json.dumps(branch))

# Another editor inserts a prefix before Alice reconnects.
doc.edit(reviewer, 0, 0, 0, 'Team ', track=False)
review = doc.submit(author, json.loads(Path('draft.json').read_text()))
assert anchor.resolve(review) == (16, 22)
doc.comment(reviewer, review['revision'], 11, 15, 'Confirm the time?')
review = doc.state(reviewer)
Path('review.docx').write_bytes(export_docx(review, bold=[(0, 10)]))
ids = [c['id'] for c in review['changes'] if c.get('branch') == branch['id']]
assert doc.review_many(reviewer, review['revision'], ids, 'accepted')['text'] == 'Team Brief\nMeet Friday'
```

`Resource` identifies an authority, domain and stable key. Reuse that identity across representations of the same resource. Keys must not be recycled. Omitting the identity on initial creation generates a local identity stored with the document. Positions count Unicode code points, end exclusive. Anchors follow independent edits and reject ambiguity. These are text anchors; structured cells, symbols and rich ranges require their own mappings.

Branches contain the entire starting text. Protect them as private documents. Edit coordinates refer to the original checkout. An authenticated host submits the branch under a current editor session. Branch edits become pending suggestions together; conflicts, wrong identities and stale overlapping passages reject the batch. Exact resubmission under the same principal is idempotent across restart. Changed payloads require a new checkout. A display name is the demo's principal; production hosts must supply unique authenticated names. Submission does not bypass review or admission checks.

## DOCX scope

`export_docx` writes a new WordprocessingML package: accepted plain paragraphs, native pending insertions and deletions, explicit bold ranges and anchored comments. A replacement becomes distinct deletion and insertion revisions with package-local IDs. Replies become attributed paragraphs within a comment. Resolution flags, prior decisions and original document history remain in OzmaDelta. Conflicts, detached comments, overlapping edits, edits spanning paragraph breaks and boundaries splitting tracked edits are rejected. This is a review projection, not a full Office round trip.

With `defusedxml` installed, `read_docx(Path('review.docx').read_bytes())` extracts base text, revision runs, base-text bold spans and comment ranges for inspection. It does not apply changes or reconstruct offline branch identities. Only the documented subset is supported. The reader ignores other package parts and may reject documents from general-purpose editors. There is no SharePoint or Microsoft Graph session here.

## Disclosure and recovery

`doc.project(internal_ledger, parents=[source_point])` publishes metadata from a transactional document outbox, excluding text and presence. Call it again with the same prerequisites after an interruption. Existing documents begin recording at upgrade; earlier actions are not fabricated. Use `Ledger.ingest` with the returned point as a parent for code or inventory ChangeIR histories. This relationship must be supplied by the host.

```python
from ozma_sdk.ozma_delta import Ledger, Projection

internal = Ledger('private.db')
doc.project(internal)
public = Ledger('disclosure.db')
projection = Projection(internal, public, policy='actions/1', scope='actions',
    allow=lambda row: {'action': row['ref']['action']} if row['kind']=='document-operation/1' else None)
mapping = projection.project()
```

The trusted callback returns permitted fields or `None`. Edges traverse hidden intermediates to their nearest visible prerequisites. Order, visible counts, equality and reachability can still disclose information. Choose a new destination and stream for changed policy. The projection database includes **private source identifiers and disclosure decisions**. Never distribute its file or mapping. Serve only the projected ledger feed via a [signed subscription](../infrastructure/services.md#signed-pull-replication). Keep the destination dedicated to that policy.

`Delivery('worker.db', stream).tick(replica, fetch)` calls `fetch(replica, limit)`; bind this to `pull` with host-held TLS and signer settings. The worker persists retry time and exception type. The replica already persists its verified cursor. A zero count may indicate backoff; check `status()`. `serve(replica, fetch, stop, interval=5, on_error=report)` runs a stoppable polling loop on a POSIX host. The host must supervise it. No credentials are stored by the worker.
