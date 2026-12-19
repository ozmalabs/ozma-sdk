# Admissibility · draft core

An intent identifies an outcome. A transition describes what can contribute to
it. Admissibility answers **what can this participant propose next, why, and
what would change the answer?** Apply the same rules during authoring, planning,
interaction and verification. A widget and an agent may present different
choices to different actors. Neither owns the rules.

## Obligations of a transition provider

1. Bind each task to a scoped operation and revision. Declare its required
   facts, maintained conditions, intended contribution, allowed effects,
   evidence of completion, invalidation conditions and available recovery.
   Specify what must remain unchanged on refusal. A transport cannot weaken
   those requirements. Inferred rules require owner review before use.
2. Use facts rather than prescribing an implementation sequence. Multiple
   producers may offer the same contribution. When history itself matters,
   require a correlated event, such as confirmation of this exact proposed
   binding. A call on a different resource cannot establish that history.
3. The host MUST apply [Control](control.md) before projection. Include only
   facts, tasks, identifiers, reasons and alternatives the recipient may see.
   Withheld information MUST NOT be recoverable from counts, error text or
   alternatives. Omit hidden operations; for a visible requirement whose
   evidence may not be disclosed, expose no more than the normal unknown
   result. Never remove a mandatory guard to conceal it.
4. Keep local edits, observations, decisions and effects distinct. A proposed
   contribution cannot satisfy another guard. Recheck authorization, validity,
   resource bounds and unaltered intent at admission and dispatch. A changed
   constraint during execution requires the provider's stop, fence or recovery
   policy. Admissibility alone never issues a claim or a lease.
5. Preserve attempt history through replanning, including after a restart.
   Reconcile an unknown result before attempting another producer. A receipt
   can establish acceptance; only correlated effect evidence establishes the
   outcome. Reassess affected facts on expiry, withdrawal or incarnation change.
   One-shot intents MUST NOT be replayed to restore lost evidence.

## Executable subset: positive requirements over one visible snapshot

The [portable Rust evaluator](../../../rust/ozma-interaction/src/admissibility.rs)
accepts `org.ozma.admissibility/1` and emits `org.ozma.resolution/1`. The
[camera example](../../../conformance/golden/admissibility-camera.json) is a
complete initial projection. From the repository root:

```sh
cargo run --locked --quiet --manifest-path rust/ozma-interaction/Cargo.toml --example admissibility < conformance/golden/admissibility-camera.json
cargo test --locked --manifest-path rust/ozma-interaction/Cargo.toml --test admissibility
```

`context` binds actor, scope, subject, incarnation, immutable intent revision,
occurrence and graph snapshot. The host must bind `subject` to the exact
resources and proposal and change the context when a binding changes. Project
each fact as `{id, context, source, observed_ms, expires_ms, evidence}` after
source validation and applying independent freshness limits. The time window
is `[observed_ms, expires_ms)` on one trusted clock. Evidence is `verified`,
`absent`, `denied` or `unknown`. Only fresh verified facts satisfy a guard.
The evaluator ignores foreign contexts, rejects duplicate visible facts and
does not authenticate sources. Never accept facts supplied by a proposing model.

Rules are conjunctions of named `requires` for one `proposes` fact. The
host supplies already composed, policy-complete rules. Alternatives are separate
tasks. Denial blocks that branch. `attempted` lists contributions already
attempted for this occurrence, across all alternative producers. It is durable
host input, independent of evidence expiry. If an attempted contribution lacks
current verification, `reconcile` blocks repetition. Represent additional
history constraints as explicit externally established positive facts, never
as assumptions from missing history.

Resolution traverses unmet requirements backwards once per fact, returning
all immediately supported tasks in ID order, without simulating their results.
Residuals name unmet facts across alternatives; they are not a checklist that
must all be cleared. `valid_until_ms` is the earliest expiry among that step's
direct requirements; null means no direct deadline was supplied. Re-evaluate
on every snapshot change. `satisfied` describes current evidence for the goal.
`dispatch_authorized` is always false. `unreachable` separately computes the
forward closure of supplied external fact names for authoring. It detects
unproductive cycles; it cannot prove feasibility or termination.

The subset has no executor, authenticated history store, general negation,
automatic compensation, policy engine or continuous invariant monitor. Hosts
must withhold unsupported transitions. The limits are 256 rules, 32 guards per
rule, 1,024 facts and 1,024 attempted contributions. IDs are 1–256 printable
non-space ASCII bytes. Times are integers from zero through 2^53−1.

## Example trace

Selection changes a draft. With probe permission, inspect the sink. A compatible
sink permits asking for confirmation. Only current confirmation, compatibility,
selection, grant, capacity and preservation of input ownership together permit
proposing activation. Once attempted, unavailable acceptance evidence calls for
reconciliation. After acceptance, observe the render. A sink restart invalidates
the previous observation even if the display name is unchanged.
