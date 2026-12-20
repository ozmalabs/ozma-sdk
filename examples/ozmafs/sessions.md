# OzmaDelta: register editable OzmaFS views

The Python SDK provides a local [session coordinator](../../python/ozma_sdk/ozmafs_sessions.py) and a [SQLite snapshot store](../../python/ozma_sdk/ozmafs_store.py). The [settings example](settings.py) uses JSON and INI. The [inventory implementation](../../python/ozma_sdk/inventory.py) uses a directory of JSON files, a relational SQLite image and Git. Both applications own their domain rules.

Run the settings example from the SDK root with Python 3.11+:

```sh
PYTHONPATH=python python3 examples/ozmafs/settings.py
```

The example creates a temporary authority, checks out two independent sessions, edits brightness through JSON and language through INI, previews both changes and publishes the reviewed candidate. The result is generation 1 with brightness `82` and language `fr`. The serial number stays in the private store. Neither Git nor FUSE is required for this example.

## Register a domain

```python
from ozma_sdk.ozma_delta import Sessions, SnapshotStore, View

# Callbacks from settings.py
store = SnapshotStore('settings-v1', validate, project, propose, merge)
sessions = Sessions('settings-v1', store, {
    'json': View('settings.json', json_export, json_read, pin_json),
    'ini': View('settings.ini', ini_export, ini_read, pin_ini),
}, editable=('display.brightness', 'display.language'))
```

Use a new recipe identifier when the interpretation of a working copy, validation policy or merge semantics changes. The store checks the recipe before reading or publishing. `editable` is descriptive; implement the actual restrictions in the callbacks. No global registry or automatic plugin loading is involved.

| Callback | Contract |
|---|---|
| `validate(private)` | Return a normalized JSON-compatible private dictionary or raise `ValueError`. Validate combined invariants here. |
| `project(private)` | Return the complete externally visible dictionary for this generation. Omit private fields. |
| `export(path, public)` | Create one file or directory in a new workspace. Return a JSON metadata dictionary, e.g. a Git base commit. |
| `read(path, base, metadata)` | Parse and validate a stable working copy. Return an edited public dictionary. Check schema, identities and format-specific conditions. |
| `propose(generation, base, edited, source)` | Return exactly `generation`, `base`, `source` and `changes`. The first three identify the selected public input. The domain defines the shape of `changes`. An unchanged working copy should produce no effective change. |
| `merge(private, proposals)` | Validate changes against retained public bases and the latest private state. Return a new private state preserving hidden fields. Reject conflicts explicitly. Called in both preview and commit; keep it deterministic and free of I/O and external effects. |
| `pinned(point, public)` (optional) | Yield `(relative_name, PinnedFile)` entries. `sessions.pinned_views(root, generation)` combines them and rejects name collisions. Use `mount_readonly` to expose them. |

Use `sessions.init(root, private)` once on a new path. `sessions.checkout(root, 'alice')` returns a private working directory at one generation. `sessions.collect(root, ['alice:json'])` derives proposals. For a reviewed publication:

```python
views = ['alice:json', 'bob:ini']
preview = sessions.candidate(root, views)
# Review preview['state'] before committing.
result = sessions.candidate(root, views, publish=True, expected=preview['candidate'])
```

The preview generation identifies the observed head. The publication generation identifies the resulting state. Candidate identity binds the recipe, scope, head, ordered selections, public proposals and proposed public result. Equivalent formatting edits can give the same candidate. The store checks the expected generation again in the write transaction, verifies retained bases and applies the same domain merge. A no-op leaves the generation unchanged. On a stale review or conflict, review a new preview; existing workspaces remain untouched.

## Scope and guarantees

The `Authority` protocol allows another implementation of `init`, `current`, `history`, `propose` and `publish`. The [in-memory test](../../conformance/suites/python/test_ozmafs_sessions.py) illustrates the interface. A replacement must supply its own atomic generation check, retained-base verification and deterministic preview semantics. Public history is available from the store. A portable ChangeIR mapping still requires domain-specific specification and validation; registering views alone does not define one.

Use trusted local callbacks and protect the entire root, including manifests. Stop writers during collection. Selections across files have no shared filesystem transaction. The reference store keeps full snapshots and collection reads public history in memory. There is no remote admission, distributed commit, continuous conflict notification or writable FUSE layer. Candidate digests are local review identifiers, not permission grants.
