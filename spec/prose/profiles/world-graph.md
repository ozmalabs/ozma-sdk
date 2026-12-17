# World Graph and interactive workspaces — draft 1

**Status:** proposed semantic profile. The terms MUST, SHOULD and MAY apply
to a claimed implementation. Record names describe logical contracts, not new
wire identifiers. [Delivery and evidence](../../../docs/world-workspace-plan.md)
track schemas, ports, providers and independent qualification.

## One subject, many ways to encounter it

A person can inspect a server from a shell, a schematic, a physical room twin
or a fictional workshop. An agent can point at its memory allocation and the
operator can continue the conversation on a phone. Switching views MUST NOT
change the subject, start another agent, allocate the memory or replay input.

The **World Graph** is a scoped join of authoritative sources. It is not a
new owner of their data. A **Presentation World** is a realization of an
authorized slice of that graph. It can reproduce physical geometry, explain
functional relationships, invent a metaphor or mix all three in one view.
Neither requires a global database, a full scene download or a game engine.

This profile carries forward Ozma's Infrastructure IR and Physical IR proposals
(`docs/infrastructure-graph-ir-proposal.md` and `docs/physical-ir.md` in the
runtime repository). Use the [core reference](../core/reference.md) for scope,
intent, evidence, apertures and residuals. Reuse device, storage, resource,
application and project graph identities. The existing [Physical Scene IR](../../schemas/display/physical-scene-v1.schema.json)
describes a display viewport, not a building or an inventory. [Spatial sampling](spatial-presentation.md)
consumes resolved geometry, not the authority to place or operate equipment.

## What a representation must preserve

A claim of adequacy MUST name the work, recipients, conditions and time at
which it matters. Include any valued experience, causal path, prevention or
recovery guarantee. Showing a simulation of a live feed is not equivalent to
receiving that feed, even if all displayed pixels agree. An illustrated room
may itself be the requested experience. A transcript can preserve the facts
while losing that experience. Report equivalence by obligation.

For a finite decision brief, group admitted histories by what the recipient
can actually distinguish in time. For **each whole group** there MUST be at
least one action acceptable in every history in it, and a proposed decision
MUST belong to that intersection. Otherwise obtain another distinction, find
an acceptable alternative or report the unresolved decision. A revision hash
can detect change without explaining what changed. Preserve a path to required
detail or disclose the loss. A decision-sufficient projection does not relax
native round-trip, evidence, access or retention obligations.

Qualify separately whether the work reaches its recipient (**adequacy**),
which expenditures contribute to it (**well-formedness**) and whether another
admissible arrangement serves it at lower cost (**comparative efficiency**).
Reopen the brief when a recipient, alternative or commitment was omitted.
These are review questions, not mandatory per-frame metadata. See the
[Graphic Equalisation review](../../../docs/world-workspace-ge-review.md).

## 1. World records

| Record | Minimum meaning |
|---|---|
| Entity | Stable authority scope and ID, type and revision. Bind the current provider and incarnation separately when relevant. A new physical device in the same slot is not the old device. |
| Relation | Identity, typed directed endpoints, validity interval and supporting claim. Examples: part of, on top of, mounted in, connected via port, represents, provides, leased by, executing on, affects. State which edges admit inverse traversal or composition. |
| Claim | Subject and property or relation, typed value and units, source and revision, basis, timestamps, validity, coverage, uncertainty and disclosure scope. Derived claims cite inputs and method. Unknown fields are not zero. |
| Geometry | Optional asset or bounded primitives, named frame, transform revision, units, axes, handedness, time, tolerance and coverage. A location may be only a named room or a relation. |
| Capability | Reference to a scoped operation, installed binding where known, requirements, constraints and evidence of current availability. Discovery, authority and admission are separate. |
| Scenario | ID, base revision vector, explicit assumptions, proposed changes, model/version, results and residuals. Branches are isolated overlays, not writes to the live graph. |
| View binding | Presentation instance and generation, referenced source identities/revisions, role, local representation, supported inputs, fidelity, fallback and losses. Many bindings may refer to one subject. |

An offline spare, tool, cable, printed document or empty slot needs no endpoint,
power, network address, sensor or geometry. A port is scoped to its owning
object. Keep containment, location, connectivity, resource supply, dependency
and ownership distinct. Containment cannot cycle; signal networks may. Being
near a connector does not prove a connection, compatibility, free capacity or
permission. An alias or same-looking model cannot silently merge identities.

