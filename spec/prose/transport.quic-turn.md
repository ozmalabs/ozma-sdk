# QUIC/TURN first-class transport — specification

Status: approved direction, 2026-12-02 (added as execution step 5).
Related: [SDK protocol conventions](../proto/README.md).

## 1. Why

QUIC is already the native transport, but it is treated as one implementation
detail among several. Kernel QUIC is coming, and NAT traversal only exists for
the WebRTC helper (STUN/TURN via `iceServers`). That leaves the native path
without a relay story and makes the transport layer depend on whichever QUIC
library is linked.

Decision: **QUIC and TURN are first-class transports** — advertised,
negotiated, selected, measured and relayed like any other path. Userspace QUIC
today; kernel QUIC when the platform exposes it; TURN relay whenever a direct
path fails.

## 2. Current state

- Native QUIC: `ozma-transport` `quic` feature (quinn + rustls + rcgen), ALPN
  `ozma/1`, per-session certificate pinning; WebTransport via `wtransport`.
- Director tiers: loopback → **QUIC** → UDP/RTP → TCP-interleaved →
  Unix/SSH → **relay** → HLS (`ozma-transport/src/director.rs:192-198`).
- Relay exists as a descriptor (`TransportMode::Relay`) but there is **no TURN
  client**; nothing allocates or refreshes a relay.
- STUN/TURN only appears in the controller's WebRTC `iceServers` config
  (`controller/config.py:11-42`), consumed by the external GStreamer helper.
- No candidate gathering (host/srflx/relay), no ICE-lite, no NAT type
  detection, no relay credentials in the native session offer.
- No kernel QUIC backend or detection.

## 3. Requirements

R1 **QUIC is always a candidate when usable.** A node advertises
`transport.quic` with endpoint, ALPN, certificate fingerprint and expiry; the
director prefers it. Sessions never require JSON control to use QUIC.

R2 **TURN is a first-class relay.** Native TURN allocation over UDP, TCP and
TLS; long-term credentials; permissions and channel binding; refresh and
expiry; typed errors. A relay candidate is advertised in the session offer only
when an allocation succeeded.

R3 **Candidate model.** Host, server-reflexive (STUN) and relay candidates with
priority, mode, expiry and fingerprint. The controller/director selects a path
and records why ("direct QUIC, 12 ms" / "TURN relay, 48 ms").

R4 **Kernel QUIC backend.** A `QuicBackend` trait with `userspace` (quinn) and
`kernel` implementations. Auto-detect kernel support, fall back silently, and
produce identical wire framing and ALPN. No kernel-specific types on the wire.
Selection is explicit: `OZMA_QUIC_BACKEND=auto|userspace|kernel`.

R5 **Security.** TLS 1.3 only; certificate pinning unchanged; TURN credentials
short-lived, per-session, HMAC-based, never logged or serialized in events;
relay quotas and abuse limits; no open relay; consent/privacy unchanged.

