# Ozma storage graph (draft model)

Ozma has an inherent graph data layer. A filesystem and a database are different
projections and capability sets over data, not separate kinds of storage as far
as the graph is concerned. This graph is a logical contract; a provider need
not store its data in a graph database or copy it into a common engine.
[Storage IR](storage-ir.md) describes where the providers run, how their
capabilities are supplied, and what changes when substituting one binding for
another. [OzmaFS](ozmafs.md) defines item, catalog, Git and open semantics.
The [OzmaDS draft](ozmads.md) proposes how to negotiate these views alongside
other data services and qualify their answers.

## Common data model

- A **node** has a scoped identity, an extensible type and properties. It may
  name inline values, pinned byte representations, or provider-native data.
- An **edge** has its own identity, type and endpoints, and can have properties
  and provenance. Directory entries are edges carrying a name and view
  semantics. A file and a row can both be nodes; a foreign-key reference and a
  directory entry can both be edges without implying the same constraints.
- A **revision or consistency point** identifies exactly what a provider can
  pin: a node version, a committed change, a Git tree, a transaction snapshot
  or a manifest of files. Record scope and retention. A read can span several
  bindings without claiming they share an atomic snapshot.
- A **change** describes a transition affecting a node, edge, view or
  relationship. [ChangeIR](change-ir.md) is the shared OzmaFS/OzmaDS model
  for relating such transitions. A point identifies a state; a change can
  explain how it arose. Observation and retention are separate capabilities.
- **Views** expose file trees, object keys, relational rows, document
  collections, [HTTP resources and workspaces](http-resources.md), native Git
  history or typed graph traversals. Preserve native
  identities and semantics. A tree view can impose naming and acyclicity rules
  on its own edges without imposing them on the whole graph.

An open is a scoped, leased relationship with an observation boundary, whether
its target is a file, a record or a collaboration session. Durable data and
live relationships have independent lifetimes. Providers can implement opens
with different native machinery; the contract defines what an observer can
rely on, including coverage and gaps.

[Document IR](document-ir.md) specializes this model for established document
formats, provider-native structures and revision-scoped anchors.
[Media IR](media-ir.md) covers stills, layered and 3D assets, timed media and
live captures, native metadata, anchors, previews and symbolic icons.

## Provider model

A provider declares the subset it can serve: resolve, project/read, traverse,
query, stage/commit and observe/resume are independently qualified. Advertise
identity stability, predicate semantics, ordering, transaction and snapshot
scope, constraints, conflict behavior, durability and change coverage. Separate
query limits and pushdown from correctness: authorized evaluation can fall
back to another layer only with compatible semantics and declared coverage.
An index is a derived projection unless its provider owns the underlying facts.

| Example backend | Example binding and qualification boundary |
|---|---|
| Custom WAL and state store | Can own records, edges and a commit feed. Prove recovery, commit/receipt atomicity and retention rather than inferring them from having a log. |
| Parquet | Can serve typed scans and manifest-pinned snapshots. A table/catalog layer can add transactional publication and change history; a collection of Parquet files alone does not supply them. |
| PostgreSQL | Can map rows, constraints, joins, transactions and scoped changes. Expose only the isolation and change-stream behavior the binding actually supplies. |
| SQLite | Can back local records, edges and receipts under a local transaction. Qualify crash behavior and feed generation; SQL support alone implies neither a feed nor remote writer coordination. |
| NoSQL | Can store or project documents, key/value records or graph data. Describe actual atomicity and consistency, for example partition-local conditional writes and a lagging index. |
| Custom provider or delegated service | Implements the same negotiated subsets with its own data model and lifecycle. May be read-only, computed, federated or authoritative; no engine allowlist. |

Providers may compose: PostgreSQL can own catalog state, a WAL can carry
committed changes, and a Parquet projection can serve analytical queries with
a known watermark. There is one declared owner for each authoritative write
scope. Do not claim cross-provider atomicity, foreign-key enforcement or a
lossless round trip unless the composed binding actually provides it. Use the
Storage IR translation report to expose preserved behavior, emulation, loss
and unknowns when switching backing engines or projections.

## Search and indexing

Search is a general graph operation, independent of how an item is served.
A provider may supply authoritative data, a query engine/index, or both.
An application can interface its own index or delegate to an existing search
service without importing the underlying data into Ozma. Query capabilities
may include exact fields, text search and relationship predicates; each
binding declares supported evaluation, result grain, projection, ordering,
pagination, freshness and coverage. Ranking or approximate candidates do not
establish completeness or exact predicate matches.

An indexing interface can consume an authorized baseline plus committed changes
or scoped source observations, including removals and invalidated checkpoints.
Preserve source item and revision/representation evidence, index watermark,
and coverage. Require resync when changes may have been missed. Keep snippets,
counts, facets and ranking evidence within the caller's disclosure aperture;
authorize predicates and result disclosure separately. An index may point to a
live URL, a pinned snapshot, or data it cannot itself read. Recheck authority
and availability when opening. See the [object storage search semantics](object-storage.md#searching-by-aperture).

## SDK delivery

1. Define and register graph records for scoped nodes, typed edges and
   properties, provenance, view mappings and consistency points. Keep the
   graph open to application-defined types and retain native identity.
2. Define capability contracts for bounded traversal, typed queries,
   provider-local mutation, and open-bound change observation. Reuse item,
   catalog and Git contracts where their semantics match. Specify cursor and
   consistency boundaries before claiming federated queries or writes.
3. Qualify the same graph intent against the SQLite reference, a second
   independently implemented provider and a read-only Parquet projection.
   Run negative vectors for weakened transactions, missing change coverage,
   unauthorized edges and incomplete query results. Use native provider tools
   to check effective behavior and record translation loss.

This is a draft data model and qualification plan; the registered graph schema,
provider API bindings and adapters are pending.