Example traversal: physical host → GPU → inference pool → active lease → agent
attempt → SDK task → affected display. The reverse view can explain what a
display depends on. A worktree is not a project, an avatar is not a worker,
and a visible workstation is not an extra copy of the host's resources.

### Knowledge and time

Keep **observed**, **asserted** and **inferred** evidence distinct from
**desired** state, **planned** steps and **simulated** results. **Effective**
state is a named assessment (e.g. kernel-managed, installed or allocatable);
**presented** state belongs to a view. These are orthogonal, not an enum in
which one value overwrites the others. Retain observation, ingestion and
effective times; snapshots pin what was knowable at decision time. Record
uncertainty, contradictions, expiry, unsupported assumptions and missing data.
Do not let last arrival win across unrelated sources. Lack of visibility is
not proof of absence.

Select an aperture by question, scope, time, consequence and resource budget.
Apply access restrictions before traversal, inference, caching, asset fetch and
rendering. Do not disclose hidden subjects through counts, geometry, shadows,
audio, transcripts, thumbnails or dependency explanations. On revocation retire
bindings and clear restricted caches and pending frames, not just the top view.
On delta gaps, rebind from an authorized snapshot before enabling effects.

### Geometry and fidelity

Load only the grain needed: label → class icon → generic shape → measured bounds
→ product asset → component assembly or scan. Behavioural calibration, visual
detail, identity certainty, spatial accuracy and operational freshness are
independent axes. A realistic CAD asset cannot establish the installed revision.
Reconcile moving frames at an explicit time. Missing or conflicting transforms
leave spatial queries unresolved; never substitute identity. Do not infer
real-world coordinates from a fictional layout. Reference large fields, tiles
and time series by version and coverage instead of expanding every sample.

Interop candidates, not claimed adapters: OpenUSD variants and glTF for assets;
IFC and STEP for buildings and assemblies; URDF/SDF for articulation and
simulation; Brick, Haystack, WoT, AAS, DTDL and NGSI-LD for equipment and
context; NetBox for ports and racks; Home Assistant registries for devices and
entities; OpenStreetMap for geography; OpenXR for presentation and interaction.
Preserve external IDs, native revisions, coordinate conventions, source rights
and design-versus-as-built evidence. Qualify import and export separately,
including opaque data and refusal of unrepresentable required semantics.

## 2. From hypothetical change to verified outcome

1. Inspect a pinned current view. Fork alternative scenarios from the same
   base. A simulated installation, route, lighting change or workload consumes
   no real allocation and cannot produce a real execution receipt.
2. Compare assumptions, time horizon, consequences, uncertainty, required
   hardware, capacity, dependencies, cost and rollback. Distinguish a predicted
   physical effect from animation. A scenario may mix real observations with
   fictional entities only when each origin remains identifiable.
3. Promote a selected **intent**, never simulated facts, as a new proposal.
   Recheck changed identities, constraints and observations. Show conflicts;
   require fresh confirmation for changed targets, arguments or revisions.
4. Resolve through [Control](../core/control.md), [scoped access](../core/scoped-access.md)
   and [resource leases](../core/resource-lease.md). A provider may offer a
   software route, physical actuator, human work order or refusal. Recheck
   grants, fencing and availability at execution. Changing KVM focus changes
   routing only; it never moves permanently wired USB connections.
5. Record dispatch, receipt and observed result separately. Reconcile a lost
   reply with the effect owner before retry. A human marking a step done is an
   assertion, not hardware discovery. A released lease does not prove memory
   reclaimed. On failure retain the original evidence and any partial effects.

**Queen reference case.** The operator reports 64 GiB installed and a separate
16 GiB spare on top of the server. Linux reports about 62.72 GiB managed at the
sample time. Do not infer slot count, module type, compatibility, pose or current
free memory. Compare installation, moving builds and adding a node. The first
branch predicts 80 GiB nominal only if compatible; it cannot promise 80 GiB
allocatable. Verify population rules and speed implications, drain/checkpoint,
release and reconcile leases, schedule physical work, rediscover components and
capacity, verify health, then reacquire leases. On a failed trial restore the
previous configuration where feasible. A drag of the spare is only a preview.

**Desk and home cases.** A modeled monitor can display the actual authorized
session. Inspect its cable endpoints, negotiated mode, bandwidth and alternatives
without acquiring input. A virtual switch may propose a real light change;
moving a lamp may instead update documented location or simulate illumination.
Picking a speaker can target a media intent. Distinguish each action explicitly,
including simulation versus operation in speech and plain text, not colour alone.

## 3. Interactive workspaces and embodied agents

