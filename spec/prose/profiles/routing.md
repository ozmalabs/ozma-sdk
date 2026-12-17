# Draft profile: intent-driven signal routing

See [Fabric fulfillment and assurance](../core/fabric-assurance.md) for
end-to-end assurance, resource admission and execution-time enforcement.

This optional profile specializes the [reference core](../core/reference.md)
for signal routes. It does not require every implementation to be a media router
or change any existing session encoding. The requirements in this profile apply
to implementations that claim it. The [local lighting profile](local-lighting.md)
shares the intent and evidence model but does not use the media pipeline model.
Links and transitions reuse the [transport graph](transport-graph.md).

## Graph roles

- A device or service is a scoped graph resource. A named port belongs to a
  resource in that scope. A physical connector can expose several ports;
  physical placement or a connector match alone does not establish data flow.
- A link describes an available or observed directed carriage relationship
  between endpoints for a specified transport profile. It does not itself
  authorize use. Conversions and bridging are explicit operations with
  input/output semantics and limits, not automatic consequences of adjacency.
- A pipeline is a candidate or realized sequence of links and operations. It
  is not the identity of the intent, port or device. Changes in bindings or
  link facts can produce a new pipeline without changing the requested outcome.

## Requirements and policy

Express which streams are required or optional, the endpoints or selectors,
and hard constraints on media, formats, quantitative limits and authority.
Units, direction and measurement scope must be explicit. A planning result
distinguishes admissible candidates from unmet requirements and insufficient
evidence. A candidate must not be presented as meeting a hard bound whose
qualification is missing. A plan may contain an explicitly pending check;
admission still depends on the required evidence and owner policy.

Compose hard requirements conjunctively where they apply to the same effect.
If constraints conflict, report the conflict rather than weakening either
one. Partial fulfillment is allowed only where the intent and applicable
policy allow it; omission of an optional stream is not satisfaction of a
required stream. Reconsider alternatives on relevant changes, subject to
validity, permissions, enforced apertures and uncertain-effect constraints.

Priorities, route costs, tie-breaks, preset names, warm-path strategy and the
ranking of otherwise admissible candidates are replaceable policies. An
implementation must be deterministic under its declared policy and inputs;
different policies need not choose the same pipeline. An unsupported critical
intent extension cannot become an unconstrained choice. The session protocol
continues to define negotiation and encoding at its own boundary.

## Formats, providers and activation

Each hop must accept the format presented at its input and offer a compatible
format at its output. If formats differ, identify the qualified conversion and
its effect on the constrained streams. Preserve which properties are advertised,
selected, and effective. Predictions of bandwidth, latency or capacity are
not measurements of the active pipeline. Durations and rates must name their
measurement boundaries and units; compare timestamps only within a clock
domain or through an explicit time mapping with uncertainty.

Data carriage and the ability to configure that carriage are separate. A
candidate can require an authorized control path to each configurable hop;
establish its reachability before relying on it and preserve required recovery
paths through cutover. An observation-only provider cannot fulfill a write.
Provider selection, process lifecycle, warm-up and retry algorithms may differ;
identify supported operations and revision, required grants, and the evidence
each operation can actually return. A prepared or reserved pipeline is not
necessarily admitted or active. Never infer activation from preparation alone.

## First use, repeat use and change

Apply [do not repeat settled work](../core/reference.md#do-not-repeat-settled-work).
For “show this camera here”, distinguish four cases:

| Available knowledge | Next step | Unnecessary work |
|---|---|---|
| First use, acceptable baseline and safe rejection | Request playback with the baseline as the candidate; validate at the owner | Enumerate every supported format before trying one |
| Reopen after success, same relevant conditions | Propose the effective setting that worked, subject to current intent | Repeat the successful search or start with a worse generic default |
| Already playing, continuing intent satisfied | Keep the route; attach a view if needed and permitted | Restart, reserve twice or interrupt another viewer |
| Decoder changes, selected format definitely refused | Use the returned constraint to reconsider the affected hop and dependent choices | Discard unrelated knowledge or retry the same rejected candidate in a loop |

Distinguish a required profile baseline from a likely preference. Prior success
means the requested result was observed at the relevant boundary, not merely
that setup returned success. Scope remembered choices to relevant identities,
content, policy and operating conditions. Reuse across unrelated revisions;
do not transfer a private choice across principals or rely on a recycled address.
If a refusal concerns access, do not probe formats to circumvent it. If the
reply is lost, reconcile with the owner. Existing plan approval, freshness,
lease and protocol requirements still apply. A candidate hint cannot renew them.

## Evidence and switches

Keep source, subject/binding, observation time, coverage and freshness
distinct from the provenance label. `commanded` records dispatch, not observed
effect. A stale measurement is still historically a measurement; its age
changes what it can establish today. An authorized user report can be relevant
without a universal ordering over reports, probes and assertions. Refresh
intervals, retry budgets and evidence ranking are policy unless a requirement
pins them. Do not change the meaning of existing provenance tags on the wire.

Read capability, write capability and feedback availability are independent.
A switch may be report-only, command-only or manual. Establish active state
from appropriate evidence, not from a sent command. Preserve an unresolved
state when feedback is missing. Going to another path after an uncertain
effect requires reconciliation or an operation safe across the possible states;
a relative action such as toggle is not automatically safe to repeat.

## Compatibility and evidence

The runtime's existing Python `Intent`, `InfoQuality` and pipeline APIs retain
their serialization and policy defaults. A compatibility projection must
carry only the evidence that exists; numeric policy weights do not establish
freshness or verification. The portable profile does not prescribe a Python
plugin ABI or extend the existing wire messages. The local lighting vectors
exercise shared setup, evidence and retry boundaries; they do not qualify a
media router or physical switch.
