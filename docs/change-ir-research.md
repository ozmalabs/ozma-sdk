# What ChangeIR should support

Design research · 2026-12-20 · **Proposal, not a revision of the contract**

**Placement:** ChangeIR is shared by OzmaFS and OzmaDS and applies across domain boundaries. The [cross-domain interpretation](../spec/prose/profiles/change-ir.md#cross-domain-interpretation-design-direction) distinguishes changes to resources, relationships, authority and observations. This report concentrates on the retained-history and collaboration capabilities of that wider model.

**Decision:** Keep [ChangeIR](../spec/prose/profiles/change-ir.md) small enough for an offline reader to reconstruct a scoped history. Add separately negotiated capabilities for proposals, change operations, live conflict reporting, validation and publication. A read-only importer should never need a transaction coordinator. A publisher needs stronger guarantees than a reader.

The first practical target is three independent Ozagia sessions editing one Rust workspace, running private candidates, detecting contention during editing and publishing through one authority. The second is an independent Rust reader of the SDK vectors. Test the design on a non-code dataset before freezing portable write semantics.

## Three experiments that change the design

These are small, reproducible counterexamples, not performance measurements. Run in disposable directories. The Git probes used Git 2.43.0 and the SDK Python draft (`PYTHONPATH=python`); the Rust probe used `cargo test --offline --lib` on a dependency-free crate.

| Local probe | Observed | Required distinction |
|---|---|---|
| Create a commit, capture A, `git update-ref refs/heads/alias HEAD`, capture B, delete the alias, capture C. | A and B had identical commits and native objects, different refs. A and C were identical. | A snapshot records current pointers. It cannot answer whether a branch was created and deleted. Record ref transitions separately when promised. A writer that must detect A→B→A needs a generation, not value equality alone. |
| In an empty repository run `git symbolic-ref refs/remotes/demo/HEAD refs/remotes/demo/unborn`. Capture, restore, then query `git symbolic-ref refs/remotes/demo/HEAD` in both repositories. | The source returned the target. The restored repository returned exit 128. The draft's self-comparison succeeded: `for-each-ref` had omitted the dangling symbolic ref on input. | State the exact coverage of “lossless”. Independent inventories and known exclusions belong in qualification. A self-round-trip cannot demonstrate complete capture. |
| Start with `#[test] fn budget() { assert!(2 + 2 + 2 <= 8); }`. A, B and C each change a different `2` to `3`. Run all eight subsets. | Base, three singles and three pairs passed. Only ABC failed (`cargo` exit 101). | Disjoint writes and pairwise green tests do not certify a complete candidate. Validate the exact state proposed for publication. |

The Git point is especially relevant to the current [`capture` and `restore`](../python/ozma_sdk/change_ir_git.py) implementation: the draft already limits its claim to enumerated refs. Do not expand it to “all repository state” on the strength of `git fsck` or re-export equality. The probe does not establish that Git generally loses dangling refs.

## Evidence from existing systems

| Primary source | Mechanism worth adopting | Implication for ChangeIR |
|---|---|---|
| [Git bundle](https://git-scm.com/docs/git-bundle), [bundle format](https://git-scm.com/docs/gitformat-bundle), [worktree](https://git-scm.com/docs/git-worktree) | Reachability, incremental prerequisites, separate worktree state. | Distinguish complete closure, incremental transfer, shallow boundary and dirty workspace. Declare what is included. Preserve native bytes independently of projected files. |
| [Git update-ref](https://git-scm.com/docs/git-update-ref), [merge-tree](https://git-scm.com/docs/git-merge-tree), [rerere](https://git-scm.com/docs/git-rerere) | Expected old values, merges without touching a working tree, reuse of recorded conflict resolutions. Git warns that concurrent readers may see a subset of a multi-ref update. | Expose simulation, conditional publication and resolution suggestions separately. Declare atomic visibility scope. Revalidate reused decisions. |
| [Jujutsu glossary](https://github.com/jj-vcs/jj/blob/main/docs/glossary.md), [first-class conflicts](https://github.com/jj-vcs/jj/blob/main/docs/conflicts.md) | Logical change identity survives rewritten commit versions. Conflicts can be stored as logical alternatives. | Keep a stable proposal ID, immutable candidate versions and exact parent edges. Preserve competing alternatives, including deletion, without writing conflict markers into canonical files. |
| [Pijul patch theory](https://pijul.org/manual/theory.html), [SQLite session extension](https://www.sqlite.org/sessionintro.html), [RFC 6902](https://www.rfc-editor.org/rfc/rfc6902) | Independent patches can commute under defined semantics. SQLite distinguishes richer changesets from smaller patchsets with weaker conflict handling. JSON Patch includes ordered operations and tests. | Specify preconditions, affected entities, ordering, retained old values and inverse availability per dialect. A snapshot diff alone cannot recover intent. |
| [Kubernetes Server-Side Apply](https://kubernetes.io/docs/reference/using-api/server-side-apply/), [LSP workspace edits](https://github.com/microsoft/language-server-protocol/blob/gh-pages/_specifications/lsp/3.17/types/workspaceEdit.md) | Field managers express responsibility. Editors vary in support for versioned changes, resource operations and failure handling. | Reserve exact fields or subtrees early, distinguish responsibility from authority, and negotiate whether the client can apply the entire edit. |
| [Brun et al., IEEE TSE 2013](https://homes.cs.washington.edu/~mernst/pubs/vc-conflicts-tse2013-abstract.html) | In nine systems, collaboration problems included build and test failures beyond textual overlap. Crystal evaluated combinations speculatively. | Predict conflicts cheaply, then test concrete combined proposals before publication. Report the failing combination and new diagnostic relative to the base. |
| [GitLab merge trains](https://docs.gitlab.com/ci/pipelines/merge_trains/), [GitHub merge queues](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue) | Test a candidate in the context of earlier changes; rebuild affected combinations when a predecessor drops out. | Identify each speculative result by the exact base and ordered inputs. Cancel or supersede invalidated results. Preserve useful independent runs. |
| [PostgreSQL isolation](https://www.postgresql.org/docs/current/transaction-iso.html), [Bailis et al., invariant confluence](https://arxiv.org/abs/1402.2237), [Automerge conflicts](https://automerge.org/docs/reference/documents/conflicts/) | Predicate reads reveal dependencies on absent data. Coordination needs depend on invariants and merge semantics. A convergent visible value may coexist with other values. | Model negative reads and invariants. Allow automatic convergence only for qualified operations. A deterministic winner cannot by itself certify correctness. |
| [Apache Iceberg specification](https://iceberg.apache.org/spec/#optimistic-concurrency), [etcd API guarantees](https://etcd.io/docs/v3.6/learning/api_guarantees/) | Immutable snapshots plus conditional metadata swap. Watch delivery may lag; history may be compacted. | Run candidates outside the lock, check the expected point at commit, distinguish notification from publication and require a resnapshot on gaps. |
| [W3C PROV-DM](https://www.w3.org/TR/prov-dm/), [SLSA build provenance](https://slsa.dev/spec/v1.2/build-provenance), [Bazel remote execution API](https://github.com/bazelbuild/remote-apis/blob/main/build/bazel/remote/execution/v2/remote_execution.proto) | Separate entities, activities and agents; bind outputs to inputs, commands and build environments. | Store evidence as a separately scoped record. A result has a subject, producer, validation recipe and resolved inputs. Never transport credentials or assume a claimed actor is authenticated. |
| [Linux FUSE I/O modes](https://docs.kernel.org/filesystems/fuse/fuse-io.html) | Cached writes may be flushed later; writeback caching assumes changes go through the filesystem. | Pin open handles. Preserve private dirty buffers. Explicitly qualify writable views; closing a file cannot mean “publish this program”. |

## A minimal portable model

Keep `org.ozma.change-ir/1` readable as currently written. The draft uses closed field sets; use new, independently versioned companion records or an explicitly negotiated successor. Do not inject fields into old documents. The names below are conceptual, not registered IDs.

| Record | Minimum semantics | Owner |
|---|---|---|
| History | Scoped immutable change ID, ordered parents, exact resulting point and mapping revision. Multiple roots, merges and distinct changes with equal results are valid. | ChangeIR core, present today |
| Resource binding | Issuer, scope, generation, native resource identity, point kind, comparator, retention and disclosure limits. | Reuse OzmaDS ResourceRef, Point and Fabric relationship |
| Coverage | Selection, observation boundary, complete/partial/unknown, omissions, prerequisites and closure evidence. Partial history uses explicit frontier IDs. | ChangeIR mapping + OzmaDS coverage |
| Proposal | Stable work ID, immutable proposal revision, author or delegated actor reference, base vector, operation sequence, read/write claims, intent/test references and expected effects. | ChangeIR collaboration profile |
| Candidate | Exact result point or point vector, ordered proposal versions, parent head, mapping and merge-policy revision. | ChangeIR integration profile |
| Conflict / resolution | Inputs, affected scope, alternatives, class, observed or predicted evidence, selected action, responsible actor and superseding candidate. | ChangeIR collaboration profile |
| Validation | Candidate identity, validator and policy revision, test selection and coverage, toolchain, inputs, outputs, pass/fail/inconclusive, expiry and provenance. | Referenced evidence via OzmaDS |
| Head transition | Named selector, old/new points, prior/new generation or sequence, causation and request reference. A branch create, deletion or reset is meaningful even without a new commit. | Provider-qualified publication profile |
| Request and receipt | Request ID bound to subject, scope, operation and semantic payload. Outcome, resulting point, durability, replay horizon and lookup authority. | Reuse OzmaDS mutation semantics and [Git graph](../spec/contracts/git-graph-draft-1.json) where applicable |

Keep four kinds of ordering distinct: **ancestry** (parents), **rewrite lineage** (supersedes, splits, combines, reverts), **dependencies** (uses or requires), and **publication order** (a scoped sequence). Ancestry must be acyclic; program dependencies may be cyclic. Rebase produces a new immutable version of a proposal. Cherry-pick records derivation, never invented ancestry. A revert creates a new change. Restoring state cannot undo an externally delivered effect.

Keep storage flexible. A native commit may have a trusted patch, only a resulting tree, or both. A provider may keep snapshots, deltas, shared immutable objects or packs. Require exact reconstruction at promised points, with bounded traversal and an explicit error on missing inputs. Support streaming manifests and incremental exchange with verified prerequisites before lifting the current small in-memory limits. A point is not a promise to retain its bytes: active sessions, evidence and open files need declared retention or an explicit expiration outcome.

## Live collaboration: detect early, decide precisely

**Rule for Ozagia:** the first authorized publisher whose tested result still matches the expected head may advance it. Declaration priority only determines who should address an overlap first. Claiming a token does not grant publication priority. A slow or abandoned session should not block unrelated changes.

1. **Open** a private workspace at an immutable point vector. Pin relevant contracts, manifests, configuration, toolchain and tests. If a coherent cut across repositories is unavailable, say so. Capture a baseline failure set for comparison.
2. **Announce intent** as early as possible: read, write, create, delete, move or reserve, with entity/field/range/namespace scope. Distinguish declared, observed and inferred accesses. Include predicates such as “no export named X exists”, negative lookups, feature guards and build-script inputs. A blind write or unknown read set requires conservative validation.
3. **Observe** changes with sequence numbers, generation, bounded leases and cancellation. Stream `overlap`, `withdrawn`, `head-advanced`, `validation-stale` and `gap` conditions through OzmaDS observation. UI hints may coalesce. A missed notification cannot authorize publication. Hide project membership, claim details and competing actor identities unless permitted.
4. **Resolve during work.** Offer targeted choices: yield a field, transfer responsibility with consent, share an identical edit, split a proposal, retarget after an explicit move, refresh from head or request a decision. Keep unaffected work running. Record competing values and the resolution against exact inputs. A stale decision expires when either proposal changes. Default to no overwrite.
5. **Speculate** on the smallest relevant combinations. Use strongly connected components for impacted program dependencies. For three workers, test each session, likely overlapping pairs and the current combined candidate. At larger scale prioritize direct conflicts, shared requirements and ordered publication prefixes; bound CPU, memory, queue time and disclosure. Avoid exponential all-subset testing. A failure in `ABC` with all pairs green is a three-way conflict.
6. **Validate the actual candidate.** Reuse evidence only for identical or explicitly proven equivalent inputs, including validator version, test policy, manifest, feature set, generated code, target, toolchain and relevant environment. A successful compile is weaker than passing tests; neither proves full semantic correctness. A test changed alongside the implementation needs independent policy review.
7. **Publish conditionally** at the authoritative binding. Recheck the expected head, generation or fencing token, authorization, evidence validity and all relevant preconditions at the commit boundary. A stale writer must replan and revalidate; cap retries and provide a fair queue to avoid starvation. Multiple roots require a declared atomicity domain or separate receipts and partial outcomes. Never hold the shared lock while building.
8. **Recover** by request identity. If a reply is lost after mutation, inspect the receipt before retrying. Exact retry returns the recorded disposition only within the promised retention horizon. Reusing an ID for changed content conflicts. Unknown remains unknown until reconciled. A graph commit followed by failed file projection is a committed graph with a stale view, not a failed graph commit.

### Conflict policy by example

| Example | Earliest useful signal | Permitted automatic response |
|---|---|---|
| Identical rename of the same entity | Proposal comparison | Coalesce only if scope, expected value and effects agree; preserve both attributions. |
| Rename vs edit of a function body | Structural entity and binding evidence | Retarget only with an explicit identity mapping and successful reference validation. |
| Two new exports with the same name | Namespace predicate | Report before either commit. Offer a rename. |
| Independent edits change an aggregate budget | Shared invariant / combined test | Keep individual candidates; reject invalid combination. |
| One worker deletes the test another relies on | Validation dependency | Invalidate prior evidence and require policy review. |
| Offline writer returns after lease expiry | Generation or authorization check | Keep a private proposal; reacquire admission and revalidate. |
| Old mounted file remains open through head movement | Pinned handle | Keep old bytes until release or declared loss of retention. Open a new view for the new point. |

For offline work, use CRDTs only where the declared merge preserves the required invariants. Comments and independent annotations are plausible pilots. Numeric resource limits, unique names and publication authority require a constraint-aware policy, reservations or coordination. Convergence and admission are different questions.

## Where the current pilot stops

- [`change_ir.py`](../python/ozma_sdk/change_ir.py) verifies a complete DAG and agreement with an embedded mapping. `scope` alone is an exporter label. No receiver should infer issuer, trust, durability or session authority from it. There is no incremental frontier, stable proposal ID or transition log.
- [`change_ir_git.py`](../python/ozma_sdk/change_ir_git.py) preserves native object bodies. It traverses each object with Git subprocesses, re-encodes bodies and assumes quiescent trusted input. Replace per-object calls with bounded batch streaming, add an independent ref inventory and test missing objects, symbolic refs, gitlinks, detached HEAD, partial clones and source mutation during capture. Git snapshot reconstruction and Git branch publication need separate tests.
- Ozagia `program_graph/live.py` records local PID-based declarations; `sessions.py` replays typed token changes and retries publication; `storage.py` writes the graph before the source. This proves local behavior. The 100 ms watcher is a sampled view with no durable cursor. `preview_together` is pairwise. The manual edit path bypasses the live board. Session validation caches a candidate plus callback identity; a callback identity cannot identify a reproducible toolchain. These are priorities before distributed use.
- The [FUSE example](../examples/code-graph/README.md) is read-only. For future write support, capture editor saves (temporary file, rename, truncate, fsync) in private overlays, validate putback against a known base, and require explicit publication. Never infer project-wide atomicity from one file operation.

## Suggested delivery and exit tests

Align with the [OzmaDS roadmap](ozmads-roadmap.md) D1–D13 and E1/E4/E6/E7. Do not make optional collaboration a prerequisite for reading a snapshot.

| Order | Bounded deliverable | Acceptance |
|---|---|---|
| 1 | Coverage and identity vectors (E1) | Detect dangling-ref omission or declare incomplete coverage. Show alias create/delete without new commits, a moved head returning to the old ID, and distinction between scoped identical bytes. |
| 2 | Proposal and candidate vocabulary (E6) | Two revisions of one proposal, ordered merge, split, cherry-pick and compensating revert round-trip without invented parent edges. Independent Python/Rust readers agree on rejection cases. |
| 3 | Live coordination traces (D8/E6) | Two writers yield one contested entity before compilation, both keep independent edits. Reject stale ownership transfer. Test process death, gap/resync, stale generation and hidden peer. |
| 4 | Combined execution and evidence (D10/E6) | All eight Rust subsets above; a changed toolchain, dependency, test or policy invalidates old evidence. A superseded combination cannot publish. |
| 5 | Conditional publication and recovery (D4/E7) | Two publishers race; only one expected head succeeds. Inject a lost reply, expired receipt, writer restart and failed projection. Check disposition and reopen from another client. |
| 6 | Bounded exchange and mounts (E1/E4) | Incremental import equals full capture; refuse a missing prerequisite. Two simultaneous mounts retain different bytes under head movement. Verify byte, memory and cancellation limits. |
| 7 | Portability gate (D11–D13) | Demonstrate a non-code use, e.g. an OzmaOS settings change with one uniqueness predicate and one compensating update. Release only qualified tuples, with compatibility and negative vectors. |

Measure claim-to-warning latency, time to a verified combined result, false alarms, escaped conflicts, wasted speculative CPU, retries per publication, starvation, event gaps, export bytes per changed object, peak memory and restore fidelity. Report distributions by workload. No latency or scalability target follows from these sources alone.