Beauty, play and familiarity can do work **before the first interaction**.
A striking view can invite someone to approach, explore, learn or show another
person. A plain view that serves an experienced operator equally fast can lose
that invitation. Where attraction is the purpose, include people who have not
yet chosen to use the application. Timing only those who started excludes the
very difference at issue. Enjoyment can also be the desired outcome itself.

Resolve [application tasks](application-interaction.md) and [interface intent](interface-intent.md)
per viewer. A presentation package declares selectors, mappings of entities,
relations and events to actors, locations, objects, cues and actions, required
semantics, resource needs and fallback. Mappings are declarative proposals;
no authority comes from a theme. The same task can be a work order in a game,
a typed reference in a terminal, a node in a diagram or a spoken question.

**Composition test: a playable process manager.** Follow the [no-pair rule](../core/reference.md#composition-without-pairwise-integration).
The provider describes identified members, groups, measurements, lifecycle
and scoped actions. The arena independently realizes members as actors, groups
as rooms, measurements as visual cues and actions as interactions. Neither
declares the other. Selecting the arena must suffice. A process becomes an actor, its
host a room, memory use a size cue, CPU use a movement cue and sleep a pose.
Inspect, reprioritize and stop bind to the same operations as the list view.
The creative work is choosing the metaphor and its expression. The package
need not enumerate OS processes, implement signals or patch the renderer.
The provider need not know that an arena exists.

Only an explicitly bound operator action can request a process effect. Ambient
collisions, autonomous combat and despawning are local play. Bind to the host
and process incarnation, never a reusable PID alone. A stopped animation is
not evidence of process exit. Show refusal or pending status in the same view.

| State owner | Examples | Continuity rule |
|---|---|---|
| Application/provider | Worker identity, conversation, task, process, evidence, actual location | Retained independent of rendering. Pausing or unloading the room does not pause workers. |
| Shared interaction | Referent, pointing, meeting participants, handoff proposal | Bind at gesture time to exact scope, object, incarnation and revision. Other clients receive equivalent named references. |
| Viewer | Camera, fictional rooms, avatar position, expression, panel layout, voice, local draft | Local unless explicitly shared. Moving a character cannot advance a task. Shared gameplay effects require declared application operations. |

Dialogue, speech, gestures, notifications and text share a conversation and
effect owner. An agent may initiate contact, point, invite another participant
or explain a blocker using scoped evidence. Bind “this” to a unique authorized
referent or ask for clarification. Proximity is neither consent nor evidence
of attention. Preserve captions, non-spatial access and direct navigation to
urgent decisions. Avatar creation never starts another model or worker.

**Grammar stress test:** render the same event trace as a plain log, rich
terminal, illustrated comic panels and an inhabited workshop. Inspired by
[Comic Chat](https://grail.cs.washington.edu/wp-content/uploads/2015/08/comics.pdf),
derive balloons, panels, poses, gestures and expressions from actors and events.
Mark inferred tone as decoration; preserve speaker identity, exact searchable
text, order, mandatory warnings and guards. No modification of a legacy source
or participation by other viewers in this grammar is required. A happy actor
is not a test receipt. An uncertain legacy interpretation falls back to the
original terminal, not invented controls.

### Nested presentations

A world may contain a terminal showing that same world graph; the terminal may
open another view. Bind each surface to the same **session**, not a new worker
or captured copy of its parent pixels. Use a per-view lineage of session, view
and representation references. Permit a different representation of the same
subject. Detect repeated render dependencies and bound depth, pixel area,
memory, active audio and update rates. Replace a cycle or exhausted budget with
a named link, inert preview or explicit refusal. Never recursively capture the
parent, duplicate subscriptions without bounds or forward input in a loop.

Resolve focus to one leaf per input event. Transform pointer coordinates at
the presented frame revision. On stale geometry, detach or focus transfer,
cancel held input and require fresh activation. Keep observation, resize,
input, clipboard and actuation grants distinct at every boundary. Switching
views preserves valid drafts, selection, reading anchors and pending review;
invalidate consent on changed scope. A view never broadens its parent's grants.

### Locality and fallback

Use [terminal composition](terminal.md) and [presentation timing](terminal-resize.md)
for legacy and native regions. Simulate and animate locally between revisioned
updates. Cache authorized assets by digest. Resolve down from detailed 3D to
stylized 3D, isometric, illustrated, rich text, plain text or voice as device,
accessibility, leases and preferences require. The ordering is illustrative.
Keep independent operations available and report specific losses. A constrained
client need not load 3D assets. A fallback is equivalent only for the obligations
it demonstrably preserves.
