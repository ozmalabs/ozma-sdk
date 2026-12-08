# Draft profile: bidirectional MQTT lighting mapping

An ordinary assigned mesh peer can import a light report or a request, export
a light report or receipt, or deliver an admitted command to an MQTT actuator.
The resource owner decides whether and how to actuate. This draft specializes
the [local lighting profile](local-lighting.md) and [common model](../core/reference.md)
for one power interface on one scoped target and incarnation. It follows
Ozma's `docs/mqtt-io.md` and the direct-light example in
`docs/infrastructure-graph-ir-proposal.md`: a direct action does not wait for
the broker; a later qualified report may be projected independently.

## Binding and activation

The [v1 schema](../../contracts/mqtt-lighting-v1.schema.json) defines the
mapping and wire payloads. The mapping key is `(mesh, mappingId, revision)`;
its immutable revision binds a broker reference, account scope, tenant, bridge
peer and its MQTT publisher scope, resource owner, exact graph subject and
incarnation, interface, and each binding's role, topic, endpoint scope and
payload schema. `schemaVersion` selects the contract; it is distinct from the
mapping revision and MQTT version. Topic
strings, discovery, MQTT client IDs and packet IDs cannot establish graph or
publisher identity. Target resolution and endpoint scope assignments come from
trusted configuration; payload fields cannot add authority. A mapping change
requires revalidation and activation of a new revision; unknown versions and
stale target incarnations fail closed. Resolve credentials out of band.

| Binding role | Direction | Only permitted meaning | Wire schema definition |
| --- | --- | --- | --- |
| `request-in` | MQTT → Ozma | Propose `set-power(on: bool)` to the owner | `command` |
| `report-in` | MQTT → Ozma | Attribute a report about `power.on` to the assigned observer | `report` |
| `ack-in` | MQTT → Ozma | Record the assigned actuator's acknowledgement of a specific outbound attempt | `ack` |
| `command-out` | Ozma → MQTT | Deliver the exact owner-admitted absolute operation | `command` |
| `state-out` | Ozma → MQTT | Publish only `on` from a fresh qualified **mesh-local** observation | `state` |
| `receipt-out` | Ozma → MQTT | Publish the opaque attempt ID and its allowed delivery stage | `receipt` |

Activate only the intersection of profile support, assignment, broker ACLs,
bridge grants and current owner policy. Endpoint scope is a publisher scope for
ingress and an authorized audience for egress. Ingress attribution must come
from an external check such as broker-enforced exclusive publisher scope for
the topic; an ordinary MQTT subscription does not identify the publisher. For
`report-in`, the binding also pins the reporter's stream epoch; transport
reconnection does not change it. Publish/subscribe ACLs must be exclusive at
the trust boundary for roles that rely on publisher or audience isolation.
Check lease/assignment, scope and grants again at processing and dispatch;
suspend a role when its prerequisites are lost. An alternate bridge or route
cannot take over unresolved writes in this slice.

Each role and exact, non-wildcard topic can appear at most once. Check active
mappings sharing a broker namespace for collisions, including across tenants
where the broker does not isolate namespaces; one mapping's egress must not
be another mapping's ingress in this slice. No ingress assignment may use the
bridge publisher scope. `ack-in` and `receipt-out` require `command-out`.
Only one active executor owns MQTT
lowering for a target/interface/operation; it is distinct from ownership of
either report stream and from the resource owner's admission decision. Observers
do not acquire a writer lease. Independent role removal permits, for example,
a reporting-only mapping with `report-in` and `state-out`.

Use MQTT 5 and QoS 1. Bound payload bytes and rate per binding by the mapping;
require QoS 1 delivery for this profile and use clean sessions with session
expiry zero. Zero offline queue: fail or record a gap on loss of connectivity.
Size and rate checks precede processing. Reject malformed UTF-8, duplicate
JSON members, and data outside the exact payload schema (including unknown
fields). Timestamps and sequences are nonnegative, exactly representable
JSON integers. Timestamps use UTC epoch milliseconds and require a qualified
time basis shared with the decision clock. Ingress must match broker, account,
tenant, current mapping revision, publisher scope, and topic; graph-local
input must match subject, incarnation, interface and assigned authority.

