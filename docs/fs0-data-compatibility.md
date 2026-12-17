# FS0 data compatibility baseline

**Scope:** D0.1 evidence and crosswalk only. This records the downstream OzmaOS FS0 pin against the SDK tree reviewed here; it does not revise an identifier, define a new IR, or claim a qualified provider.

## Immutable comparison points

| Role | Commit | Tree | Relevant immutable references / digests |
|---|---|---|---|
| OzmaOS downstream FS0 pin | `292e4c2444b82a587f2f0cb416bc2bb9988aa83b` (merge, 2026-12-08) | `5d6aa2bc0488c609b0c52eb9f053f4f850776aaa` | OzmaFS blob `9cdbad8db139aa0b2c0b324c2acce5372d2ef8bc`, SHA-256 `2df20789ec35190622c423892abcdaa1d1af031cc85c94d3103f7e6ad66b56c6`; Storage Graph blob `4659714a7a30bb186512d017d5728dc5584427d1`, SHA-256 `5f98ffd64175d0ea7b50e0d95b7811ede5261d82d73aadf880da6eb6ec713555`; Storage IR blob `179ef79378d11adaaf965fbfec6c02cc70db3f96`, SHA-256 `aaf41c94361dc6fcd7893ce50fdd313b079a101bb6a34ddf33efce9c0bf1e43f`; Fabric assurance blob `00e5a768765d4a56d5b2101bb11e099d52576583`, SHA-256 `f7df5d0feb46bb4bd7b4603e28dcc33d46a506e23f925d43a9783a8af93d0954` |
| SDK integration/current comparison tree | `c2a30fe13dab7721f0ae5307ba1b4d68595d70e8` | `1a781cd7b2844863cdf7d79932f68e23fb7ad311` | `spec/prose/profiles/ozmafs.md` SHA-256 `0a86a689851ce6e9dcffa1ae6bde6f4f28a8daa990c855b1eb8b103d3275d00a`; Storage Graph SHA-256 `f13cda2e2439f83f972d24dd4616a723878235413e4769fb3c40a8405f6a432f`; Storage IR and Fabric assurance are byte-identical to FS0 (hashes above). |

The FS0 tree has no dedicated storage golden JSON vectors: the retained test references are `conformance/suites/core/test_ozmafs.py` and `test_storage_query.py`. On the current SDK tree, those test files hash to `e89133507d8657df80414fc97b6a261f576983ff1694b37ae734a673a8565f66` and `db270a271b0f7ab8b5f4920d73192bccc6da0ea6d7587864c0ebb4506087ad1a` respectively. Current storage-reference schema SHA-256 is `11c36df6c5845026f2fece7c7423e3e5f01f29cd156b9aebdbdb6280a214b5d9`; item-store and storage-open draft-1 contract hashes are `f61f0734cb2f5d6d643c4edfeef272a050e4ebac165a70152670578b4901e5a1` and `ab12d9cc1dbc57993240f6ae935766356084c3e7b052cf411c9e7a87f11000eb`.

## Existing-reference crosswalk

| Existing source | Reuse for OzmaDS / compatibility boundary |
|---|---|
| [OzmaFS](../spec/prose/profiles/ozmafs.md), [`storage-reference/1`](../spec/schemas/core/storage-reference-v1.schema.json) | Logical authority + collection + item and selector (`head`, immutable revision, or live source incarnation); not a grant, backend ID, path, URL, digest, or display name. Catalog results inherit scope from the selected service. Git and preview mappings must retain native identity and selector/provenance explicitly. |
| [Item store draft-1](../spec/contracts/item-store-draft-1.json) | Resolve/read pinned item, bounded inline publish, retry/receipt. Collections scope identity, authorization and atomicity; revisions are immutable. Preserve its exact request equality and receipt behavior. |
| [Item catalog draft-1](../spec/contracts/item-catalog-draft-1.json) | Snapshot listing, exact media-type filter, pinned hits and explicit coverage; do not turn partial results into complete answers. |
| [Storage open draft-1](../spec/contracts/storage-open-draft-1.json) | Pinned/following read, initial revision + observation position, resume/gap, bounded reads and close. Observation position is part of open; discrete observations, not an implicit stream/write/session contract. |
| [Git graph draft-1](../spec/contracts/git-graph-draft-1.json) | Native refs/objects/ordered commit parents/ancestry/merge bases and separately advertised guarded ref advancement. Repository authority and native IDs remain distinct from paths and projected files. |
| [Storage graph](../spec/prose/profiles/storage-graph.md) | Logical nodes, typed edges, scoped identity, provenance, revision/consistency point and projections. File trees, relational records and native graph edges retain their own constraints; no implied common transaction or lossless projection. |
| [Storage IR](../spec/prose/profiles/storage-ir.md) | Physical/provider resources, native identity, backing/access edges, scoped evidence, binding generations and explicit translation loss. Describing resources does not grant access; substitution approval is bound to report, generations and evidence. |
| [Fabric assurance](../spec/prose/core/fabric-assurance.md) | Admission separates possible, permitted and evidenced guarantees. Keep operation/scope, aperture, dependencies, assurance dimensions and observed completion level explicit; acceptance, transfer, visibility, execution and persistence are distinct. |
| [OzmaDS draft](../spec/prose/profiles/ozmads.md) | Proposed service boundary alongside—not replacement of—OzmaFS. Reuse imported revisions and existing data operations where semantics match; adapters do not imply generic query or provider qualification. |

