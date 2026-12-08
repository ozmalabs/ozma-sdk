# Mapping bootstrap v1 (draft)

Two peers need a common starting language, even if their subsequent traffic
uses a private language. This optional binding negotiates one mapping for one
attachment. A carrier adapter supplies a fresh, ordered, reliable, bidirectional
octet channel with initiator/responder roles, authenticated peer identities,
integrity and replay protection. Require confidentiality when disclosing the
offer would otherwise exceed the discovery aperture. The adapter advertises or
provisions the rendezvous selector `org.ozma.mapping-bootstrap/1` in its own link
context (for example a local service selector). The authenticated attachment
must bind the intended service instance and caller scope as well as the peer:
two services implementing the same descriptor are not interchangeable. Reject
before OFFER if this context cannot be established. No IP address, DNS lookup,
globally reserved physical port or prior knowledge of the peer's mapping list
is required. Link discovery, pairing and carrier segmentation are outside this
exchange. A raw multi-drop bus alone is not such a channel.

## Wire records

Every control record is ASCII `OZMB`, one version octet `01`, one type octet,
and a two-octet unsigned big-endian payload length followed by that many octets.
Read exactly the declared length (stream reads need not align with records).
Reject lengths over 513 before allocating. SELECT, CONFIRM and READY each
carry exactly one unsigned octet, with index strictly less than the count in
this attachment's OFFER. Reject trailing octets within any record payload.
In v1 the complete grammar is:

| Type (hex) | Direction | Payload |
|---|---|---|
| `01` OFFER | initiator → responder | One count octet (1–16), followed by that many distinct 32-octet profile keys, most preferred first |
| `02` SELECT | responder → initiator | One zero-based offer index |
| `03` CONFIRM | initiator → responder | The same index |
| `04` READY | responder → initiator | The same index |
| `05` REJECT | instead of SELECT, CONFIRM or READY, by the peer whose turn it is | Empty; receiver closes without binding |

A key is the raw SHA-256 digest of the exact immutable mapping descriptor
octets (no reserialization). The descriptor must fix its language and revision,
edge contract revision, role/direction, framing and all parameters necessary
to interoperate, including pinned dependencies. Both parties must already
understand the descriptor they select. A digest identifies bytes; it does not
identify a mesh principal, grant use, or justify fetching untrusted artifacts.
Resolve local aliases to descriptors before offering. Distinct serializations
have distinct keys even if their authors intend equivalent semantics.

If local admission yields no offerable descriptors, close without an OFFER.
If more than sixteen qualify, offer at most the sixteen most preferred under
local policy. A REJECT establishes only that this attempt did not bind; it
does not establish that the peers have no possible mapping in common.

## Selection and activation

Offer only mappings authorized for disclosure to this peer and admissible for
this request. Select the first offered key that the responder understands,
supports and can currently admit. Reject if none qualify. The initiator checks
the index, its own admission decision and current authority before CONFIRM;
the responder rechecks before READY. Recheck applicable grants at use. No
required assurance can be relaxed to obtain a match. The authenticated channel
binds all four records and roles to the same fresh attachment: exactly one
exchange, no multiplexing, retransmission by the application, or resumption
of partially established state. Adapters with datagrams must provide that
channel first or use another agreed bootstrap.

After sending READY the responder uses the selected mapping for subsequent
bytes; the initiator switches only after receiving READY. Bytes following READY
in the same read belong to that mapping. Earlier data, wrong direction/type,
wrong version, index mismatch, malformed or duplicate records and timeout end
the attempt: close and discard provisional state. If the channel closes during
the switch, retire the binding even if READY had already been sent. Never scan ahead for magic
or automatically retry a weaker mapping. A fresh channel requires fresh
agreement. Successful negotiation is not a receipt for a service operation.

Control sends are turn-based. In particular, after CONFIRM the initiator may
abort by closing the channel, never by sending REJECT: the responder may
already have switched parsers. Emit READY in full before any responder
payload. Only parse control records while negotiating; after the switch,
even payload beginning with `OZMB` belongs to the selected mapping. Use a
finite local establishment deadline and discard partial records on EOF.
Enforce local limits on concurrent bootstraps and attachments both per
authenticated peer and globally. Charge reservations before accepting more
work and release them on rejection, timeout or teardown. Include pending
record storage and descriptor validation work in those limits.

## Byte vector

For a framing-only fixture let the offered keys be `11` repeated 32 times and
`22` repeated 32 times (hex). Only the second is supported by the responder.
The four records in order are:

```
4f5a4d4201010041 02 [11 × 32] [22 × 32]
4f5a4d4201020001 01
4f5a4d4201030001 01
4f5a4d4201040001 01
```

An empty intersection produces `4f5a4d4201050000` instead of SELECT. A CONFIRM
with index `00` after the illustrated SELECT must close without READY or payload
dispatch. These synthetic keys illustrate negotiation, not deployed profiles.
