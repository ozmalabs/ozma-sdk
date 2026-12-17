# Interface intent and framework translation — draft 1

Proposed SDK profile, 2026-12-17. MUST, SHOULD and MAY specify obligations for
implementations claiming this profile. The record names below describe a logical
model; wire schemas and qualification are [delivery work](../../../docs/interface-intent-plan.md).

## 1. Scope and compatibility

An application owns meaning, state transitions and operational obligations.
A host advertises capabilities. A theme supplies an interaction grammar: ways
to arrange, navigate, operate and perceive content. The resolver chooses a
mapping. The effect owner still validates every invocation.

Use [Application and Interaction IR](application-interaction.md) unchanged.
An `InterfaceIntent` is a revision-bound companion to those records, upstream
of disposable presentation hints. It MUST NOT introduce tasks, grants or
alternate state owners. A task reference resolves through its application to
the exact contract, revision and operation. An entity reference retains its
type, authority scope and stable identity across output, selection and input.
Labels and row positions are never identities. Selection is not activation.

Base applications without this profile retain their existing semantics.
Packages depending on mandatory rules MUST require a profile-aware admission
path before exposing affected interactions. Do not ship obligations as optional
hints to an unaware host. Where packaging cannot enforce this, refuse that
deployment. Existing [required semantics](app-authoring.md), task guards and
host restrictions apply conjunctively. A theme cannot weaken any of them.

## 2. Intent records

Each document identifies the profile revision, document ID and revision, exact
application ID and revision, and pinned predicate vocabulary. IDs are unique
within each collection; references are typed, case-sensitive and resolved
offline. Reject duplicates, dangling references and ambiguous bindings.

| Collection | Meaning and required information |
|---|---|
| Content | ID, typed slot or entity reference, semantic role and relationships. Distinguish unknown, unavailable and known values. Importance may vary by state. Declare visibility, silence, acknowledgement and interruption independently; reference [attention policy](../core/attention.md) for audience, urgency and escalation. |
| Controls | ID, task or local transition, typed arguments, activation semantics and feedback. Distinguish discrete, momentary, latching, absolute and relative inputs. Specify units, range, precision, cadence, cancellation and feedback deadline where relevant. A continuous value does not imply continuous dispatch. |
| Tasks and phases | Reference existing tasks; describe choice, sequencing, concurrent work, interruption and resumption using observable preconditions and completion events. Identify active mode, intended target, frequency and primary, supporting or ambient role. A missing reply leaves the outcome unknown. |
| Groups | ID and member references. Groups may overlap but containment MUST be acyclic. Affinity, same surface, simultaneous perception, adjacency, separation, mirroring and writer exclusivity are distinct rules. A shared display need not have any writer. |
| Rules | ID, subject references, scope (instance, audience, mode and phase as applicable), strength, activation condition and predicate expression. An omitted condition means always active. Record a reason for operator-facing residuals. |

Conditions use side-effect-free typed comparisons against a revisioned snapshot,
never executable source strings. Expressions combine versioned predicates with
nonempty `all` and `any`. A leaf evaluates to satisfied, violated or unknown.
For `all`, violation wins; for `any`, satisfaction wins; otherwise propagate
unknown if present. Missing, stale or unassessed evidence is unknown. Only a
known false condition makes a rule inactive. An unknown condition requires the
rule to hold conservatively or the affected mapping to be withheld.

* `must`: every active mandatory rule MUST be satisfied. No score offsets it.
* `should`: rank eligible plans and report omitted preferences.
* `may`: permitted option, no ranking bonus and no grant.

Unrecognized strength, condition syntax or incompatible profile revision
prevents admission of the affected scope. An unknown predicate cannot satisfy
a required branch; a separately proven alternative can satisfy `any`.
If scope or dependencies cannot be bounded, withhold the whole composition.

## 3. Minimum predicate semantics

| Predicate family | What a witness must establish |
|---|---|
| Perceptible together | All specified information is available concurrently to the intended audience in the required modalities, without a view change. Same surface additionally requires one surface identity. Neither proves physical adjacency. |
| Reachable | From every declared start state in the active mode, an enabled path reaches the control within the action bound. Count navigation and mode changes, excluding activation. Zero means immediately operable. Never count an unauthorized shortcut. |
| Placement | Adjacency names the coordinate space, unit and maximum gap; separation names the forbidden pairing or minimum distance. Missing geometry is unknown. An indivisible group cannot be split across surfaces. |
| Multiplicity | Count visible copies and active writers separately in the named scope. Enforce lower and upper bounds including during handoff. If the minimum cannot hold, suspend the affected operation. |
| Guard | Require the declared sequence, including any hold duration or distinct confirmation event. Bind consent to instance, principal, task, target, normalized arguments and relevant revision. A generic confirmation cannot substitute for a mandated physical gesture. |
| Feedback | Identify the source of confirmed state, units, allowed error, timing bound and clock basis. Local preview is not confirmation. A one-shot value is not a continuous feedback channel. |
| Modality | Assignment requires a named channel; equivalence permits one complete alternative; redundancy requires all named representations; complementarity joins distinct contributions by scope, correlation and time window. Reject ambiguous joins. Redundant output never multiplies invocations. |

For example, while playing, Stop **must** be reachable in zero navigation
actions and its target **must** be perceptible. A transport group **should**
stay on one surface. A second display **may** mirror status. A handheld Stop
control with unambiguous target feedback can pass even if transport is split.
A hidden menu fails reachability. A piped CLI may still report status without
claiming an always-available Stop control.

## 4. Resolution and changes

1. Bind the [live instance](application-identity.md), audience, current grants,
   state revision and mode. Filter disclosure and permitted operations first.
