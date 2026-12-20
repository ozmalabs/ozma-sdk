# OzmaDelta coauthoring and Track Changes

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

Use one coordinator per SQLite file. The host authenticates identities and grants roles. Sessions expire after 30 seconds of inactivity. Offsets count Unicode code points, end exclusive. Only applied edits advance the text revision. Check `changes` separately for proposal and review updates. `validate=` can supply a trusted, fast, pure callback approving the complete accepted text with literal `True`; use the same policy on reopen. The callback runs inside the write transaction. This standalone document store does not inherit S3 bucket policies.

The loopback demo trusts local users, grants everyone edit and review rights and allows self-review. It polls about once a second and stores the entire document and change list including deletions in SQLite. Use small, non-sensitive plain text. It has no Microsoft 365 connection, rich-text round-trip, offline merge or production identity provider. For the two-user smoke test, install Playwright and its Firefox browser and run `PYTHONPATH=python python3 examples/coauthor/check_browser.py`.
