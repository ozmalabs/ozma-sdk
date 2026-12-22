# Offline Snap assertion verification

The Python API fails closed and expects a separately built `snap-assertions`
executable via `OZMAPACK_SNAP_ASSERTIONS`. Build it with `go build` in this
directory. It consumes an assertion stream using snapd's assertions library in
a fresh in-memory database and requires `--expected-name` and
`--expected-snap-id` in addition to `--snap` and `--assertions`.

The helper uses `github.com/snapcore/snapd/asserts` and snapd's trusted roots.
It requires the snap-revision assertion's SHA3-384 digest and size to match
the supplied snap, resolves its declaration, and checks the required identity.
Any missing root, unsupported assertion format, ambiguity, identity mismatch,
digest/size mismatch, or library error fails closed. Python validates the
complete JSON response and independently checks the requested name and ID.

Verification is offline and read-only: it performs no `snap ack`, install,
enrollment, or remote query. No trust roots are bundled; snapd's compiled-in
trusted roots are used.

Use an absolute path to the trusted executable. The SDK verifies a private
staged copy before inspecting metadata and publishing an inert OzmaPack:

```python
from ozma_sdk.ozmapack_snap import import_store_snap
report = import_store_snap('hello-world_29.snap', 'hello-world_29.assert',
                           'hello.pack', expected_name='hello-world',
                           expected_snap_id='buPKUD3TKqCOgLEjjHx5kSiCpIs5cMuQ')
```

Only series 16 global-upload revisions are supported. Supply trusted identity
pins separately. An offline bundle may be stale: freshness, anti-rollback,
current revocation and launch authorization remain host responsibilities.
For the opt-in integration test set `OZMA_STORE_FIXTURE` to the absolute
`hello-world_29` basename without a suffix and `OZMAPACK_SNAP_ASSERTIONS` to
the built helper. The test also checks byte tampering and wrong-name rejection.
