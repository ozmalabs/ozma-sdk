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

A constrained profile can retain only the operations and decisions it needs
from a pinned source catalog. Reduction must be deterministic under the
declared source, target aperture and reducer revision. Preserve the required
dependencies and rejection semantics for retained decisions. Unsupported or
opaque detail must not widen permissions, become a wildcard, or establish a
capability. An exact reference trace applies to its named policy. The existing
session framing and [QUIC/TURN specification](../transport.quic-turn.md) keep
their own encodings; this profile adds no wire format or provider ABI.
