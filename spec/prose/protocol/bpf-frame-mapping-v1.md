# BPF frame mapping v1 (draft)

Ozma has no fixed frame format. Peers agree a mapping per attachment with the
[mapping bootstrap](mapping-bootstrap-v1.md); this profile defines one kind of
mapping whose frame codec is a BPF program. The descriptor carries the program,
so the bootstrap key (SHA-256 of the descriptor octets) pins the exact codec
bytes both peers will run. The layout of frames is whatever that program
emits. What stays fixed is the codec ABI below: the operations a codec may call
and the guarantees the host gives it.

This profile defines no frame header, field order or flow encoding. A
descriptor is not a grant, and a digest does not justify fetching or loading
an untrusted program.

## Descriptor

The descriptor is an immutable octet string. It must fix:

- profile `ozma.bpf-frame-mapping/1` and the codec ABI revision it targets;
- the edge contract and revision it carries, endpoint roles and direction;
- the carrier class it requires (datagram or ordered stream), the minimum
  carrier MTU, and whether the codec segments frames itself;
- one BPF ELF object with BTF, containing an `encode` and a `decode` program and
  any map declarations;
- the AEAD suite and key schedule reference the codec uses through the ABI;
- resource bounds: maximum frame size, reassembly bytes, map memory and
  instruction count. A host rejects a codec it cannot run within these bounds.

Two descriptors with the same intended behaviour but different octets are
different mappings.

## Codec ABI v1

A codec sees plaintext only between `open` and `seal`, and never sees keys.
The host owns flow state, keys, replay windows, retransmission buffers and
timers; the codec decides layout and per-frame choices.

| Operation | Contract |
|---|---|
| `seal(flow, plaintext, aad) -> sealed` | AEAD-encrypts under the flow's current send key and nonce. Returns an opaque sealed handle. |
| `emit(sealed)` | The only way a codec can send octets to a carrier. It accepts only a handle produced by `seal` for the same flow, so plaintext egress is unrepresentable. |
| `open(flow, frame, aad) -> plaintext` | Authenticates and decrypts. Returns a plaintext handle only on success, after the host's replay check. |
| `deliver(plaintext, stream)` | Passes authenticated payload to the flow's consumer. |
| `retain(flow, sealed, seq)` / `ack(flow, seq)` | Hands a frame to host-owned retransmission and releases it. The host times and resends; the codec does not schedule. |
| `flow_param(flow, key)` | Read-only access to negotiated parameters (MTU, roles, revision). |

Encoders and decoders must be deterministic given their inputs and map state.
A decoder that cannot parse a frame drops it; it must not fall back to another
mapping or deliver unauthenticated bytes.

## Execution

The BPF program in the descriptor is the reference implementation of the
mapping. A host runs it in one of three ways:

- in-kernel BPF (OzmaOS);
- a userspace BPF interpreter or JIT implementing the same ABI (the default on
  other hosts);
- a native codec, where performance requires it.

A native codec is an implementation of a specific descriptor digest, not a new
mapping. It is offered under that digest only after it is qualified against the
reference program: identical carrier octets for the descriptor's vectors and for
differential runs over the same inputs, key material and nonces, and identical
rejection of every negative case. A host must not offer a digest whose native
codec is unqualified, and must not substitute a native codec for a different
digest. All three must produce identical carrier octets for identical inputs. A host loads a codec only
after local admission of that exact descriptor (for example, a signed and
allow-listed digest). Peer offers never cause a load by themselves.

## Qualification

No byte vectors yet. Before this profile leaves draft it needs: a reference
codec, a userspace ABI implementation, a differential harness that runs a
native codec against the reference program, vectors of carrier octets for a fixed
key, nonce and payload, and negative cases for `emit` of unsealed data, replay,
oversize frames and decoder failure.
