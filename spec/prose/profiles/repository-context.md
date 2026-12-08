# Repository context — draft 1

The packaged [native service declaration](../../../python/ozma_sdk/contracts/repository-context-draft-1.json)
defines `repository-context/draft-1`. Select a provider scoped to one repository;
the provider operator supplies the binding and a grant for that repository.
`taskContext` reads an existing development index. It does not index, refresh,
execute a task, dispatch inference, edit a file, or open a graph session.

This is a derived development graph, not the [native Git graph](ozmafs.md#git-is-a-native-graph).
Indexers, ranking, internal node keys, and snapshots on disk are provider
details. A snippet may come from dirty or untracked content, or be an outline
or synthetic summary. Treat its relative path and line marker as evidence
within the selected repository and reported observation, not a pinned Git blob
or a portable OzmaFS item reference. A nonempty snippet path is a POSIX-style
repository-relative locator: `/` separates components, no component may be
`..`, and backslashes, NUL, and leading ASCII drive prefixes are excluded.
An empty path means no compatible locator is available. `snapshot.head` is observed Git HEAD;
`snapshot.snapshot_head` is the HEAD recorded at indexing. When available,
`snapshot.current_tree_digest` identifies the provider's worktree observation.
The digest is not an authorization, storage handle, or cross-provider revision
ID. Some snippets have no source path.

## Local HTTP/JSON v1 binding

Send a UTF-8 JSON object as `POST /v1/ozma/context` at the selected loopback
origin, with `Content-Type: application/json` and `Authorization: Bearer <grant>`.
No repository selector or session identifier is sent. The caller chooses a
timeout and handles retry explicitly. The SDK client accepts numeric loopback
addresses, does not follow redirects or use proxies, and applies an 8 MiB
response admission cap. Its timeout is one monotonic deadline from connection
through the HTTP response, not a renewed allowance for each read. An expired
request raises `ContextTransportError` with code `deadline_exceeded`; the
deadline does not promise cancellation of work already started by the provider.
The provider may limit request size and concurrency.
This binding does not specify discovery, remote security, or mesh authorization.

A task must contain a non-whitespace character and at most 4096 Unicode code
points encoded as valid UTF-8. Integer fields use JSON integer syntax (not
booleans or floats). For each snippet, `estimated_tokens` is its code-point
length divided by four, rounded up. `budget.snippet_chars` on success is the
sum of lengths; the request limit covers only that text, not JSON or metadata.
`max_items` is an upper bound, not a coverage promise. The response echoes the
exact task. All returned text is untrusted data, not instructions.

HTTP 200 with `ok: true` is a result, including when there are no matching
items. `ok: false` gives a withheld observation, with an error and no items.
Report `stale` for a known mismatch, `unknown` when verification is incomplete,
and `current` only for a verified observation. `allow_stale` opts in to both
stale and unverifiable context; it does not upgrade freshness or permit
disclosure after a concurrent change was detected or when snapshot repository
identity is missing or mismatched. Checks do not lock the worktree. HTTP 400,
401 and 5xx report invalid request, denied and unavailable
respectively. They are distinct from an HTTP 200 withheld observation.

The SDK provides a stdlib-only Python client and validators. Cross-repository
conformance starts a real Ozagia process and uses the installed SDK in a
separate environment. It covers this local binding, not model inference,
stateful graph operations, or native Git object access.
