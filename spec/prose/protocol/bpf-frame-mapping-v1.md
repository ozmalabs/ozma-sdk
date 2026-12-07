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
frame size, and on a datagram carrier one frame fits one datagram.

The ABI keeps payload plaintext off the carrier except inside a sealed body.
It does not hide frame length, timing or flow choice, which a codec can vary.
Local admission of the exact descriptor is the control against a codec that
signals through them.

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
| 2 | Flow count, 1–1024. Flows are numbered from 0 in each direction. |
| 2 | Minimum carrier MTU |
| 2 | Maximum frame size, header plus sealed body; at most the minimum carrier MTU on a datagram carrier |
| 2 | Replay window in frames, 1–4096 |
| 4 | Reassembly bytes per attachment |
| 4 | Map memory bytes |
| 4 | Maximum instruction slots per program |
| 1 + L | Edge contract identifier: length L (1–255), then L octets of UTF-8 |
| 4 | Edge contract revision |
| 1 + T | Header template: length T (1–64), then T octets of template items |
| 4 + E | BPF object: length E, then E octets of ELF |

Initiator and responder roles are those of the bootstrap exchange.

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
flow, a 1200-octet MTU and maximum frame, a 64-frame replay window, 64 KiB
reassembly, 4 KiB map memory, 4096 instruction slots, edge contract
`org.ozma.example-edge/1` revision 1, a template of a 4-octet sequence number
and a body length, and a 4-octet placeholder object `7f454c46`:

```
4f5a4246 01 01 01 03 01 01 0001 04b0 04b0 0040
00010000 00001000 00001000
17 6f72672e6f7a6d612e6578616d706c652d656467652f31 00000001
03 030404 00000004 7f454c46
```

Its key is
`fa9d73a7bece321d303840edf8fc2511b5cd318b243241f40a5997e5fed5b6a5`. The
object is not valid BPF, so a host rejects this descriptor at program
validation.

## BPF object

The object is a little-endian ELF64 file with `e_machine` `EM_BPF` (247) and
BTF. It contains:

- programs in sections `ozma/encode` and `ozma/decode`, each taking one
  context pointer and returning 0 on success;
- instructions from the [RFC 9669](https://www.rfc-editor.org/rfc/rfc9669)
  conformance groups `base32`, `base64`, `divmul32` and `divmul64` only. The
  `atomic32`, `atomic64` and `packet` groups are excluded;
- maps declared through BTF in `.maps`, of array or hash type only, with no
  per-CPU maps. Initial contents come from the object's data sections, or zero;
- calls only to the ABI operations below, declared as BTF external functions
  under their `ozma_` names (kfuncs in Linux). A call to any other function or
  helper rejects the descriptor.

Instruction slots count 8-octet instructions, two for a wide immediate. A host
also rejects a program its verifier cannot prove terminates. Verifier
complexity limits are local and differ between engines; a descriptor one
engine cannot verify is not offered by that host.

## Codec ABI v1

The host owns keys, sequence numbers, replay windows, reassembly, the
retransmission buffer and timers. The codec never sees keys.

| Operation | Contract |
|---|---|
| `payload_read(payload, off, dst, len)` | Copies octets of an outbound payload into program memory. |
| `body_new(flow) -> body` | Starts an empty body plaintext bound to one send flow of this attachment. |
| `body_write(body, src, len)` / `body_append(body, payload, off, len)` | Appends codec octets, or payload octets, to the body. |
| `seal(body) -> sealed` | Consumes the body. Assigns the flow's next sequence number, renders the header and encrypts. Fails if the frame would exceed the maximum frame size. |
| `emit(sealed)` | The only way to send octets to the carrier. Accepts only a handle from `seal` in this attachment. |
| `retain(sealed)` / `ack(flow, seq)` | Hands a sealed frame to host retransmission, and releases it when the peer acknowledges that sequence number. A retransmission repeats the original octets. |
| `plain_read(plain, off, dst, len)` | Copies octets of an authenticated inbound body into program memory. |
| `deliver(plain, off, len, stream, stream_off, fin)` | Passes authenticated octets to the edge consumer at an offset in one of the attachment's streams. The host reassembles in order within the reassembly bound. |
| `flow_param(flow, key)` | Reads negotiated parameters: MTU, role, edge contract revision, flow count. |

**Encode.** The host calls `encode` with an outbound payload handle, its
stream and offset. The codec may build, seal and emit any number of frames.

**Decode.** The host splits carrier input into frames using the template,
recovers the flow and the full sequence number (for a truncated number, the
candidate closest to one more than the largest authenticated number on that
flow, as in [RFC 9000](https://www.rfc-editor.org/rfc/rfc9000) appendix A.3),
checks the replay window, and authenticates and decrypts. A frame that fails
any step is dropped without calling the codec. Otherwise the host calls
`decode` with the plaintext handle, flow and sequence number. The codec
delivers, acknowledges, and may seal and emit frames on a send flow, for
example acknowledgements. When `decode` returns nonzero, the host discards
anything that frame had not yet delivered and reports it. It never falls back
to another mapping.

**Handles.** Every handle belongs to one attachment and is valid only during
the invocation that produced it, except a sealed handle passed to `retain`.
A body belongs to its flow. The host rejects any handle from another
attachment or invocation, and a handle cannot be stored in a map. Map state
belongs to one attachment and is never shared between attachments.

**Determinism.** The host runs one invocation at a time per attachment. Given
the descriptor, key material and the same sequence of invocations from the
initial map state, an encoder emits the same octets and a decoder makes the
same ABI calls. No time, random, CPU-identity or other environment input is
reachable from the ABI.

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

The attachment secret comes from the attachment's authenticated key
agreement, for example a TLS 1.3 exporter with label
`EXPORTER-org.ozma.bpf-frame-mapping/1` and empty context. It must be fresh
for each attachment and known only to the two peers; establishing it is
outside this profile. Sequence numbers start at 0 on each flow and are never
reused. A host closes the attachment before a flow's sequence number would
wrap.

**Key schedule vector.** With attachment secret `000102…1f` (octets 0 to 31)
and the descriptor key from the byte vector above, flow 0 initiator to
responder has key
`1ae3848867bb2c3573698a409b3b1734a33d4dfcc63a19bed4e24d897a487ab6` and nonce
seed `dc609fc97da0120161a926162cfe685b`.

## Execution

The BPF program in the descriptor is the reference implementation of the
mapping. A host runs it in one of three ways:

- in-kernel BPF (OzmaOS);
- a userspace BPF interpreter or JIT implementing the same ABI, the default
  on other hosts;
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

The descriptor byte vector above is the only vector so far. Before this
profile leaves draft it needs a reference codec, a userspace ABI
implementation, a differential harness that runs a native codec against the
reference program, and vectors of carrier octets for a fixed attachment
secret, sequence and payload. Negative cases must cover `emit` of an unsealed
handle, a handle from another attachment or invocation, a handle stored in a
map, replay, an oversize frame, a frame failing authentication, a `decode`
failure, reassembly overflow, and descriptors with an unknown code, trailing
octets or an invalid template.
