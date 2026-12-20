# One dataset as files, Git and SQLite: precedents for OzmaFS and OzmaDS

Research note · 20 December 2026 · Non-normative. [Current adapter](../examples/ozmafs/README.md) · [ChangeIR](../spec/prose/profiles/change-ir.md) · [Collaboration research](change-ir-research.md)

**Closest precedents:** Fossil combines SQLite storage, a historical filesystem and incremental Git export. Kart lets ordinary GIS tools edit a SQLite working copy of Git-managed data. Docker's DataKit exposed versioned transactions through a filesystem. Each supplies a different part of the design. The strongest next experiment for Ozma is a **private, editable SQLite working copy** whose changes can be proposed, validated and published alongside file edits.

This is a targeted survey of documented mechanisms. I tested Fossil and SQLite locally; the other entries are documentation or literature findings. Product compatibility, performance and maintenance status need independent qualification before adoption. I found no evidence here that a single system provides arbitrary backend choice, all three stock client interfaces, and consistent bidirectional editing across all three. That is a scope observation, not a novelty claim.

## 1. Systems to study first

| System | Actual interface and direction | Lesson for Ozma |
|---|---|---|
| **Fossil** — [architecture](https://fossil-scm.org/home/doc/trunk/www/tech_overview.wiki), [SQL](https://fossil-scm.org/home/help?cmd=sql), [FUSE](https://fossil-scm.org/home/help?cmd=fusefs), [Git](https://fossil-scm.org/home/help?cmd=git) | SQLite repository holding immutable artifacts and derived indexes → historical files by check-in; incremental export to a separate Git repository. SQL sees internal storage. | Separate authoritative records, rebuildable indexes and mirrors. Expose a curated database to clients; direct SQL edits to Fossil internals can corrupt the repository. |
| **[Kart](https://github.com/koordinates/kart)** and [OGC GeoPackage](https://www.geopackage.org/) | Git-managed datasets ↔ editable SQLite GeoPackage working copy. Edit in GIS software, inspect `kart diff`, then `kart commit`. | A real SQLite file can be an application-native working copy. Standardize the domain schema, keys, supported updates and migration rules. A generic table of blobs is only a transport. |
| **[DataKit](https://github.com/moby/datakit)** and [Irmin](https://github.com/mirage/irmin) | Versioned trees and application-defined merges. DataKit's [9P filesystem](https://github.com/moby/datakit/blob/master/9p.md) offers `ro`, snapshots, per-transaction `rw`, `msg`, `parents`, `ctl`, watches and ref updates. DataKit was archived in 2025. | A useful reference for Ozagia sessions. `head.live` can skip intermediate commits; `reflog` has different delivery semantics. Distinguish current head, observable transitions and durable replay. Do not assume its streams survive disconnection. |
| **[Git-MediaWiki](https://github.com/Git-Mediawiki/Git-Mediawiki/blob/master/docs/User-manual.md)** | Wiki revisions ↔ Git commits through a local Git remote helper. The helper translates pushes into wiki edits and documents resynchronization. | Concrete non-Git backend for Git clients. A Git client with a helper differs from a stock client using a native Git endpoint. Record the accepted native revision after conversion. |
| **[Josh](https://github.com/josh-project/josh)** | Filter and transform Git history to present selected parts of repositories as independent Git views. | A projected commit may have a different ID or collapse an upstream change. Track source-to-view correspondence and filter revision. A filtered path by itself is no authorization boundary. |
| **[git-history](https://github.com/simonw/git-history)**, [MergeStat Lite](https://github.com/mergestat/mergestat-lite), [gitbase](https://github.com/src-d/gitbase) | `git-history` derives SQLite history tables from data in Git. MergeStat Lite and gitbase provide SQL query interfaces over repositories. | Distinguish a portable database artifact from a query service. Model logical record history separately from Git ancestry. |
| **[LiteFS](https://github.com/superfly/litefs)** and [sql.js-httpvfs](https://github.com/phiresky/sql.js-httpvfs) | LiteFS intercepts SQLite file operations through FUSE for replication. The browser VFS retrieves ranges of an existing SQLite image using HTTP. | Both assume SQLite's physical format already exists. Neither establishes a method for synthesizing arbitrary relational pages independently from graph queries. |

### Local reproduction: Fossil 2.23 on Linux

I used the Ubuntu binary in a temporary directory with an isolated home, a new repository and two versions of `item`. The essential commands were:

```sh
# From a fresh disposable directory with fossil, git, sqlite3 and FUSE installed:
mkdir work mount
cd work
fossil init ../demo.fossil
fossil open ../demo.fossil
printf 'example 1\n' > item
fossil add item
fossil commit -m 'update 1'  # record check-in ID as first
fossil git export ../mirror
printf 'example 2\n' > item
fossil commit -m 'update 2'  # record check-in ID as second
fossil git export ../mirror
sqlite3 -readonly ../demo.fossil "SELECT comment FROM event WHERE type='ci' ORDER BY mtime;"
fossil fusefs ../mount &
# After mountpoint ../mount succeeds, with first and second set to the IDs above:
git -C ../mirror show HEAD~1:item | cmp - "../mount/checkins/$first/item"
git -C ../mirror show HEAD:item   | cmp - "../mount/checkins/$second/item"
fusermount -u ../mount
```

I used Python's SQLite binding and byte comparisons in place of the equivalent shell queries above. SQLite returned `initial empty check-in`, `update 1`, `update 2`. Git reported the same three messages. Both historical file comparisons passed, including the final newline. The mount was released. This tests incremental export and byte agreement on two linear revisions. It does not test native Git round-trip fidelity, concurrent writers, tags, merge history or Fossil-specific metadata.

Two details matter: Fossil allows lookup of check-in names that cannot all be enumerated, and its incremental Git mirror is separately materialized. OzmaFS should declare whether a namespace is discoverable, directly addressable or both, and report the source point at which a mirror is current.

## 2. Similar interfaces with different guarantees

| Need | Relevant software | Boundary to preserve |
|---|---|---|
| Compose names from independent servers | [Plan 9 from Bell Labs](https://9p.io/sys/doc/9.html), [rclone mount](https://rclone.org/commands/rclone_mount/), [Apache OpenDAL](https://github.com/apache/opendal) | Per-process namespaces, mount adapters and backend access libraries address different layers. A range read API alone supplies no snapshot or rename guarantee. |
| Expose backend limitations honestly | [Mountpoint for S3 semantics](https://github.com/awslabs/mountpoint-s3/blob/main/doc/SEMANTICS.md) | Rename support depends on storage class and operation. Reject unsupported atomicity instead of silently using copy plus delete. |
| Branch and query structured data | [Dolt](https://github.com/dolthub/dolt), [lakeFS](https://github.com/treeverse/lakeFS) | Dolt exposes SQL plus versioning; lakeFS versions object-store datasets. Git-style branches do not imply native Git objects or `git clone` support. |
| Query live resources | [osquery](https://github.com/osquery/osquery), [ROAPI](https://github.com/roapi/roapi) | A table can represent processes or remote data. An exported SQLite image freezes observations that may have different ages. Label sample times, missing rows and consistency. |
| Plug in SQLite storage or tables | [SQLite VFS](https://www.sqlite.org/vfs.html), [virtual tables](https://sqlite.org/vtab.html), [LiteVFS](https://github.com/superfly/litevfs) | A VFS supplies file operations; a virtual table supplies rows and query constraints. Both require client support. A portable `.sqlite` image with ordinary tables works without those plugins. |
| Transfer logical SQLite edits | [SQLite sessions](https://sqlite.org/sessionintro.html), [PostgreSQL updatable views](https://www.postgresql.org/docs/current/sql-createview.html) | Session capture needs suitable tables, explicit keys and instrumentation on the writing connection. An arbitrary external editor does not automatically provide a changeset. Compare retained base and edited copy, or qualify a tracking mechanism. Restrict updates to declared operations. |

## 3. Research that changes the design

| Work | Finding to apply | Ozma experiment |
|---|---|---|
| [Foster et al., Combinators for bidirectional tree transformations](https://doi.org/10.1145/1232420.1232424) | A view needs rules for translating an edited view back into a source with hidden information. | Saving an unchanged view should leave the source unchanged. After an accepted edit, projecting again should show the requested result under declared normalization. |
| [Bohannon, Pierce & Vaughan, Relational Lenses, PODS 2006](https://www.cis.upenn.edu/~bcpierce/papers/dblenses-pods.pdf) | Selection, projection and join need explicit update policies, dependencies and sometimes defaults. | A user deleting a row from a device/location join might mean unlink, remove device, or delete location. Permit only an explicitly defined interpretation. |
| [Horn, Perera & Cheney, Incremental Relational Lenses, 2018](https://doi.org/10.1145/3236769) | Translate changes to a view using deltas rather than reconstructing the entire source. | Compare incremental application with full reconstruction for the same base, including hidden fields and concurrent updates. |
| [Maddox et al., Decibel, VLDB 2016](https://www.vldb.org/pvldb/vol9/p624-maddox.pdf) | Evaluates physical representations of branched relational data with different version and query costs. | Measure branch creation, single-version scans, cross-version diffs and storage growth separately. |
| [Differential Dataflow, CIDR 2013](https://www.microsoft.com/en-us/research/publication/differential-dataflow/) and [DBSP](https://arxiv.org/abs/2203.16684) | Maintain results under additions and removals, including iterative computations. | Incrementally maintain dependency, test and impact views. Compare against a rebuild at a known input frontier after every change sequence. |
| [Gjengset et al., Noria, OSDI 2018](https://www.usenix.org/conference/osdi18/presentation/gjengset) | Partially materialized dataflow can reconstruct missing state on demand. | Cache popular derived tables or ranges, with explicit refill and eviction. Logical query results still need a consistent physical layout before serving SQLite pages. |

### Why SQLite page generation is a separate problem

I created two in-memory SQLite 3.45.1 databases with 4,096-byte pages and `readings(id INTEGER PRIMARY KEY, body BLOB)`. I inserted IDs 0–999 in opposite orders, with `bytes([id % 256]) * 100` for each body. Ordered SQL results were identical. Serialized sizes were **122,880 and 212,992 bytes** (30 vs 52 pages). This one example demonstrates layout dependence, not a general compression ratio.

Consequences for the [current projections](../python/ozma_sdk/ozmafs_views.py):

1. Record **logical point**, **projection recipe** and **physical image identity** independently. Cache SQLite ranges by image identity and offset. Mixing pages from two images with equivalent rows can break traversal. See the [SQLite format](https://sqlite.org/fileformat.html) and [DBSTAT](https://www.sqlite.org/dbstat.html).
2. Let SQLite build a consistent image first. Serve immutable chunks from that image. Use [immutable mode](https://sqlite.org/uri.html) only while the exact bytes are guaranteed stable. A moving alias should resolve to a new image for new handles.
3. Keep writable databases on private storage with correct [locking and journaling](https://www.sqlite.org/howtocorrupt.html). [WAL](https://www.sqlite.org/wal.html) has shared-memory and sidecar requirements. Copying only a live main file can omit committed data. Use a consistent backup or export.
4. Build exports from authorized rows in a fresh database. Deleted content can remain in [unused space](https://www.sqlite.org/lang_vacuum.html). Similarly, a Git export must consider historical blobs and refs reachable by the recipient. Checking the latest visible file list is insufficient.

## 4. What to prototype next

Use one small non-code dataset: `devices(id, name, location_id, limit)` and `locations(id, name)` with shared locations, a hidden calibration field and a uniqueness constraint. Let an ordinary editor modify `devices/42.json`, a SQLite client update `devices.limit`, and a Git client commit to a private clone. All three start at the same recorded source point.

| Order | Deliverable | Acceptance test |
|---|---|---|
| 1 | A manifest for each representation: authorized source points and coverage, schema/recipe revision, exposed identities, artifact ID, freshness, edit capabilities and omission policy. | Compare values by stable ID across all views. A rename preserves identity. A hidden calibration value never appears in exported history or pages. |
| 2 | Kart-style private database checkout; derive proposals by comparing keyed rows to the retained base. No arbitrary SQL replay. | Updating one limit preserves calibration and unrelated devices. Reject schema changes, key substitutions and ambiguous joined-row deletions. An unchanged save creates no domain change. |
| 3 | DataKit-style session boundary for file, SQLite and Git imports; explicit validate/publish/discard. | Independent fields can be combined under policy. Conflicting limits yield alternatives. A stale publisher cannot replace a newer state. Duplicate submissions do not apply twice. |
| 4 | Incremental Git mirror with explicit mapping from domain transitions to commits. Distinguish native Git preservation from synthetic history. | Re-export unchanged input without history churn. Test filtered-out changes, merge parents, ref-only movement and incremental/full equivalence. |
| 5 | Immutable SQLite image reuse with measured range caching. | Run integrity checks and representative queries through stock clients. Compare time to first query, bytes read, peak memory and rebuild cost. Keep an old handle open while a new image publishes. |

**Decision rule:** choose stock-client compatibility when portability matters, a query service when the query must be live, and a qualified working copy when edits must return to the source. Use ChangeIR to link transitions and evidence across these paths. A mirror can lag even when the authoritative write has committed; disclose that state separately.
