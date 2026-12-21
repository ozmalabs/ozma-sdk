# OzmaDelta coauthoring and Track Changes

For the separate device-authenticated paragraph and spreadsheet editor, see [structured review](structured.md#device-authenticated-grid). Each tab uses a host-enrolled key. The original plain-text demo below still uses display names.

See [offline edits and Word review](offline.md) for detached JSON working copies and DOCX projection, and [structured review](structured.md) for cells, Word proposals and the Graph adapter.

Open **Offline tracked draft** while connected, enter a unique passphrase of at least 12 characters, unlock the vault and start from accepted text. Wait for **Draft saved locally** before closing. Once the service worker has cached the app shell, reload offline at the same address, enter your display name, choose **Open saved draft offline** and unlock. Reconnect and join to submit one contiguous replacement against the original revision. On conflict, copy the draft before discarding it and starting again.

The browser stores encrypted drafts using Web Crypto and serializes writes with Web Locks. The name and resource identifier remain visible. Passphrases cannot be recovered. Local encryption does not authenticate a participant to the server or protect a running page on a compromised device. Use a private profile and discard drafts when finished. Older plaintext drafts remain separate until removed; back them up before using the removal button. Only static demo assets are cached. The demo requires a browser supporting service workers, Web Crypto and Web Locks.

From the SDK root, run `PYTHONPATH=python python3 examples/coauthor/run.py shared.db`. Open `http://127.0.0.1:8787/` in two tabs with different names. Select Monday in one tab and watch the other tab highlight it. Enter Friday and apply with Track Changes checked. The accepted text stays Monday until someone accepts. Reject a second suggestion to keep Friday. Leaving removes presence; restarting with the same database restores content and review history.

Use `--require-tracking` with a new database to enforce review. Use the same flag on restart. Otherwise the checkbox permits direct edits, which still appear as applied in history. An empty replacement deletes a selection; a collapsed selection inserts. After a revision change, reselect the target before submitting a draft. Conflicted proposals can be rejected and resubmitted against a fresh selection.

```python
from ozma_sdk.ozma_delta import Document

doc = Document('brief.db', 'Meet Monday', tracking=True)
alice = doc.join('Alice')
bob = doc.join('Bob', edit=False, review=True)
doc.presence(alice, revision=0, start=5, end=11)
proposal = doc.edit(alice, 0, 5, 11, 'Friday')
result = doc.review(bob, 0, proposal['changes'][-1]['id'], 'accepted')
assert result['text'] == 'Meet Friday'
```

## Live typing, discussion and review

Open **Live typing** to edit accepted text directly. This separate editor autosaves after a short pause (180 ms) and is unavailable under mandatory tracking. The Track Changes checkbox controls the passage editor only. Each typing burst sends one contiguous replacement with its original text and base revision. `doc.splice(token, revision, start, end, before, after, track=False)` rebases across independent edits in applied order. An overlapping replacement, concurrent insertion at the same caret or missing history blocks submission. Copy an unsaved draft before discarding it; there is no offline queue. Two edits in one burst can encompass unchanged intervening text, so conflicts can be conservative.

Select a passage in the shared document, write in Discussion and send. Replies and resolve/reopen actions persist. Selecting the quoted passage jumps to its current location. An overlapping edit detaches the thread and preserves the quote. All participants see the discussion. `comment`, `reply` and `resolve` require edit or review permission.

Filter tracked changes by author or status. Accept all and Reject all act on the displayed pending IDs after confirmation. `doc.review_many(token, revision, ids, decision)` checks the whole selection in one transaction. Conflicting approvals roll back together. The admission callback checks the final combined text, including when two changes only satisfy the contract together.

Use one coordinator per SQLite file. The host authenticates identities and grants roles. Sessions expire after 30 seconds of inactivity. Offsets count Unicode code points, end exclusive. `revision` counts applied text edits. `sequence` advances once per durable operation, including a discussion or a whole review batch. Presence advances neither. `validate=` can supply a trusted, fast, pure callback approving the complete accepted text with literal `True`; use the same policy on reopen. The callback runs inside the write transaction. This standalone document store does not inherit S3 bucket policies.

The loopback demo trusts local users, grants everyone edit and review rights and allows self-review. Long polling reports document and presence changes with a ten-second heartbeat. The cursor belongs to this server process. SQLite retains the full document and change list including deletions. Use small, non-sensitive plain text. The demo has no Microsoft 365 connection or production identity provider. For the two-user smoke test, install Playwright and its Firefox browser and run `PYTHONPATH=python python3 examples/coauthor/check_browser.py`.
