# Draft profile: transport graph

This optional profile extends the [reference core](../core/reference.md).
Transport describes carriage of typed data or signals over physical or logical
links. It is not limited to streams or IP. Network policy and routing, device
transactions, and media pipelines can all refer to the same transport facts.

## Contract roles

| Role | Semantics |
|---|---|
| Profile | Namespaced revision describing units carried, endpoint roles and addressing, operations, direction, topology and capability semantics. Unknown profiles can be preserved; preservation does not imply executable support. |
| Attachment | A scoped binding between a resource endpoint and a transport instance. Multiple attachments may use the same physical connector. |
| Link | Carriage between compatible attachments, or access to a shared medium. Attachment to the same bus does not establish pairwise reachability. Keep offered, negotiated and observed properties separate. |
| Mapping | A directed, qualified relationship between transport bindings. State the operation (e.g. encapsulate, bridge, extract or translate), input and output types, limitations and applicable provider evidence. A mapping need not be reversible. |

An admissible path requires compatible edges in the actual direction of use,
the capabilities that the requested effect needs, and authorization wherever
the path requires it. Do not infer a transition from a shared connector, common
name or physical proximity. Record coverage and limiting evidence when an edge
or capability is unresolved. An unknown critical mapping cannot be used as a
generic conversion.

For example, a Thunderbolt tunnel can carry DisplayPort; the DisplayPort link
can carry an embedded audio stream; a qualified sink can extract that stream.
These are separate transitions. A video-only path cannot satisfy a digital
audio requirement, and digital audio does not establish analog output. A
network gateway may expose a bounded I²C transaction without making the bus
generally routable. The same graph can refer to a Matter interaction, IP
connectivity over Thread, or a Zigbee-to-Matter translation without assigning
the same semantics to those links.

## Aperture and conformance

### Carrier-independent interfaces

Declare the interface presented at each edge independently of the carriers
between them. For example, two ordinary TCP endpoints may communicate through
gateways joined by Ethernet, Zigbee, CAN or store-and-forward relationships.
Admission depends on what the caller requires at the observable boundaries:

| Interface promised | What the mapping must specify and preserve |
|---|---|
| IP packets | IP version, direction, packet boundaries, effective MTU and oversize behavior. State whether each edge acts as a link, router or tunnel; apply the corresponding forwarding, header and error semantics. Carrier segmentation is internal and must not change the promised IP behavior. |
| Ordered byte stream | Octets in order in each supported direction, bounded buffering/backpressure, half-close, reset and failure reporting. Identify where TCP terminates and which endpoint each acknowledgement covers. A split TCP connection can carry opaque TLS bytes with TLS terminating only at the client and server. |
| Service operation | Scoped service identity, contract revision, authorized interpreter, request correlation, outcomes and replay rules. A peer may translate into private commands only where it is authorized and can interpret the application protocol. Forwarding encrypted bytes supplies neither the plaintext nor that authority. |

At establishment (including preconfiguration), agree on the scoped mapping
profile and exact revision, endpoint roles, direction and local state lifetime.
Identify the TCP endpoints, TLS peers and service principals separately where
applicable. Declare how each direction handles frame limits, reassembly bounds,
loss, delay and interrupted state. Evaluate those properties against the
[Fabric assurance contract](../core/fabric-assurance.md). Reject unsupported
mandatory semantics even if a lower-level path exists. The mapping reference
may be implicit after agreement under the [negotiated representation rules](../core/service-contract.md#negotiated-wire-representation).
`ozma.v1.TransportMode` continues to describe its existing session modes;
an independent mapping uses its scoped profile reference, without assigning
new meanings to those enum values. Independently implemented peers can use
the [mapping bootstrap v1 exchange](../protocol/mapping-bootstrap-v1.md)
to discover shared profiles and confirm the selection on a fresh attachment.
A [BPF frame mapping](../protocol/bpf-frame-mapping-v1.md) carries its frame
codec and header template in the descriptor, so selecting a descriptor also
selects the frame layout.

**Qualification case:** Connect a TCP client and server through two stream
gateways with only a non-IP carrier between the gateways. Identify any prior
provisioning, verify the actual middle path and exclude fallback. Send multiple
bytes in both directions. After the client half-closes its write side, the
server must receive all preceding bytes in order followed by EOF, and the
client must still receive the server's reply. In a separate run, interrupt
the middle hop after ingress acceptance but before egress delivery. Exercise
the declared recovery or failure path; a local TCP ACK must never be reported
as remote delivery. Packet carriage and service translation need independent
qualification; passing this case establishes only the selected stream mapping.

### Catalog reduction

A constrained profile can retain only the operations and decisions it needs
from a pinned source catalog. Reduction must be deterministic under the
declared source, target aperture and reducer revision. Preserve the required
dependencies and rejection semantics for retained decisions. Unsupported or
opaque detail must not widen permissions, become a wildcard, or establish a
capability. An exact reference trace applies to its named policy. The existing
session framing and [QUIC/TURN specification](../transport.quic-turn.md) keep
their own encodings; this profile adds no wire format or provider ABI.
