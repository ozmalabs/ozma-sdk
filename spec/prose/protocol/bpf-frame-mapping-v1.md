# BPF frame mapping v1 (draft)

Ozma has no fixed frame format. Peers select one mapping per attachment with
the [mapping bootstrap](mapping-bootstrap-v1.md); this profile,
`org.ozma.bpf-frame-mapping/1`, defines one kind of mapping whose frame codec
is a BPF program. The descriptor carries the program and the frame header
template, so the bootstrap key (SHA-256 of the descriptor octets) pins the
exact codec both peers run. The profile fixes the descriptor encoding, the
codec ABI and the host's guarantees. It fixes no header layout, field order or
flow encoding; each descriptor declares its own.

A descriptor is not a grant, and a digest does not justify fetching or loading
an untrusted program.

## Distribution

The bootstrap exchanges only descriptor keys, so each peer must already hold
the full descriptor octets before it offers or selects one. Admission and
octets are separate:

- **Admission** is a local record of admitted keys, for example an allow-list
  signed by an authority the host trusts (a mesh controller's policy, or an
  SDK snapshot's admitted set). Only admitted keys are offered or accepted.
- **Octets** may come from any store: the host image, a pinned SDK snapshot,
  a signed descriptor bundle, or a mesh content store. The host computes the
  SHA-256 of the octets and uses them only if it equals an admitted key. It
  does not parse or validate octets before that check, and it refuses to read
  or hash a descriptor larger than its local descriptor size limit.

Revision 1 does not transfer descriptors in the bootstrap or over the
attachment. A peer that offers a key the other side has admitted but does
not hold simply fails to match; the other side may fetch the octets from its
own stores for a later attachment, never during this one.

## Frames

A frame is a clear header followed by a sealed body:

- **Header.** The host renders it from the descriptor's header template. The
  codec cannot write header octets, so the header never carries plaintext.
- **Sealed body.** The AEAD ciphertext and tag of a body plaintext the codec
  built. The associated data is the 32-octet descriptor key followed by the
  rendered header.

The codec decides what goes in the body plaintext: payload framing, stream
multiplexing, coalescing, segmentation and acknowledgements. The host never
splits or merges sealed frames. A frame is at most the descriptor's maximum
frame size. On a datagram carrier each datagram holds exactly one frame; with
no length item, the sealed body runs to the end of the datagram. With a length
item, a datagram whose octets do not end exactly at the end of the sealed body
is dropped without calling the codec.

The ABI keeps payload plaintext off the carrier except inside a sealed body.
It does not hide frame length, timing or flow choice, which a codec can vary.
Local admission of the exact descriptor is the control against a codec that
signals through them.

**Carriers.** An ordered-stream carrier is the bootstrap channel itself: frames
follow READY on the same octets. A datagram carrier is one whose adapter
delivers whole datagrams to the attachment, separated from other traffic by a
selector the adapter fixed for this attachment during the bootstrap. Examples
are QUIC DATAGRAM frames ([RFC 9221](https://www.rfc-editor.org/rfc/rfc9221))
on the connection that carried the bootstrap, or an EtherType, CAN identifier
or USB endpoint plus an attachment selector on a non-IP link. Key schedule
`01`, the only one defined, needs the bootstrap to run inside TLS 1.3 or
QUIC, so in revision 1 a non-IP link carries this profile only with TLS 1.3
running over the link's bootstrap channel; native non-IP key agreement needs
a future key schedule. The selector
only routes datagrams; authenticity comes from the per-attachment keys, so a
datagram injected from elsewhere fails authentication. Datagrams can overtake
the bootstrap channel: the responder drops frames that arrive before it sends
READY, and the initiator drops frames that arrive before it receives READY.
Neither side holds them for later.

**Closing.** On an ordered-stream carrier, closing the attachment closes the
channel. On a datagram carrier the bootstrap channel stays open for the life
of the attachment and carries nothing after READY; closing the attachment
closes that channel, an octet received on it after READY closes the
attachment, and when the channel closes each side discards the attachment's
keys and drops later datagrams for its selector. A host also closes an
attachment that has received no authenticated frame for its idle timeout. The
edge contract fixes that timeout and the keepalive interval its codecs send
at, so both sides agree; a host's timeout is never shorter than the edge
contract's. A codec sends keepalives from `flush` timers, so a descriptor for
an edge contract with a keepalive must contain an `ozma/flush` program. There is no key update in revision 1: an attachment that reaches a
sequence, stream-number or forgery limit closes, and the edge contract decides
whether to bootstrap a new one.

No carrier adapter splits or merges frames. A carrier that cannot carry a
maximum-size frame in one datagram is offered only with the ordered-stream
class, through an adapter that itself provides reliable, ordered octets (for
example with its own segmentation and retransmission below this profile).

An ordered-stream carrier is already reliable and in order, so a stream
descriptor has no retention, retransmission or replay window: those fields are
0, 0, 0 and 1. On it the host accepts an authenticated frame whose sequence
number is above the last one accepted on its flow; numbers may skip, since a
sender can leave numbers unused. The host closes the attachment on a lower or
equal number, or on a frame that fails authentication.

## Descriptor encoding

The descriptor is an immutable octet string. Integers are unsigned
big-endian. A host rejects a descriptor with an unknown code, an out-of-range
value or trailing octets.

| Octets | Field |
|---|---|
| 4 | Magic `OZBF` |
| 1 | Descriptor format, `01` |
| 1 | Codec ABI revision, `01` |
| 1 | Carrier class: `01` datagram, `02` ordered stream |
| 1 | Direction: `01` initiator to responder, `02` responder to initiator, `03` both |
| 1 | AEAD suite, `01` (see [Keys](#keys)) |
| 1 | Key schedule, `01` |
| 2 | Flow count, 1–1024, and at most 256 with a 1-octet flow item. Flows are numbered from 0 in each direction. |
| 2 | Carrier MTU: on a datagram carrier, the datagram size the carrier guarantees to deliver whole; `0` on an ordered stream |
| 2 | Maximum frame size, header plus sealed body: at least the rendered header plus the 16-octet tag, and at most the carrier MTU on a datagram carrier |
| 2 | Replay window in frames per flow, 1–4096; `1` on an ordered stream |
| 2 | Retention limit in frames per send flow, 0 to the replay window; `0` on an ordered stream |
| 2 | Initial retransmission timeout in milliseconds, 1–60000; `0` when the retention limit is 0 |
| 1 | Maximum retransmissions per frame, 0–15; `0` when the retention limit is 0 |
| 4 | Reassembly bytes per attachment, at least the maximum frame size. The host's ordered-stream send queue has a separate bound of the same size. |
| 4 | Map memory bytes, at least what the object's maps declare; checked at program validation |
| 4 | Maximum instruction slots per program, 1–1048576 |
| 1 + L | Edge contract identifier: length L (1–255), then L octets of UTF-8. An `org.ozma.*` identifier must be listed in the SDK [schema registry](../../registry.json); other identifiers are owner-scoped. A host checks this before offering or accepting a descriptor, not when parsing, and offers only descriptors whose edge contract and revision it implements. |
| 4 | Edge contract revision: a revision within the identifier's version (the `/1` in `org.ozma.example-edge/1`). The edge contract defines which revisions interoperate. |
| 1 + T | Header template: length T (1–64), then T octets of template items |
| 4 + E | BPF object: length E, then E octets of ELF. A host rejects a descriptor whose E exceeds its local object size limit when parsing. |

Before accepting a live attachment, reserve checked byte budgets per
attachment, peer and host. Descriptor-key admission alone does not reserve
those runtime budgets.
Retention accounting includes the worst case of flow count × retained frames
per send flow × maximum frame size and per-frame bookkeeping. Account for
queues, replay state and map memory separately. Reject an overflowing or
over-budget descriptor before activation; the descriptor's frame counts alone
are not a memory limit. Release reserved capacity on attachment teardown.

Initiator and responder roles are those of the bootstrap exchange. A
descriptor with a nonzero retention limit must have direction `03`, so the
receiver has a send flow for acknowledgements, and its object must contain an
`ozma/flush` program, which a host checks at program validation. A host also
rejects a
descriptor whose reassembly bytes, map memory or instruction slots exceed its
local limits; it does not run the codec with smaller bounds.

**Header template items:**

| Code | Operands | Rendered as |
|---|---|---|
| `01` | n (1 octet), then n octets | Those n constant octets |
| `02` | width w: 1 or 2 | Flow number, w octets |
| `03` | width w: 2, 4 or 8 | Low w octets of the frame sequence number |
| `04` | none | Sealed body length, 2 octets |

A template contains exactly one sequence item and at most one of each other
variable item. It needs a flow item when the flow count exceeds 1, and a
length item on an ordered-stream carrier. The rendered header is at most 64
octets.

**Byte vector (framing only).** A datagram, bidirectional descriptor with one
flow, a 1200-octet MTU and maximum frame, a 64-frame replay window, 32
retained frames with a 20 ms initial timeout and 3 retransmissions, 64 KiB
reassembly, 4 KiB map memory, 4096 instruction slots, edge contract
`org.ozma.example-edge/1` revision 1, a template of a 4-octet sequence number
and a body length, and a 4-octet placeholder object `7f454c46`:

```
4f5a4246 01 01 01 03 01 01 0001 04b0 04b0 0040 0020 0014 03
00010000 00001000 00001000
17 6f72672e6f7a6d612e6578616d706c652d656467652f31 00000001
03 030404 00000004 7f454c46
```

Its key is
`ad911d65a833f0ac5a074684d6b0644d73b97d976d69d1e42e6d5d35f925d864`. The
object is not valid BPF, so a host rejects this descriptor at program
validation. Its edge contract is a placeholder that is not registered, so a
host would also never offer it.

## BPF object

The object is a little-endian ELF64 file with `e_machine` `EM_BPF` (247) and
BTF. It contains:

- programs in sections `ozma/encode` and `ozma/decode`, and optionally
  `ozma/flush`. Each takes one pointer to its context structure and returns
  `OZMA_OK` (0) or an error code;
- instructions from the [RFC 9669](https://www.rfc-editor.org/rfc/rfc9669)
  conformance groups `base32`, `base64`, `divmul32` and `divmul64` only. The
  `atomic32`, `atomic64`, `callx` and `packet` groups are excluded;
- maps declared through BTF in `.maps`, of array or preallocated hash type
  only (no `BPF_F_NO_PREALLOC`), with no per-CPU maps. Initial contents come
  from the object's data sections, or zero. Map memory is the sum over maps of
  `max_entries × (key_size + value_size)`, excluding engine overhead;
- calls only to the ABI operations, declared as BTF external functions
  (kfuncs in Linux) with the function names and types in
  [`ozma_codec_v1.h`](../../abi/ozma_codec_v1.h) (argument names are not part
  of the ABI, so a Linux host may add its own annotations such as `__sz`), and
  to the map helpers
  `map_lookup_elem` (1), `map_update_elem` (2) and `map_delete_elem` (3),
  numbered as in Linux. A call to any other function or helper rejects the
  descriptor. Every engine gives the map helpers Linux's results:
  `map_lookup_elem` returns a value pointer or NULL; `map_update_elem` takes
  `BPF_ANY` (0), `BPF_NOEXIST` (1) or `BPF_EXIST` (2) and returns 0, `-EEXIST`
  (-17), `-ENOENT` (-2), `-E2BIG` (-7) when a hash map is full or an array
  index is out of range, or `-EINVAL` (-22) for another flag; `map_delete_elem`
  returns 0, `-ENOENT`, or `-EINVAL` on an array. Because maps are
  preallocated, no helper fails for lack of memory.

Instruction slots count 8-octet instructions, two for a wide immediate. A host
also rejects a program its verifier cannot prove terminates. Verifier
complexity limits are local and differ between engines; a descriptor one
engine cannot verify is not offered by that host.

## Codec ABI v1

[`ozma_codec_v1.h`](../../abi/ozma_codec_v1.h) is normative for the context
structures, operation signatures, handle types, return codes and parameter
keys. This section defines their behaviour. Names such as `EBUSY` below mean
the header's positive `OZMA_*` codes (`OZMA_EBUSY`). Only the three map
helpers return Linux's negative errno values; the two sets never mix.

The host owns keys, sequence numbers, replay windows, reassembly, the
retention buffer and timers. The codec never sees keys. `dst` and `src` point
to program stack or map value memory of at least `len` octets.

| Operation | Contract |
|---|---|
| `ozma_payload_read` | Copies octets of the outbound payload into program memory. |
| `ozma_payload_consume` | Marks the first `len` octets of the outbound payload as sent, for an `encode` that returns `OZMA_EBUSY` (see Encode). Calls must not decrease `len`; a message is consumed whole or not at all. |
| `ozma_body_new` / `ozma_body_drop` | Starts an empty body plaintext bound to one send flow, or discards it. `ozma_body_new` returns NULL for a flow this side does not send on, and the codec must check it. |
| `ozma_body_write` / `ozma_body_append` | Appends codec octets, or outbound payload octets, to the body. |
| `ozma_seal` | Always consumes the body. On success it assigns the flow's next sequence number, renders the header, encrypts and returns a sealed handle. `ENOSPC` if the frame would exceed the maximum frame size. `EBUSY` if the new number would lead the flow's oldest retained frame by the replay window or more, or, while the flow has a retained frame, lead the flow's largest acknowledged number (0 before any acknowledgement) by half the sequence item's range or more. A flow with no retained frame is not limited by acknowledgements, so a flow the peer never acknowledges does not stall. A failed seal returns NULL, assigns no number and discards the body; to retry, the codec builds a new body. |
| `ozma_emit` | The only way to send octets to the carrier. Always consumes a sealed handle from this invocation. A successful emit reserves carrier space, so the frame is sent when the invocation succeeds. `EBUSY` when the carrier cannot accept the frame: on a datagram carrier an unretained frame is then discarded and a retained frame is sent by the host when the carrier becomes writable. On an ordered-stream carrier the frame is not discarded: the host queues it in order and sends it when the carrier becomes writable. That queue has its own bound, equal to the reassembly bytes; an emit beyond it returns `ENOSPC` and discards the frame, and since an ordered stream cannot skip a sequence number, the host closes the attachment after the invocation. After any `EBUSY` the host offers no new payload to `encode` on the attachment until the carrier becomes writable, then runs `flush` with `OZMA_EV_WRITABLE`; consumers see the pause as backpressure. |
| `ozma_retain` / `ozma_sealed_drop` | `ozma_retain` keeps a copy of a sealed frame in the host retention buffer without consuming the handle, and must come before `ozma_emit`. `ENOSPC` above the retention limit. `ozma_sealed_drop` consumes a handle without sending and releases any retained copy; the sequence number stays used. |
| `ozma_retained_drop` | Releases the retained frame with that flow and sequence number without an acknowledgement, so it is not retransmitted. Does not advance the largest acknowledged number. Unknown numbers are ignored. |
| `ozma_ack` | Records that the peer acknowledged a sequence number on a send flow and releases a retained frame with that number. A number above the last one assigned on that flow is ignored; any other number advances the flow's largest acknowledged number if larger. `OZMA_P_LARGEST_ACKED` reports `UINT64_MAX` until the first acknowledgement; the `ozma_seal` lead limit counts from 0 until then. |
| `ozma_plain_read` | Copies octets of the authenticated inbound body into program memory. |
| `ozma_deliver` | Passes authenticated octets to the edge consumer, to the stream, offset, mode and end-of-stream flag in a `struct ozma_deliver_to` on program memory. `OZMA_MODE_STREAM` places them at `stream_off` in an ordered stream, which the host reassembles within the reassembly bound. Beyond it, `ENOSPC`: the host resets that stream with `OZMA_RESET_FLOW_CONTROL` after the invocation, and the call does not fail the invocation (see Flow control). `OZMA_MODE_MESSAGE` hands over one whole message, at most once and in no particular order; `stream_off` must be 0. A message comes from one frame body, so it is at most one body long. `EPERM` for a duplicate frame or a reset stream; the octets are ignored. |
| `ozma_stream_reset` | Ends a stream with a code, because the peer abandoned it or the codec lost its octets. The host tells the local sending and receiving consumers, frees the stream's reassembly state, and stops offering its payload to `encode`. Later `ozma_deliver` calls for that stream return `EPERM`. The host does not call `encode` with `reset` for a codec reset; the codec tells the peer itself if needed. The codec passes `OZMA_RESET_CODEC_FAILURE` only to relay a peer reset that carried it. |
| `ozma_flush_after` | Asks the host to run `flush` with `OZMA_EV_TIMER` after a delay in microseconds (finer than the descriptor's millisecond retransmission timeout, for acknowledgement delays). One timer per attachment; a new call replaces it, and a delay of 0 cancels it. `EPERM` without a `flush` program. |
| `ozma_flow_param` | Reads one negotiated parameter by key code. `OZMA_P_LARGEST_ACKED` is per send flow; every other key is attachment-wide and ignores the flow argument. The flow must still be below the flow count, else `EINVAL`; `EINVAL` also for an unknown key. `EPERM` for `OZMA_P_LARGEST_ACKED` on a flow this side does not send on. |

**Encode.** The host calls `encode` for each outbound payload with its stream,
mode and offset. The codec may build, seal and emit any number of frames.
The host rejects an `OZMA_MODE_MESSAGE` payload larger than the maximum frame
size minus the rendered header and the 16-octet tag without calling `encode`.
If the codec's own framing does not leave room, `encode` returns
`OZMA_ENOSPC` for that message; see Failure.

A codec that cannot send all of a payload now, for example because
`ozma_seal` returned `EBUSY` at a lead limit or `ozma_emit` returned `EBUSY`,
returns `OZMA_EBUSY`. That is not a codec failure. The invocation's effects
take place, and the host keeps the payload octets after the last
`ozma_payload_consume` length (all of them if it was never called) and offers
them to `encode` again, at the matching stream offset, after the next
invocation that may have freed capacity: a `decode`, or a `flush` with
`OZMA_EV_WRITABLE`, `OZMA_EV_TIMER` or `OZMA_EV_GIVE_UP`. While the carrier is
busy after an `ozma_emit` `EBUSY`, only the writable event resumes payload;
a `decode` does not. Until the waiting octets are offered again the host
offers no other payload on the attachment, but it still makes `encode` calls that carry only a reset. If the
waiting octets' stream is reset meanwhile, the host drops them and the pause
for them ends. An `encode` carrying only a reset that returns `OZMA_EBUSY` is
offered again on the same triggers. A codec that returns `OZMA_OK` has
consumed the whole payload. An `ozma_payload_consume` that decreases `len`, or
that consumes part of a message, returns `EINVAL` and fails the invocation.

A descriptor without a `flush` program resumes the same way, except that
where the host would run `flush` with `OZMA_EV_WRITABLE`, it offers the
waiting payload to `encode` directly.

**Streams.** A stream number names one `OZMA_MODE_STREAM` stream per
attachment, used in either direction. The side that opens a stream picks its
number: even numbers for the initiator, odd for the responder, so both sides
can open streams at once without a clash. The host rejects an outbound
payload on a new stream number of the other side's parity, and `ozma_deliver`
returns `EINVAL` for a new inbound stream of this side's parity. Stream
numbers are never reused within an attachment; a host closes the attachment
rather than open a stream past the last number of its parity. In `OZMA_MODE_MESSAGE`,
`stream` is a channel label whose meaning the edge contract defines; the
numbering, reliability and reset rules below do not apply to it. A stream is
reliable, meaning every octet is delivered or the stream is reset, in two
cases: on an ordered-stream carrier, or on a datagram carrier when the codec
retains every frame carrying its octets, which requires a retention limit
above 0. Otherwise a lost frame leaves a gap the host never fills, and the
consumer decides when to abandon the stream.

When a local consumer abandons a stream, sending or receiving, the host frees
that stream's reassembly state, `ozma_deliver` for it returns `EPERM`, and the
host calls `encode` with `reset` set, no payload and the consumer's code, so
the codec can tell the peer. The host does the same for its own resets, with
code `OZMA_RESET_CODEC_FAILURE` after a failed invocation or
`OZMA_RESET_FLOW_CONTROL` after a reassembly overflow. After a stream is reset by any side, the host
never calls `encode` with payload for it.

**Decode.** The host splits carrier input into frames using the template,
rejects a flow outside the descriptor's flow count or a length beyond the
maximum frame size minus the rendered header before allocating or indexing,
recovers the flow and the full sequence number (for a truncated number, the
candidate closest to one more than the largest authenticated number on that
flow, as in [RFC 9000](https://www.rfc-editor.org/rfc/rfc9000) appendix A.3),
and authenticates and decrypts. On an ordered-stream carrier it then applies
the sequence rule under [Carriers](#frames) and calls `decode`; `duplicate` is
never set there. On a datagram carrier a frame that fails, or is older than
the replay window, is dropped without calling the codec. Otherwise the host
calls `decode` with the plaintext handle, flow and sequence number. An
authenticated datagram frame the replay window has already seen is a
duplicate: `decode` runs with `duplicate` set so the codec can acknowledge it
again, and `ozma_deliver` returns `EPERM`.

Recovery is correct while fewer than half the sequence item's range of frames
are lost in a row. The `ozma_seal` lead limits keep retained frames inside
the replay window and acknowledged flows inside that range; a codec on an
unacknowledged flow chooses a sequence width for the losses it must survive.
Numbers assigned but never sent (a failed invocation, `ozma_sealed_drop`, a
handle dropped at return, or an unretained frame discarded after an
`ozma_emit` `EBUSY`) count as losses on every carrier. The host
closes the attachment before a flow's run of consecutive unsent numbers
reaches half the sequence item's range.

**Flow control.** The receiver's reassembly bound is shared by all inbound streams on
the attachment. `OZMA_P_REASSEMBLY_FREE` reports this side's free receive
reassembly octets, so a codec can advertise credit to its peer in its own
framing (as QUIC `MAX_DATA` does) and a sending codec can hold back stream
octets beyond the credit it was given. An `ozma_deliver` that would exceed the
bound resets only that stream, with code `OZMA_RESET_FLOW_CONTROL`, as a host
reset under Streams; other streams and the invocation are unaffected.

**Forgery limit.** On a datagram carrier a host counts frames that fail
authentication on each flow key and closes the attachment when the count
reaches 2^36, the integrity limit QUIC sets for ChaCha20-Poly1305
([RFC 9001](https://www.rfc-editor.org/rfc/rfc9001) section 6.6).

**Large units.** An application unit larger than one frame body, such as a
video frame, travels in `OZMA_MODE_STREAM` on its own stream. A receiving
consumer that no longer needs a stale unit abandons that stream, so a loss
blocks only that unit. Message reassembly across frames is not part of ABI
revision 1.

**Flush.** The host runs `flush` for a timer the codec set, when the carrier
becomes writable after `EBUSY`, and when it gives up on a retained frame. The
codec uses it to send delayed acknowledgements and coalesced frames.

**Retransmission.** The host resends a retained frame's original octets when
it is not acknowledged within the initial timeout, doubling the timeout each
time, up to the maximum retransmissions. It then discards the frame and runs
`flush` with `OZMA_EV_GIVE_UP`, flow and sequence number. The host does not
know which streams the frame carried, so the codec must call
`ozma_stream_reset` for each stream whose octets that frame carried, and must
tell the peer in a frame of its own. It should also call `ozma_retained_drop`
for other retained frames that carry only octets of those streams. A codec
that skips the local reset or the peer notice leaves a gap that neither side
can repair.

**Failure.** The effects of an invocation (deliveries, emitted frames,
retained frames, acknowledgements, resets and the timer) take effect only if
it returns `OZMA_OK` (or `OZMA_EBUSY` from `encode`, see Encode) and no
`ozma_deliver` call in it returned `EINVAL`. Otherwise the host discards them
and counts a codec failure. The
host therefore transmits emitted frames only after the invocation returns.
Map writes are not rolled back, and sequence numbers assigned by `ozma_seal`
stay used, so a nonce is never reused.

One case is not a codec failure: an `encode` for an `OZMA_MODE_MESSAGE`
payload that returns `OZMA_ENOSPC` before any `ozma_seal` in that invocation
succeeded. No frame was built, so the host reports the message as rejected to
the consumer and resets no streams. If a seal had succeeded, the invocation
is an ordinary codec failure.

A failed invocation can lose octets of a stream: discarded frames keep their
sequence numbers, and a frame whose `decode` failed stays marked seen, so
neither a retransmission nor a duplicate can repair the gap. The host does not
offer a discarded payload to `encode` again. After any failed invocation the
host therefore resets every unfinished `OZMA_MODE_STREAM` stream on the
attachment, as described under Streams; message traffic is unaffected. If an
`encode` call carrying one of these resets also fails, the host closes the
attachment. Otherwise the attachment stays open; a host may close it under
local policy after repeated failures. It never falls back to another mapping.

**Handles.** Every handle belongs to one attachment and is valid only during
the invocation that produced it. `ozma_body_new` and `ozma_seal` acquire a
handle; `ozma_seal` (whether it succeeds or fails) or `ozma_body_drop`
releases the body, and `ozma_emit` (whatever it returns) or
`ozma_sealed_drop` releases a sealed handle. Every consuming operation
consumes its handle unconditionally, as a Linux kfunc argument marked for
release does. A verifier rejects
a program that can return while holding a body or sealed handle; an engine
without that check drops held handles at return, and their sequence numbers
stay used. A retained frame stays with the host and is named afterwards by its
flow and sequence number. A body belongs to its flow. The host rejects any
handle from another attachment or invocation, and a handle cannot be stored in
a map. Map state belongs to one attachment and is never shared between
attachments, so a host runs one instance of the object, with its own maps,
per attachment. Linux binds maps to a program when it loads, so a Linux host
loads, verifies and registers the object once per attachment, and attachment
setup includes that verification time. A host that cannot afford this for a
descriptor does not offer it.

**Determinism.** The host runs one invocation at a time per attachment. Given
the descriptor, key material, initial map state and the same sequence of
invocations and operation results, an encoder emits the same octets and a
decoder makes the same ABI calls. Timer expiry, carrier readiness and give-up
reach the codec only as invocations; no clock, random, CPU-identity or other
environment input is reachable from the ABI.

## Keys

AEAD suite `01` is XChaCha20-Poly1305 with a 16-octet tag. Its 24-octet nonce
is the flow's 16-octet nonce seed followed by the 8-octet sequence number.

Key schedule `01` derives each flow's key and nonce seed with HKDF-SHA256
([RFC 5869](https://www.rfc-editor.org/rfc/rfc5869)):

- input keying material: a 32-octet attachment secret;
- salt: the descriptor key;
- info: `org.ozma.bpf-frame-mapping/1`, octet `00`, the direction octet (`01`
  initiator to responder, `02` responder to initiator) and the 2-octet flow
  number;
- output: 48 octets, the 32-octet key then the 16-octet nonce seed.

Key schedule `01` also fixes the attachment secret, so two conforming peers
derive the same keys. It applies only where the bootstrap channel runs inside
a TLS 1.3 ([RFC 8446](https://www.rfc-editor.org/rfc/rfc8446)) or QUIC
([RFC 9001](https://www.rfc-editor.org/rfc/rfc9001)) session between the two
peers; a host does not offer a schedule `01` descriptor on any other carrier.
The secret is the session's exporter (RFC 8446 section 7.5) with:

- label `EXPORTER-org.ozma.bpf-frame-mapping/1`;
- context: the SHA-256 of the attachment's bootstrap transcript (every
  bootstrap record both peers sent, in the order sent on the channel, up to
  and including READY), followed by the bootstrap channel identifier;
- length 32.

The bootstrap channel identifier is the 8-octet big-endian QUIC stream ID on
QUIC, and empty on TLS over an ordered octet stream, which carries one
attachment per TLS session. Salt and info are the same for every attachment
that uses the same descriptor, so the context is what keeps two attachments on
one session apart.

Under key schedule `01` every frame uses the inner AEAD. Only data that
actually traverses a protected TLS or QUIC carrier also has outer encryption;
a TLS bootstrap does not protect subsequent bare datagrams. An outer-only
profile would require authenticated outer protection on the actual data
carrier and cannot apply to bare carriers. Carriers with another key
agreement need a new key
schedule code. Sequence numbers start at 0 on each flow and are never
reused. A host closes the attachment before a flow's sequence number would
wrap.

**Key schedule vector.** With attachment secret `000102…1f` (octets 0 to 31)
and the descriptor key from the byte vector above, flow 0 initiator to
responder has key
`b874ee570d05abf9d8df9281331228e487da4fff4652ecbc1aaa91a434998841` and nonce
seed `4c67269e2a35a87bcebba022a0b4d4ef`.

## Execution

The BPF program in the descriptor is the reference implementation of the
mapping. A host runs it in one of three ways:

- in-kernel BPF (OzmaOS). On Linux the host module registers the three
  programs as the operations of a `struct_ops` type (kernel 6.9 or later for
  module-defined types) and exposes the ABI operations as kfuncs; its loader
  maps the `ozma/*` sections onto that type;
- a userspace BPF interpreter or JIT implementing the same 64-bit pointer ABI,
  the default on other supported 64-bit hosts;
- a native codec, where performance requires it.

All three must produce identical carrier octets for identical inputs. A native
codec implements one descriptor digest and is not a new mapping. A host may
offer a digest it can run with the reference program or with a native codec
qualified for that digest. It must not use an unqualified native codec, or a
native codec qualified for another digest.

A native codec is qualified when it matches the reference program on the
descriptor's vectors, rejects every negative case the same way, and produces
identical carrier octets in differential runs over the same inputs, key
material and initial map state. Differential runs are evidence, not proof of
equivalence. The qualification record names the descriptor digest, codec ABI
revision, native build digest, the vector set digest and the reference engine
used.

A host loads a codec only after local admission of that exact descriptor (for
example, a signed and allow-listed digest). Peer offers never cause a load by
themselves.

## Qualification

The descriptor and key-schedule vectors above are the only vectors so far.
Before this profile leaves draft it needs a reference codec, a userspace ABI
implementation, a differential harness that runs a native codec against the
reference program, and vectors of carrier octets for a fixed attachment
secret, sequence and payload. It also needs at least one registered edge
contract: `org.ozma.example-edge/1` is a placeholder, and no usable
descriptor exists until a real edge contract defines what its streams and
message labels mean. A key schedule for non-IP links without TLS bootstrap
remains open. Negative cases must
cover:

- handles: `emit` of an unsealed handle, a handle from another attachment or
  invocation, a handle stored in a map, a program returning while holding a
  handle;
- receive: on an ordered stream, a skipped sequence number accepted and a
  lower or equal one closing the attachment; replay, a duplicate that tries to
  deliver, a message delivered twice, a frame failing authentication,
  reassembly overflow resetting only that stream with
  `OZMA_RESET_FLOW_CONTROL`, a new inbound stream of the receiver's parity, a
  datagram with octets after its sealed body, the forgery limit closing the
  attachment, a reset or abandoned stream receiving octets, and a `decode`
  failure with its effects discarded and open streams reset;
- send: an oversize frame, a seal past either lead limit, a failed seal
  consuming the body and assigning no number, a dropped retained frame never
  retransmitted, `EBUSY` followed by `OZMA_EV_WRITABLE` with no payload offered
  in between (and the frame queued, not discarded, on an ordered stream), an
  ordered-stream queue overflow closing the attachment, an outbound stream of
  the peer's parity rejected, a message `ENOSPC` after a successful seal counted as a
  codec failure, give-up after the maximum retransmissions with the affected
  streams reset by the codec, payload never offered for a reset stream, a
  retained frame released by `ozma_retained_drop` never retransmitted, and a
  failed `encode` or `flush` with open streams reset and the peer told through
  a reset `encode` call;
- descriptors: an unknown code, trailing octets, an invalid template, a
  maximum frame below header plus tag, a retention limit above the replay
  window, retention without direction `03` or without a `flush` program, and
  retransmissions without retention;
- objects: a call to a helper other than the three map helpers, and a `callx`
  instruction;
- keys: two attachments on one connection deriving different flow keys;
- isolation: two attachments using the same descriptor never seeing each
  other's map writes;
- backpressure: an `encode` returning `OZMA_EBUSY` keeping its effects and
  being offered the unconsumed rest of the payload, a flow with no retained
  frames never stalled by the acknowledgement lead limit, a run of unsent
  sequence numbers closing the attachment before it reaches half the range,
  and stream-number exhaustion closing the attachment, a reset-only `encode`
  passing while payload waits, waiting octets dropped when their stream is
  reset, a `decode` not resuming payload while the carrier is busy, and a
  descriptor without `flush` resuming after the carrier becomes writable;
- closing: an octet on the bootstrap channel after READY closing a datagram
  attachment, and the idle timeout closing it;
- distribution: octets whose SHA-256 is not an admitted key never parsed or
  offered, an admitted key without local octets not offered, and no
  descriptor fetched during an attachment;
- limits: a descriptor over the local descriptor size limit never read or
  hashed, an object over the local object size limit rejected when parsing,
  a descriptor with an unregistered `org.ozma.*` edge contract never offered
  or accepted, a keepalive edge contract without `flush` rejected,
  `ozma_flow_param` with an out-of-range flow or unknown key returning
  `EINVAL`, and `OZMA_P_LARGEST_ACKED` on a receive-only flow returning
  `EPERM`;
- engines: identical map helper results in kernel and userspace engines, and
  a `struct_ops` registration of `ozma_seal` (release and acquire in one
  kfunc) accepted by the Linux verifier.
