# Repository context — draft 1

The [native service declaration](../../contracts/repository-context-draft-1.json)
defines `repository-context/draft-1`. Select a provider scoped to one repository;
the provider operator supplies the binding and a grant for that repository.
`taskContext` reads an existing development index. It does not index, refresh,
execute a task, dispatch inference, edit a file, or open a graph session.

This is a derived development graph, not the [native Git graph](ozmafs.md#git-is-a-native-graph).
Indexers, ranking, internal node keys, and snapshots on disk are provider
details. A snippet may come from an eligible dirty or untracked file, or be an
outline or synthetic summary. The provider must honor Git ignore rules
(including repository and configured excludes), exclude Git administrative
metadata, and use repository-confined reads that cannot follow an escaping
symlink. Check disclosure eligibility at delivery time even for cached,
untracked, or stale content. Filter secrets (including credentials, private
keys and environment files) from snippets, metadata and summaries. Use an
operator-approved disclosure policy and omit material if its provenance or
eligibility cannot be verified. These checks apply before rendering any
derived content and cannot be overridden by `allow_stale`.

Treat a relative path and line marker as evidence
within the selected repository and reported observation, not a pinned Git blob
or a portable OzmaFS item reference. A nonempty snippet path is a POSIX-style
repository-relative locator: `/` separates nonempty components; `.`, `..`,
and case variants of `.git` are excluded. A leading `~`, backslashes, colons,
and C0/C1 control characters (including DEL) are excluded.
An empty path means no compatible locator is available. `snapshot.head` is observed Git HEAD;
`snapshot.snapshot_head` is the HEAD recorded at indexing. When available,
`snapshot.current_tree_digest` identifies the provider's worktree observation.
The digest is not an authorization, storage handle, or cross-provider revision
ID. Some snippets have no source path.

## Authenticated loopback HTTPS/JSON v1 binding

The operator supplies the numeric loopback HTTPS origin, leaf certificate
SHA-256 pin (over DER), expected repository identity and repository-scoped
grant through a trusted configuration channel. Use TLS 1.2 or later. Verify
the pin before sending the grant or the task; certificate rotation requires
updating that trusted configuration. Send a UTF-8 JSON object as
`POST /v1/ozma/context` with `Content-Type: application/json` (only UTF-8 is
supported) and `Authorization: Bearer <grant>`. A TLS terminator is part of the
trusted provider and must reach its backend over a protected channel. A bare
loopback HTTP listener does not meet this binding.
No repository selector or session identifier is sent. The caller chooses a
timeout and handles retry explicitly. The SDK client accepts numeric loopback
addresses, does not follow redirects or use proxies, and applies an 8 MiB
response admission cap. Its timeout is one monotonic deadline from connection
through the HTTP response, not a renewed allowance for each read. An expired
request raises `ContextTransportError` with code `deadline_exceeded`; the
deadline does not promise cancellation of work already started by the provider.
The provider may limit request size and concurrency.
This binding does not specify discovery, remote security, or mesh authorization.

A task must contain a character outside Unicode `White_Space` and at most 4096 Unicode code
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
identity is missing or mismatched. A successful response must include
`snapshot.root` and `snapshot.snapshot_root`, both exactly equal to the
configured repository identity (for a filesystem provider, its canonical
checkout root); the client checks these values before returning the result.
Checks do not lock the worktree. HTTP 400 reports `invalid_request`, 401 and
403 `denied`, 404 `not_found`, and 5xx `unavailable`. Other HTTP statuses are
unexpected. These are distinct from an HTTP 200 withheld observation.

The SDK provides a stdlib-only Python client and validators. Cross-repository
conformance runs the installed `ozagia engine serve` CLI with TLS and a bearer
grant, and calls it from a separately installed SDK. On a controlled checkout,
it checks the certificate pin, repository identity, error responses, and that
serving leaves the checkout and index unchanged. It also checks that snippets
require explicit file approval for the exact source bytes. With `allow_stale`,
the provider can return an approved snippet from a stale checkout and still
withholds the file if its bytes no longer match the approval. These smoke checks
do not qualify the provider's full disclosure or secret filtering policy.