For the Ozma hybrid QUIC security profile, the TLS 1.3 key-exchange group MUST be
`X25519MLKEM768` ([RFC 10024](https://www.rfc-editor.org/rfc/rfc10024.html)), with no classical key-exchange fallback. This
applies to native QUIC sessions, WebTransport, and QUIC mesh tunnels using that
profile. A QUIC implementation MUST fail the handshake when the peer offers
only classical groups; it MUST NOT silently downgrade. Certificate pinning,
mesh CA validation, and client identity checks continue to authenticate peers:
hybrid key exchange does not replace those checks. Ed25519 or ML-DSA signatures
and encrypted storage are separate controls and do not make a transport's key
exchange hybrid. This requirement does not apply to WebRTC DTLS or WireGuard,
which have separate transport profiles.

A conforming implementation proves its profile by asserting the exact enabled
key-exchange group list, completing a real handshake with a conforming peer,
and rejecting a correctly authenticated classical-only peer before application
admission. If the QUIC stack does not expose the negotiated group, do not report
it as runtime telemetry; report the configured profile and handshake result.

R6 **Observability.** Per-candidate RTT/loss/jitter, selected path, relay usage,
allocation refreshes, fallback reason. Exposed in diagnostics and controller
events.

R7 **Compatibility.** Wire protocol unchanged; control remains transport-
neutral. Older JSON offers and direct paths can be used only when their
endpoint policy is known and satisfies the required security profile. An
endpoint binds its required profile through authenticated configuration.
For this draft, configure the exact profile in the authenticated peer policy
bound to the expected peer certificate identity and session or link; no
discovery or wire advertisement establishes it. If a client requires hybrid
without an advertised profile, it can still attempt the hybrid-only handshake
with the expected authenticated peer. A classical-only handshake fails closed.
TURN is additive.
The SDK publishes the candidate/relay schema and conformance vectors.

R8 **QUIC mesh tunnels are a WireGuard alternative.** The mesh overlay must be
carriable over QUIC, not only WireGuard, so nodes without a WG kernel module,
locked-down hosts, or networks that block WG/UDP 51820 can still join. The
controller advertises both transports; peers select one per link; the overlay
addresses, routes, DNS and policy are identical. WG remains the default where
available; QUIC tunnel is selectable (`auto|wg|quic`) and is the fallback when
WG is unavailable.

## 4. Design

### 4.1 Wire model

[`transport.proto`](../proto/ozma/v1/transport.proto) defines:

- `TransportCandidate { kind, mode, endpoint, priority, expires_at,
  certificate_fingerprint, relay }`
- `TurnRelay { server, realm, nonce, username, credential, transport, ttl }`
- `TransportDescriptor` carries candidates. Relay details are on the candidate
  (`relay`, field 7), not the descriptor.
- `SessionOffer` gains candidate list and expiry; credentials are scoped to the
  session and never repeated in events.

`TransportCandidateKind` uses the `TRANSPORT_CANDIDATE_KIND_` prefix.

### 4.2 Crates

- `ozma-turn` (new): allocation state machine, permissions, channel bind,
  refresh/retransmit, typed errors, no async runtime assumptions beyond tokio.
- `ozma-transport`: `QuicBackend` trait; `quinn` adapter; `kernel` adapter
  behind a feature; candidate gathering; director integration.
- `ozma-node`: advertise candidates, allocate on demand, bind relayed QUIC,
  expose metrics.
- `ozma-client-core`: try candidates in priority order, fall back, report the
  selected path.

### 4.3 Selection

Order: loopback → direct QUIC (host/srflx) → QUIC over TURN → UDP/RTP → TCP
interleaved → HLS. The director measures each candidate once, then keeps the
winner for a stability window. A failed candidate is demoted for the session;
a lost path triggers re-selection without changing session state semantics.
When the session requires hybrid, filter this order to authenticated QUIC
candidates that enforce the required group before probing or re-selection.
This applies to loopback and relayed paths as well. Failure or loss of the
last eligible path leaves the session unavailable; UDP/RTP, TCP interleaved,
and HLS are ineligible under this policy.

### 4.4 Kernel QUIC

- Detection is a probe (socket + `IPPROTO_QUIC` / platform equivalent), cached
  per process.
- The backend implements the same `QuicBackend` as quinn: connect/accept,
  streams/datagrams, ALPN, certificates, close codes.
- Feature-gated build; CI job runs the userspace backend always and the kernel
  backend when the host supports it.
- Benchmarks gate the default: kernel only becomes default after it matches
  userspace on correctness and beats it on CPU/latency.

### 4.5 QUIC mesh tunnels (WireGuard alternative)

- `ozma-mesh` gains a `MeshTransport` abstraction (`WireGuard`, `QuicTunnel`)
  over the existing dataplane/route layer. The `10.200.0.0/16` addressing,
  routes, DNS and policy are transport-independent.
- Encapsulation: **MASQUE CONNECT-IP (RFC 9484)** over HTTP/3 where the peer
  supports it; a compact IP-over-QUIC-datagram fallback for constrained nodes.
  CONNECT-UDP (RFC 9298) is used for UDP flows that must not be tunnelled as
  IP. No custom crypto: QUIC/TLS 1.3 using the Ozma hybrid QUIC security profile, with mesh-CA
  certificates and pinning.
- Identity: the existing mesh Ed25519/CA identities authenticate the QUIC
  handshake (mTLS). WireGuard keys are not reused for QUIC.
- NAT traversal: the QUIC tunnel uses the same candidate/TURN machinery as
  sessions, so a relayed tunnel is possible when direct QUIC fails.
- MTU: inner MTU 1280 or lower; MSS clamping and PMTUD; QUIC DATAGRAM payload
  limits are enforced by the backend trait.
- Selection: `OZMA_MESH_TRANSPORT=auto|wg|quic` (default `auto`: WG when both
  peers support it, QUIC tunnel otherwise). For a link requiring hybrid,
  `auto` selects only hybrid QUIC and explicit `wg` is a policy conflict.
  Failure leaves the link unavailable. Never run both to the same peer;
  a switch drains the old transport before removing routes.
- Controller/Connect: advertise `mesh.transports=wg,quic`; the Connect relay
  tunnel and `ozma-client` connect tunnel gain a QUIC backend so clients do
  not need a WG module either.
- WireGuard remains supported indefinitely; QUIC tunnels are additive, not a
  removal.

Q2b implementation status (2026-12): the schema, direct QUIC mesh link,
userspace transport selection, optional mesh CA identities and rotation, and
TURN-relayed QUIC dataplane are implemented in the Ozma runtime. The compact,
length-bounded IP-over-QUIC DATAGRAM path uses ALPN `ozma-mesh/1`; it is the
current dataplane, not MASQUE CONNECT-IP/CONNECT-UDP. Direct and fake-relay
two-endpoint tests run without WireGuard. CA mode validates the issuing CA and
expected node-ID SAN; explicit fingerprint pinning remains available when no
CA is configured. Listener/connector identity rotation reloads without peer
re-pinning. See the Ozma repository's
[`docs/protocols.md`](https://github.com/ozmalabs/ozma/blob/main/docs/protocols.md) and
[`docs/plan-execution-status.md`](https://github.com/ozmalabs/ozma/blob/main/docs/plan-execution-status.md) for
the verified implementation details.

The Linux `ozma-client connect-account tunnel --tunnel-transport auto|wg|quic`
path also supports the optional routed QUIC mode, using a TUN and host routes;
it requires host privileges and is not the no-admin remote-service alpha path.
The Connect server still needs to issue relay credentials/configuration,
distribute CA trust/revocation policy, and authorize relay peers. Cross-relay
permission signalling and live two-node failover remain open. The broader
transport roadmap still includes MASQUE, production candidate signaling,
TCP/TLS TURN, kernel backend implementation and browser candidate reuse.

## 5. Phases

Q0 — schema and spec (SDK)
- Add candidate/relay messages to `transport.proto`; publish the transport prose
  in `sdk/spec/prose`; bump the SDK tag and submodule.

Q1 — TURN client and candidates
- `ozma-turn`, candidate model, allocation lifecycle, director integration,
  session offer fields. Unit tests with a fake TURN server.

Q2 — controller and credentials
- Controller/Connect issue short-lived TURN credentials; `OZMA_TURN_SERVERS`;
  session offer includes relay only after allocation; metrics/events.

Q2b — QUIC mesh tunnels (WG alternative; runtime base implemented)
- [x] `MeshTransport`/`MeshLink`, direct userspace QUIC tunnel, identity
  pinning and optional mesh-CA certificate validation/rotation.
- [x] QUIC-over-TURN fallback and a no-direct-path fake-relay test; QUIC-only
  selection and single-active-link guard.
- [x] Optional Linux client QUIC routed tunnel. This is admin/TUN dependent
  and does not satisfy the separate no-admin service-channel alpha gate.
- [ ] Connect-issued relay credentials and CA trust/revocation distribution,
  peer permission signaling, and live two-node failover.
- [ ] MASQUE CONNECT-IP/CONNECT-UDP, PMTUD/large-packet acceptance and
  WG↔QUIC live failover.

Q3 — kernel QUIC backend
- `QuicBackend` trait, quinn adapter, kernel probe/adapter, feature flag,
  fallback tests.

Q4 — WebTransport/WebRTC reuse
- Browser sessions consume the same candidates; the GStreamer helper's
  `iceServers` path either reuses controller-issued TURN credentials or is
  documented as a separate compatibility path.

Q5 — hardening and benchmarks
- NAT matrix (full cone, symmetric, UDP-blocked), IPv6, MTU/PMTUD, long-haul
  loss, relay quotas, abuse tests, load tests.

## 6. Acceptance criteria

- [ ] A native QUIC session completes through a TURN relay with no direct path
      (coturn container, simulated NAT) in CI.
- [ ] Session offers carry host/srflx/relay candidates with expiry; the
      director reports the selected path and reason.
- [ ] TURN credentials are short-lived, scoped, and absent from logs/events.
- [ ] Kernel QUIC backend runs the same session tests when available and falls
      back to userspace otherwise; wire compatibility is proven by the existing
      golden vectors.
- [ ] UDP-blocked network falls back to TCP/TLS TURN or TCP-interleaved
      without a protocol change.
- [ ] Metrics expose candidate type, RTT/loss, relay usage and fallback reason.
- [x] A mesh link forms over a QUIC tunnel with no WireGuard module present;
      the overlay address/route/DNS behaviour is identical to WG.
- [x] QUIC tunnel works through a fake TURN relay when direct QUIC is blocked;
      production Connect-issued relay authorization remains open.
- [ ] QUIC tunnel works through TURN when direct QUIC is blocked, and falls
      back from WG without dropping the overlay route indefinitely.
- [x] `OZMA_MESH_TRANSPORT=auto|wg|quic` selects the expected transport; both
      are never active to the same peer at once.
- [ ] MTU/PMTUD tests pass at 1280 and lower; no black-hole on large packets.
- [ ] Docs and SDK prose describe the candidate model and relay setup.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Kernel QUIC API churn | `QuicBackend` trait; userspace remains default until benchmarks/correctness pass |
| TURN operational cost | Prefer direct; relay only on failure; quotas; per-session TTL |
| Credential leakage | Short-lived HMAC credentials; never serialize in events/logs; SDK redaction tests |
| UDP blocked entirely | TURN over TCP/TLS and TCP-interleaved fallback |
| MTU/PMTUD differences in kernel QUIC | Datagram size limits in the backend trait; conformance vectors |
| Two QUIC stacks drift on framing | Shared `ozma-transport` framing tests against both backends |
| Browser path diverges | Same candidate model; WebTransport consumes the offer unchanged |
| MASQUE/CONNECT-IP implementation maturity | Prefer a vetted library; keep the compact fallback behind the same `MeshTransport` trait; conformance tests |
| MTU black holes in the QUIC tunnel | Enforce inner MTU 1280 or lower, MSS clamping, PMTUD probes; test with large payloads |
| WG and QUIC tunnel both active to one peer | Selection is per link; drain before route swap; assert single active transport in tests |
| Kernel QUIC absent on non-Ozma OS | Userspace backend remains the fallback; capability advertised, never assumed |