## Requests and command delivery

* `command` carries `requestId`, `sequence`, `issuedAtMs`, `expiresAtMs`,
  `operation`, `on`. Require `issuedAtMs <= now < expiresAtMs` and a positive
  validity interval no larger than `commandTtlMs`. Reject toggles, implicit
  defaults, identity overrides and all other operations. `request-in` goes to
  owner admission with this exact subject, incarnation, operation and value.
  Obtaining broker access or translating the request does not admit it.
* `command-out` consumes a current owner admission with the exact parameters,
  origin, selected route and occurrence. The assigned executor allocates a
  new opaque outbound `requestId` and monotonically increasing sequence in the
  active writer stream, bounded by the remaining admission deadline. Never
  reuse outbound IDs within the target's correlation scope. One occurrence
  may be lowered at most once. An admitted MQTT-origin request can use the
  owner's non-MQTT path in this slice; it
  cannot enter `command-out`, even via another mapping. Preserve origin across
  owner admission and internal routing; an unknown origin cannot authorize
  MQTT lowering. No MQTT-to-MQTT forwarding is defined.
* Require qualified non-retain behavior for command and acknowledgement
  topics: reject retained publishes at the broker, or attest effective Retain
  Handling `2` and Retain As Published `1` for the exclusive command
  and acknowledgement subscriptions and enforce the preserved flag there.
  Apply this at the downstream actuator subscription too. Reject any retained
  request or ack; publish all egress with RETAIN unset. A clear RETAIN flag
  by itself is insufficient. For outbound commands use MQTT Message Expiry no greater than
  the remaining lifetime (whole seconds rounded down; omit dispatch if no
  whole second remains), and require application expiry checks at the actuator.
* Reserve the request ID and advance the sequence watermark atomically before
  admission/dispatch can produce an effect. Scope the ingress ledger to the
  assigned publisher, broker/account/tenant and resolved target/interface;
  scope lowering to the owner occurrence and resolved target/interface.
  Reject an idempotency reservation failure before forwarding. An
  exact repeat cannot run again; reuse with changed fields is a conflict;
  reject sequences at or below the high-water mark even after their ID records
  age out. For `command-out` the actuator must also implement durable scoped
  ID deduplication and reject expired or reordered requests before effect.
  Packet IDs and DUP are not these keys. Persist watermarks and unresolved
  reservations across process restart/reconnect and compatible revisions; a
  new mapping revision is not a replay reset. Keep request IDs at least through
  their acceptance window. A change of writer/stream or loss of replay state
  suspends commands until the owner can prove old queued/in-flight work cannot
  act and safely reestablish the stream; automatic takeover is out of scope.

## Reports, receipts and effect

* `report` carries `epoch`, `sequence`, `observedAtMs`, `on`, and optionally
  `requestId`. Require the assigned epoch and an independently qualified
  sample time. A non-retained report is current only when the sample is not in
  the future, strictly within `reportMaxAgeMs`, and its sequence advances
  the durable high-water mark for the scoped observed stream without regressing
  sample time. Qualify RETAIN visibility on the report subscription, including
  live retained publishes (Retain As Published `1`) or an equivalent broker
  guarantee; otherwise it cannot supply current evidence. Observations
  age out and become stale on a known coverage gap. Retained or old reports
  are last-known evidence only: no current-state overwrite, watermark advance,
  projection or effect verification. Duplicates, reordered reports, and
  conflicting reuse of a sequence cannot regress the current view. A retained
  snapshot cannot fill a reconnect gap; a qualified sample taken at or after
  coverage is reestablished can. An epoch
  reset or reporter reassignment needs owner revalidation; it does not inherit
  current evidence. A Last Will is no evidence of power state.
