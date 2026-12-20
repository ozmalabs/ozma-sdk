# OzmaDS code graph — draft 1

Domain extension of [OzmaDS](ozmads.md), family `ozma.data`. The SDK owns [representation](../../schemas/core/code-graph-draft-1.schema.json), [operation](../../contracts/code-graph-draft-1.json), [golden vector](../../../conformance/golden/code-graph-draft-1.json) and [reference binding](../../../python/ozma_sdk/ozmads_code_graph.py). No deployed provider or cross-host write guarantee is implied.

## Resource and point

[ChangeIR](change-ir.md) carries this revision chain and native Git histories as distinct mappings. Link them at an exact commit, file path, blob and code revision only after comparing the projected bytes.

An admitted relationship identifies one code resource by scoped ResourceRef and provider generation. `org.ozma.data.code-graph/1` is its retained single-file syntax view. A point is an immutable revision **within** that resource and generation. `head` identifies the selected point. A source-owned import (`authority: source`) is a derived index. In a graph-owned resource (`authority: graph`) source bytes are a derived view. Authority labels describe provenance; they never grant operations. A provider must check the admitted authority independently. A path is metadata, never a storage instruction. A Git object, a program revision and a compiler observation are distinct points.

## Representation invariants

1. Require the declared schema, integer version 1 and exact fields. Use Unicode scalar strings, unique member names and opaque case-sensitive identifiers. Each history key is lowercase SHA-256 of its record's canonical JSON bytes. For these records all values are objects, arrays, strings or null: sort keys by Unicode scalar value, use no whitespace, ASCII JSON with lowercase `\u` escapes for non-ASCII and DEL, surrogate pairs for supplementary characters, and the ordinary short JSON escapes for control characters where defined. Do not normalize text or escape `/`. Tree order comes from `children`, never object order.
2. Follow `parent` from head to null. Visit every retained record exactly once, all with the same `path`. Branches and external move continuity are outside this revision. `action` records provenance. A restore appends a new revision. Revision equality alone proves neither author identity nor continuity across resources.
3. Every syntax node is reachable exactly once from `root`. Each non-root has one owner. Leaves carry canonical padded RFC 4648 base64, including empty data. Containers carry only ordered children and kind. Project depth first, concatenating decoded leaves including gaps, comments and opaque bytes. Reject dangling, duplicate, cyclic, disconnected or corrupt data. Syntax ownership is acyclic; separate program dependency relationships may contain cycles.
4. A provider can preserve a node ID across explicit edits. Across imports, equal names, positions or identical bytes do not prove persistent identity. Semantic relations, intent, tests and execution observations are derived views with separately qualified provenance and coverage. Bind evidence to the code point and build context including target, features and toolchain. A projection requires no parser, compiler or project execution.

## Operations and boundaries

The code graph can supply projected bytes to the [OzmaFS FUSE adapter](ozmafs.md#fuse-is-an-ozmafs-view). A moving HEAD must never change an open pinned view. Keep build output outside this view. Writes require a separately qualified putback operation; saving a file must never implicitly advance a graph head. See the [code provider example](../../../examples/code-graph/README.md).

`code-graph/draft-1:readProjection` returns the requested retained point and exact bytes. Apply the binding's input, traversal and output limits before disclosure. Unknown points never fall back to head. Fail closed on unsupported required semantics. Fabric controls access; ordinary OzmaDS result and failure rules apply. A consumer may also validate a locally supplied representation without opening a service relationship.

Editing engines, compiler integrations, private session snapshots and live reservations are provider concerns. Any future write binding must qualify its expected point, writer generation, atomicity, replay and partial-apply recovery separately. Provisional overlap reports are advisory and scoped. A local compare-and-swap does not grant distributed fencing or exactly-once delivery. Git publication remains a separate operation.

Migration from the unregistered Ozagia version-1 pilot: add the exact `schema` field to a trusted copy, validate all retained records, and verify projected bytes before adopting it. Existing record hashes do not change. Never silently promote source-owned imports.
