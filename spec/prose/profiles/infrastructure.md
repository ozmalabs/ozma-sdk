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

## Workload and storage migration

A migration request identifies a scoped workload or storage resource, its
current incarnation and placement generation, an allowed destination or
placement constraint, and what must survive the move. State the maximum
service interruption and permissible data loss where relevant. The logical
service's admission record names the observer, start and end events (for
example last successful source request to first successful destination request),
time basis and uncertainty. Measure loss against an acknowledged-write watermark
or named consistency point. Distinguish estimates from enforceable bounds;
decline mandatory bounds that cannot be supported under Fabric assumptions.
The logical
service name can survive a move even if the process, host, storage attachment
and network path all change. A name resolving at the destination proves
neither state continuity nor that clients can use the service there.

Native and delegated providers advertise what they can transfer:

| Resource | Example fulfillment | What the caller must be able to distinguish |
|---|---|---|
| Container or batch workload | Restart from a pinned image and volume, resume a checkpoint, or drain and reschedule work | Configuration, completed work, in-flight jobs and duplicate external effects |
| VM | Cold relocation or live transfer of memory, CPU/device state and storage bindings | Reboot versus resume; unsupported devices, lost connections and measured pause |
| Application | Start a compatible instance and rebind services, or hand off a session at an application checkpoint | Persistent settings, open session state and outstanding operation receipts; destination grants are evaluated afresh |
| Storage alone or with compute | Replicate a volume or revision, reconcile outstanding writes and switch attachments | A usable replica versus the authoritative writable copy; verified revision or write watermark |

Before execution, identify dependent compute, storage, services and devices;
verify destination compatibility, authority, capacity and transfer budget.
Record the chosen mode and residuals. A restart is ineligible when the caller
requires live session continuity. Read-only copying may proceed while the
source serves traffic if policy permits it. Copy completion does not transfer
portable-app receipt lookup authority. Distinguish restart with persistent
settings from resume with receipt continuity. Admit the latter only with an
authorized way to resolve outstanding source-instance receipts, including
after a lost reply; otherwise decline that mode. Reevaluate destination grants
independently under the [portable-app contract](portable-app-runtime.md).
Copy completion also does not transfer
ownership. For coupled resources, establish a consistent checkpoint or record
how application recovery will reconcile their state.

Expose a stable migration ID for request replay, inspection and cancellation.
Report preparation, state transfer, cutover, destination verification and
source retirement separately. At cutover, bind the new placement to the
expected generation. For exclusive writers, obtain evidence that the storage
or effect boundary rejects writes from the previous generation before enabling
destination writes. A drain alone cannot establish this. If ownership cannot
be verified, suspend destination activation. Use the [management contract](../../contracts/generation-management-draft-1.json)
to replay mutations or inspect their outcomes. Route clients according to their session contract.
Verify service readiness and the required continuity before retiring resources.

**Acceptance case:** move a VM whose writable volume is exposed over NVMe/TCP.
The destination can stage a replica, but cannot activate its writer until it
has the required write watermark and exclusive authority. If the cutover reply
is lost, inspect the ownership generation using the same migration ID. If it
cannot be established, suspend activation rather than starting both VMs. A
pre-cutover cancellation can discard owned staging resources and leave the
source serving. After destination writes begin, moving back requires a new
handoff of the current state; booting the stale source is not rollback.
See [managed storage attachments](object-storage.md#managed-exports-and-attachments)
and the [Fabric assurance contract](../core/fabric-assurance.md) for binding
lifecycles and admission constraints. This profile does not require a specific
hypervisor, orchestrator, checkpoint format or transfer protocol.