2. Snapshot host generation, topology, surface trust and availability, input
   and feedback capabilities, accessibility requirements and resource limits.
   Record theme, policy and user preference revisions. Claims need evidence
   applicable to this mode; device type alone is insufficient.
3. Generate candidates from defaults, theme grammar, hints and declared
   alternatives. Check hard requirements on the **realized** interaction,
   including navigation, focus order and accessible alternatives. A proposed
   placement is not proof that a renderer delivered it.
4. Rank eligible candidates by policy, including effort, preference, resource
   budget and disruption to existing controls. Record the policy and stable
   tie-break. Importance is not layout order. Prefer emphasis over relocation
   during active work. No particular solver is required.
5. Emit native Ozma Widget IR for graphical controls, or explicit terminal,
   command, speech or physical bindings. For a local web target the application
   core runs in WASM. A browser bridge is a separate execution claim.

Re-evaluate on relevant state, mode, authority, audience, device or profile
changes. Invalidate unsafe bindings immediately. Stage replacements against a
fresh snapshot; commit only if its generations still match. Retire old writer
bindings before enabling successors. Preserve valid drafts, focus, selection
and gestures only while identity, disclosure and meaning remain valid. Cancel
remapped gestures, discard stale deltas and require release before rearming
held inputs. Never transfer confirmation to a new target. Rendering, reflow,
reconnect and resnapshot MUST NOT dispatch or replay effects. Recheck authority,
guards and binding generation at dispatch. Reconcile uncertain outcomes with
the owner using the operation's recovery contract.

## 5. Framework translation

Apply [composition without pairwise integration](../core/reference.md#composition-without-pairwise-integration).
Import describes the source in shared terms; export realizes those terms for
its target. An HTML importer must not acquire a Qt branch when a Qt exporter
arrives. Test an unseen composition and report losses against the obligations.

Declare import and export support separately per adapter version, dialect,
feature and execution mode. Static versus generated source, runtime mutability
and effect ownership are independent. A static form can submit a real request.
An animated view can be read-only. CLI grammars and terminal models are valid
sources as well as targets.

1. **Capture.** Retain original artifacts with [source records](../../schemas/display/source-v1.schema.json),
   digest, resources and source locators. Parse inertly with bounded resources;
   never execute imported code, construct live widgets or fetch external
   dependencies during capture. A runtime snapshot names an instance,
   generation and revision, not an original source archive.
2. **Interpret.** Map declared types, relationships, validation, bindings and
   actions to existing contracts. Each assertion records source locator,
   revision, adapter and basis: declared, deterministically derived (name the
   rule), observed, inferred or unknown. Review adds reviewer, scope and
   evidence without erasing origin. Invalidate reviewed sidecars on binding
   mismatch. Geometry suggests affinity, not mandatory grouping. OCR, event
   names and accessibility roles alone cannot establish an executable task,
   prove a guard or grant authority.
3. **Bind per subtree.** `standalone` requires executable equivalents for all
   required behavior without the original UI runtime; list remaining service
   dependencies. `live` keeps the original runtime authoritative and sends
   validated interactions back to it. `snapshot` is read-only. Mixed surfaces
   MUST identify one owner per effect and isolate opaque or embedded regions.
   An unbound callback remains unresolved, never a successful no-op.
4. **Synchronize live views.** Pair a snapshot with a revision boundary. Scope
   [patches](../../schemas/display/remote-ui-ir-v2.schema.json) to the binding
   generation; apply only against the expected base, atomically. Drop known
   duplicates. On gaps, conflicting repeats, remounts, ambiguous ID reuse or
   revocation, suspend affected actions and reacquire authorized state. Treat
   DOM mutations as invalidations; also handle property, focus and route changes.
   If no consistent boundary exists, withhold interactive equivalence.
5. **Export.** Map from intent and resolved bindings to the original or another
   supported dialect. Preserve opaque extensions where safe. Unchanged exact
   export returns the archived bytes. Edited export MUST reflect the edits;
   refuse conflicting opaque regions rather than returning stale originals.
   An unsupported required behavior blocks an equivalent export. A separately
   labelled inert preview may still be produced.

## 6. Evidence and evolution

Apply [core well-formedness](../core/reference.md#well-formedness-across-profiles)
per obligation in each translation direction. Compare what the recipient can
distinguish and do in time, including accessible alternatives. A collapsed
warning must remain discoverable before the decision; an unreachable source
field is insufficient. Preserve the experience or mechanism when requested.
Test both an unrelated layout change that should retain a draft and a changed
target that must invalidate consent. Record losses separately from native
round-trip results. Do not infer user preference from speed or click counts.

Each resolution records input identities and revisions, active rules, chosen
bindings and generations, witnesses per predicate and alternative, preference
tradeoffs, affected scopes and residuals. Distinguish `admitted`, `partial`
(only independent admitted scopes usable) and `refused`. Distinguish a proven
conflict from missing evidence, unsupported features and a search budget
exhausted. Redact restricted identities, values and alternatives. An independent
reader must be able to check the claim against authorized evidence without
rerunning the optimizer.

Associate a [translation report](../../schemas/display/report-v1.schema.json)
with each direction. Separately assess bytes, structure, meaning, behavior,
state, timing, accessibility, visuals, authority and runtime independence.
For each record the tested scope, evidence, losses and verdict (preserved,
adapted, unsupported, unassessed or inapplicable with reason). A successful
parse, screenshot or archive round trip proves none of the other dimensions.

Contract IR round trips MUST retain IDs, conditions, strengths, alternatives,
units, ownership, provenance and unknown extensions. Preserve unknown records
opaquely for forwarding or explicitly refuse; forwarding is not admission.
Changed meaning requires a new predicate revision. Test old→new→old and
new→old→new, including a reader that cannot enforce a mandatory rule. Compare
observable state, events, refusals and effect counts, not widget identity.
