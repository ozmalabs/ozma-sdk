# Draft profile: infrastructure self-description

Infrastructure is the common graph applied to resources, connectivity,
placement and storage. Every mesh claiming Ozma infrastructure describes its
own identity, peer bindings, storage or replication roles, and service
placement in this graph. A projection must state its coverage; temporary
absence from the projection does not prove that a peer, replica or service
has been removed. Limited implementations may expose only the facts available
within their aperture and identify the rest as unknown or withheld.

An address, host name, process ID, volume path or remote controller handle is
a binding or a locator, not the durable identity of a resource. A redeployment
may replace an incarnation without changing what the mesh intended to run.
Evidence for an old incarnation remains historical unless a rule explicitly
allows its use for another assessment. Topology and resource containment
do not establish reachability, ownership or trusted authority.

## Plans, ownership and assurance

Record whether a binding is native, delegated to an external owner or
observation-only. A delegated plan names the external control boundary and
its guarantees. An intent can be resolved to native or delegated bindings
without changing its requirements. A writer must be authorized for the
specific binding; if ownership or effect after a failure is unknown, a
standby binding is not automatically safe to activate. Preserve the intent,
resolution, admitted revision and scoped application record across handoffs.

Record desired placement, approved change, dispatch, external reconciliation,
and observed state separately. A claim that every required replica is live
needs evidence that covers those replicas and current incarnations. A provider
accepting a change does not establish its present effect. Costs, topology
preferences and selection between admissible owners are replaceable policies;
durable identity and enforced ownership stay requirements.

[Network](network.md) is the infrastructure subset for forwarding and policy;
across infrastructure domains use the [transport graph](transport-graph.md)
for carriage and qualified mappings. The synthetic cutover case in the
[join vectors](../../../conformance/golden/core-joins-draft.json) exercises
admission for a delegated candidate after the native binding is unavailable.
It does not qualify mesh bootstrap, replication, provider reconciliation or
failure recovery.
