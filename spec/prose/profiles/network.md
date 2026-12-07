# Draft profile: network topology and policy

Network is an optional profile of the [infrastructure graph](infrastructure.md). It uses the
[transport graph](transport-graph.md) for carriage and adds interface
attachments, forwarding domains, scoped traffic selectors, transforms,
enforcement and reachability. Data and management paths are separate. The
absence of an explicit OS interface does not imply absence of an underlying
connector, and a link or address does not grant access.

## Claims and constraints

A network selector applies at the boundary where its protocol is present.
For [carrier-independent mappings](transport-graph.md#carrier-independent-interfaces),
an ingress TCP address identifies a TCP endpoint; it does not identify the
service principal or establish that any intermediate hop uses IP.

Name the selector's scope, direction, endpoints, protocol revision and
connection or packet state when applicable. A plan must preserve pinned
positions, ordered rules, default actions, and where transforms occur. If the
effective policy depends on a protocol predicate the interpreter does not
understand, keep it opaque and return a residual rather than broadening it.

Keep configured, operational, measured and proposed policy distinct.
Evaluate traffic findings (`permitted`, `denied`, `indeterminate`) against
the requirement's polarity and evidence scope. A qualifying denial may
satisfy isolation or violate reachability. Missing or stale evidence gives
an unknown outcome. A failing probe at one endpoint does not establish
isolation for an entire selector; absence claims need defined coverage.

## Changes coordinated with infrastructure

Reference the same intent revision, resolution and application record for
network-only and mixed deployments. Identify who owns each changed binding or
rule. Modeling a Kubernetes controller, external workspace or physical switch
does not grant a second writer. Read-only projections can assess effective
policy without creating an application receipt.

Coordinate network updates with compute or endpoint changes through explicit
dependencies and effect gates. If policy requires isolation through cutover,
do not approve a plan with a forbidden intermediate exposure. If changing
the management path, preserve the required reachability or establish a
qualified recovery method before proceeding. Changing an attachment preserves
the original intent and history, but invalidates present claims that relied
on evidence scoped to the old attachment.

The [`cutover` fixture](../../../conformance/golden/core-joins-draft.json)
uses synthetic intermediate states and rejects a candidate with unsafe
transition behavior. It does not qualify real device rule lowering, provider
policy APIs or a live cutover.