## Observed semantic delta since FS0

The pinned Storage IR and Fabric assurance texts are byte-identical at the reviewed integration point. OzmaFS remains draft-1, but has material contract clarifications: retry equality now rejects unsafe integer/decimal JSON inputs before binary64 rounding and defines canonical read values; following opens are scoped to the admitted item/session; item-level open explicitly excludes entry rename/unlink/replacement observation and requires `gap` when its boundary is invalidated; read of an observed new revision requires a separate pinned open. `item-store/draft-1` and `storage-open/draft-1` retain their IDs while adding stricter canonical Base64/pad-bit requirements and clarifying these semantics. Storage Graph adds explicit OzmaDS relation and makes view/projection and provider/query boundaries clearer. The SDK repository adds executable contract checks absent at the FS0 pin, including storage reference validation, canonical Base64 and time-format cases, observation result/failure cases, Git ref/merge-base boundaries, and partial-query/denial coverage. `test_storage_query.py` now consumes `tools/storage_reference.py` rather than defining the same small evaluator inline. These deltas are contract/test coverage changes, not evidence of an independently qualified native provider.

Focused test outcomes from the SDK root, using `conformance/requirements-ci.txt` in isolated environment `/applications/data/projects/ozmadev/.sdk-delivery-build/conformance-ci`: `python -m unittest discover -s conformance/suites/core -p 'test_ozmafs.py' -v` ran 10 tests and passed; `python -m unittest discover -s conformance/suites/core -p 'test_storage_query.py' -v` ran 3 tests and passed. Runtime manifest conformance ran 6 tests and passed; `tools/validate-portable-app.py` accepted both the SDK dashboard example and OzmaOS `apps/core-dashboard-cli/app-manifest.json`. System Python lacked the format checker, so its first exploratory run's format assertion was environment-induced; the hash-pinned CI dependency environment includes it. No code or fixtures were changed in response.

FS0's storage tests are retained by path and extended, not replaced. The baseline comparison found no FS0 storage golden-vector file to carry forward. New storage schema/contracts and tests are SDK-side additions; their presence does not retroactively make them FS0 wire requirements. No identity is reinterpreted and no provider/database behavior is inferred from a logical mapping.

## Decisions still open (do not infer defaults)

1. **Selectors and scope:** Which explicit selector forms and selector-composition rules are supported across item, graph, query and live data? Define behavior for moving head versus immutable revision versus live incarnation, query snapshot versus cross-source point, and scope propagation. An unspecified selector is not permission to substitute a current value.
2. **Asset identity and aliases:** What stable semantic asset identity maps file/object/document/media/graph projections, and how are aliases, renames, replacement, derivations and source changes represented? Keep physical/provider-native identity, logical item identity, path/key and human label separate; alias equivalence must not silently merge authority or object identity.
3. **Units, precision and time:** Which quantity/unit vocabulary, conversion rules, numeric precision/rounding, missing/null semantics, timestamp encoding, clock domain and interval boundary rules govern measurements and aggregation? Existing OzmaFS JCS limits govern its JSON binding only; they do not settle domain quantity semantics.
4. **Application/data references:** How does an application declare and resolve typed data dependencies, version/pin and authority scope, and how do application identity, data identity, provenance and derived results bind? A URI/path/label or application package alone is not a data grant or stable identity.
5. **Agreement → transfer → execution evidence:** What evidence and acknowledgment states establish agreement/admission, actual transfer (including source/destination and completeness), and execution/effect/persistence? Bind each to authority, selector, payload/result digest, policy/binding generations, freshness and observer; define uncertainty, retry, cancellation and revocation boundaries. Never equate accepted with transferred, executed or durable.

These are decision inputs, not proposed capabilities or an invented common IR. Resolve in a versioned contract/decision record before making interoperability claims.

## Retained focused checks

From repository root, run the existing focused suites (dependencies as listed by the repository):

```sh
python -m unittest discover -s conformance/suites/core -p 'test_ozmafs.py' -v
python -m unittest discover -s conformance/suites/core -p 'test_storage_query.py' -v
```

No native provider qualification is implied by these schema/reference tests. The exact commands were run for this baseline; outcomes are reported with the change review.