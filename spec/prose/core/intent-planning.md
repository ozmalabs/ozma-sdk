# Draft core: intent planning as a graph service

Planning is a graph-discoverable service. A local rule engine, a domain-specific
planner, or a remote inference-assisted planner can serve the same role when
its declared capabilities satisfy the request. A planner is not required on
every node, and a direct binding need not invoke a planner when its operation
and target are already resolved.

## Discovery and selection

Publish the planner's scoped identity, instance binding, and pinned [service
contract](service-contract.md). Declare the intent and fulfillment profile
revisions it understands, the plan representations it can return, and the
required inputs, permissions, and resource or latency bounds. A tenant or
mesh can pin a planner or choose dynamically among eligible planners based on
the task, available capacity, locality, disclosure policy, and timing. A
planner that cannot interpret a mandatory constraint is ineligible; a larger
model or a remote service is not an automatic fallback.

The [planner offer](../../schemas/core/planner-offer-v1.schema.json) is the
first encoded discovery record. Resolve each outcome name to the exact profile
and revision using the declared vocabulary in the offer's discovery scope;
ambiguous or unknown names cannot satisfy a mandatory profile. The same
vocabulary is used by fulfillment declarations. The pinned service operation
supplies request and result representations and declared input requirements;
its deployment binding supplies the implementation, supported profile or
representation details not declared by the operation, and resource limits.
Effective permissions and disclosure limits come from Control at selection
and dispatch. `timeout` is a proposal time bound in seconds (default 2), not
a grant or capacity claim. If a mandatory fact cannot be resolved, the offer
is ineligible for that request. Schema validation checks advertisement shape.
See the [discovery vectors](../../../conformance/golden/fulfillment-discovery.json).

The selection mechanism must be usable without a planner: match declared
capabilities and applicable policy first. A planner may delegate a subproblem
to another qualified planner under the same scope and budget. Bound recursive
delegation and detect cycles; planners cannot enlarge the scope they received.

## Request and result

Use [admissibility](admissibility.md) to derive possible next steps from the
same conditions that constrain planning. Keep predicted contributions separate
from observed facts when evaluating later steps.

| Boundary | Meaning |
|---|---|
| Planning request | A scoped intent revision and occurrence, authorized graph projection or snapshot reference, mandatory constraints and preferences, candidate or evidence references where applicable, and time and resource budget. |
| Plan proposal | The intended contribution of each step, selected or required bindings and pinned operation revisions, dependencies, estimated transition costs, expected evidence, alternatives, and unresolved conditions. Preserve the facts and policy revisions used to make the proposal. |
| Other outcomes | No eligible plan within the inspected scope, a need for clarification, missing or stale evidence, unsupported semantics, or planner failure. These are distinct from an executor rejecting or failing a dispatched operation. |

Planning reads and disclosures are subject to [Control](control.md). Send
only the projection the planner may see; using a remote planner can itself
be a disclosure. A plan is a proposal, not a grant, an execution request,
or evidence of fulfillment. Independently validate that it preserves the
original intent; revalidate relevant facts, authority, transition costs and
timing at admission and dispatch. A proposed question can request attention,
but asking or answering it does not by itself grant all subsequent effects.

## Replanning and qualification

A new planner can propose a route for the same intent occurrence when a
binding becomes unavailable or its proposal expires. Carry forward admitted
choices, completed steps, outstanding requests and uncertain outcomes.
Reconcile uncertain effects before replacing them. A planner switch does
not restart the intent clock, repeat side effects or extend authorization.
Changes to the goal itself follow [active intent revision](temporal-intent.md#revising-an-active-intent).

First qualify a deterministic local planner and a second registered planner
against the same typed live-view, movie and power intents. Verify that the
interpreter and executors need no changes to select another planner. Include
an unavailable planner, a denied remote projection, a stale proposal and a
proposal that changes the subject. This draft does not define a planner wire
encoding for request or proposal exchange. The voice terminal supports
configurable local planner offers, in-process operation bindings, and an
experimental deployment-bound HTTP adapter. It sends an occurrence, typed
intent and eligible declaration projection; it accepts the same occurrence,
an ordered list of `[id, revision]` bindings and bounded `valid_for` seconds.
Use HTTPS or loopback HTTP and an explicit provider disclosure allowlist.
This adapter is not a standardized mesh planner transport or authentication
protocol.