* A successful PUBACK for the tracked publish (`broker-accepted`) and the
  actuator's `ack` (`device-acknowledged`) are separate records, deduplicated
  per attempt/stage. Match an ack to the live
  outbound attempt, the exact mapping, assigned actuator scope and target; stale,
  unmatched and contradictory acks do not advance the attempt. Neither stage
  supplies state, proves an effect, or admits another command. Bridge processing
  and owner admission also remain distinct from both stages.
* Verify the requested effect only from a qualified current observation with
  the requested value and independent causal evidence for the same target and
  attempt, sampled no earlier than dispatch and within its lifetime. The
  observer's authority must cover this claim; a request ID or a matching value
  alone is insufficient. An uncorrelated or late sample may still update the
  current view if it meets its own rules, without upgrading the attempt. When
  no qualifying observation arrives by expiry, the effect remains uncertain;
  do not automatically resend, even for an absolute command. Reconcile using
  reports or require a new owner-admitted occurrence under current policy.

## Loop suppression and disclosure

Origin and correlation are internal, scoped metadata from the relevant trust
boundary, not caller-controlled routing instructions. Reports and receipts
never invoke control; MQTT-imported reports cannot enter `state-out`, and
projected messages cannot be reintroduced as mesh-local observations. Separate
topics and payload types, check direction/role, and reject delivery from the
bridge's own publisher scope. These rules do not rely on MQTT No Local alone.

Authorize ingress, publication, and receipt disclosure independently. Egress
audience grants are explicit per topic, target and role. `state-out` reveals the
single boolean only; `receipt-out` reveals the scoped outbound correlation ID
and a delivery stage only, under its own grant. No internal principal,
mapping/graph identifiers, source evidence, state history, request trace,
payload extras or denied-request details flow to the broker. The topic name
itself is a disclosure subject. Project only live, authorized messages (no
retains or offline backlog). Bound projection lifetime on the broker to the
remaining freshness or attempt window; if the audience cannot enforce that
window, its view remains last-known only. Local evidence retention and private
audit visibility are separately controlled.

## Synthetic conformance

The [shared JSON vectors](../../../conformance/golden/mqtt-lighting-draft.json)
contain normalized inputs from broker, publisher, subscriber, device and
owner doubles with a virtual clock. Defaults are shallow-merged per event
type; activation overrides are shallow-merged into the base mapping. Each
scenario starts with empty evidence and replay state. `gap` and `reconnect`
preserve replay state while ending and resuming report coverage. Compare
the step results and ordered output records. Replay the vectors
with `python3 -m unittest discover -s conformance/suites/core -p test_mqtt_lighting.py -v`
using the SDK's conformance dependencies. Their event metadata represents
assertions supplied by test doubles; broker capability, subscriber identity,
publisher isolation, MQTT behavior and physical effects require independent
qualification. The vectors provide synthetic mapping evidence only.

## Optional loopback transport check

With Mosquitto and Paho MQTT available locally, run the
[standalone fixture](../../../conformance/suites/runtime/mqtt_loopback.py)
from the SDK root:

```sh
python3 conformance/suites/runtime/mqtt_loopback.py -v
```

Use `MOSQUITTO=/path/to/mosquitto` to select a local executable. The fixture
starts and stops its own broker with a disposable configuration and data
directory, listens only on `127.0.0.1`, and uses no credentials. It does not
run in default offline CI. The run with Mosquitto 2.0.18 and Paho MQTT 1.6.1
checked MQTT 5 Retain Handling `2`, Retain As Published on and off, QoS 1
PUBACK without a subscriber, and zero session expiry versus a persistent
session's queued replay. This is evidence for that loopback transport setup;
it does not qualify an Ozma lighting adapter, broker ACLs, other broker
versions or physical effects.
