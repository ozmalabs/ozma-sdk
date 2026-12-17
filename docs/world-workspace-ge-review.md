# What work does the workshop do?

Graphic Equalisation review of SDK `6df0197` and Workshop `a82d615`, using
Graphic Equalisation `feb5da4`, Paper 01, **Well-formedness**, and Paper 12,
**How to Be Well-Formed**, especially its working sheet and finite decision
test. See `papers/formal/12_how_to_be_well_formed.tex` in that repository.

**Finding:** keep the shared subject and separate presentations. Change the
acceptance test. Matching IDs, event order and receipts establishes continuity,
but cannot establish that the arrangement does the work someone values.
Conversely, a more detailed graph can make that work harder. The first two
findings below occur in the same prototype.

## What the pilot actually distinguishes

| Finding and evidence | Consequence and repair | What would reverse the judgement? |
|---|---|---|
| **Too little:** give the first demo task two alternative summaries, 320 `x` characters followed by `advisory` or `mandatory`. Select it and `ask explain`. Both replies contain the identical prefix. [Projection and answer](../examples/workshop/session.js) discard the suffix before the viewer can request it. | The revision changes, but the operator cannot recover the distinction from the answer. For a brief requiring the classification, mark incomplete scope, offer authorized full detail or withhold the classification. Test both CLI and room. | A short label is adequate for navigation alone. A separately verified classification could also answer this question without transmitting the full text. |
| **Too much:** confirm a local review of demo task 1, append a distinct unrelated task, change the snapshot digest, call `replace`, reselect task 1 and confirm again. Observed stale selection and **two** local receipts. The key is task ID plus whole-board revision. | Correct for review of an entire snapshot. For one review per unchanged task obligation it spends operator attention and records the same work twice. Keep the board revision for provenance. Have the owner determine review scope, dependencies, incarnation and operation identity; revalidate before reuse. | If the added task changes a dependency, policy or the requested scope, reconfirmation can be necessary. If independence is unknown, retain conservative invalidation. Never deduplicate solely by task ID or displayed text. |
| **Silent failure risk:** the demo says “No external dispatch.” A local receipt is accurate for recording a request. It cannot demonstrate that a reviewer received it. | For a handoff brief, disconnect the recipient after local acceptance. Require a visible pending or failed state until independently reconciled. For a completed review, require the review result too. | For a private rehearsal, recording locally may be the entire work. Contacting the real reviewer would be a failure. |

The first two are reproduced observations, not measured production harms. The
third is a proposed failure injection. The pilot deliberately has no dispatch.

## Whose question is being answered?

“Install 16 GiB” already selects a means. Ask instead: **can Queen finish the
build by the deadline while keeping the media service available and preserving
the operator's maintenance window?** Confirm those commitments with their
owners. If the purpose is learning the upgrade procedure, a faster remote
build cannot substitute for the exercise. Record the changed brief explicitly.

For Paper 12's finite brief `(F,H,A,D,Q,C)`, take the operator, build user and
media viewer as affected frames F. The following histories H and acceptable
subsets D of actions A are illustrative stipulations, not telemetry. Assume a
deadline rules out waiting and only the listed options meet all commitments.

| History, same spare visible | Acceptable actions |
|---|---|
| Local headroom and a permitted remote slot | bounded local build, remote build |
| Local pressure and a permitted remote slot | remote build, scheduled upgrade |
| Local headroom, remote prohibited | bounded local build, scheduled upgrade |

Every pair overlaps. **All three together have no common action.** A picture
of the spare, however precise, fails this decision. For this table one question
Q suffices: is a permitted remote slot available? Yes admits remote in both
remaining cases; no admits bounded local in the third. Stop there for
feasibility. For economy, compare the cost C of that query, another headroom
check, transfer, delay, downtime and displaced work by payer and horizon.
If a reversible bounded run meets every commitment in every case, no query is
needed to establish feasibility. A real decision still needs current admission.

Discovering a fourth case (no headroom, remote prohibited) or a viewer relying
on uninterrupted playback **changes the brief**. Recompute the table; a more
accurate slot reading cannot repair an omitted obligation. Do not add “ask” or
“defer” as universally acceptable terminal outcomes to make the test pass.

## What earns its keep?

Paper 01 distinguishes writes, retention, repeated search and writes that land
where they cannot do the intended work. Charge these to the relevant frame.
For example, a retained last-good scene can prevent a blank frame. Its memory
is not waste merely because no interruption occurred. Challenge the arrangement
with removal **and** replacement, including dependencies acquired since launch.

| Provision | Path to value and comparison | Check at the receiver |
|---|---|---|
| Terminal frame latch | Delayed redraw → retained scene → reader keeps place. Compare immediate paint and bounded hold on the same trace. Count interrupted updates *before* correction. | Fewer lost reading anchors without concealing a new warning or accepting stale input. Zero blank frames alone could mean a frozen screen. |
| Spare and resource reserve | Idle capacity may protect recovery. Replay a pressure burst with the reserve, without it and with checkpoint/migration instead. | Recovery deadline, interrupted media and displaced builds. No lease denials alone cannot distinguish no pressure from successful prevention. |
| Embodied agent | Pointing may help a newcomer find the right component. Compare with a labelled list and a static annotated schematic, keeping evidence constant. | Wrong targets, time and explanation accuracy. If inhabiting the room is itself wanted, ask about that separately. Equal speed does not refute enjoyment; enjoyment cannot prove execution. |
| Live board | The [browser](../examples/workshop/app.js) polls every second; the [server](../examples/workshop/server.js) reloads a supplied snapshot on requests. Compare unchanged, burst and disconnected periods against version checks plus recovery snapshots. | Count reads, bytes, searches, client wakeups and missed changes per viewer. Retain polling if alternatives lose required freshness or cost more to maintain. |
| Shared rendering | Reuse a scene where grants permit, then compare text-only, room-only and simultaneous use under the same lease budget. | Check the combined arrangement still leaves headroom for interaction and recovery. Individually useful views can jointly break the service. |

These paths are hypotheses. For each trial record the baseline including doing
nothing, rival explanation, conditions, transition and ongoing cost, result and
what would reverse the choice. Prefer a direct user observation over a proxy
when the experience is the point. Stop measuring when another observation
cannot justify its burden and no independent obligation requires it.
