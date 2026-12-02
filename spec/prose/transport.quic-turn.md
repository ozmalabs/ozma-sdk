# QUIC/TURN first-class transport — specification

Status: approved direction, 2026-12-02 (added as execution step 5).
Related: `api-ir-assessment.md`, `protocol.proto-completion.md`, `sdk.ozma-sdk.md`.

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

R6 **Observability.** Per-candidate RTT/loss/jitter, selected path, relay usage,
allocation refreshes, fallback reason. Exposed in diagnostics and controller
events.

R7 **Compatibility.** Wire protocol unchanged; control remains transport-
neutral; older peers use the JSON offer and direct paths; TURN is additive.
The SDK publishes the candidate/relay schema and conformance vectors.

## 4. Design

### 4.1 Wire model (SDK, next proto change)

`transport.proto` additions (numbers reserved for the next schema bump):

- `TransportCandidate { kind, mode, endpoint, priority, expires_at,
  certificate_fingerprint, relay }`
- `TurnRelay { server, realm, nonce, username, credential, transport, ttl }`
- `TransportDescriptor` gains `repeated TransportCandidate candidates` and an
  optional `TurnRelay relay`.
- `SessionOffer` gains candidate list and expiry; credentials are scoped to the
  session and never repeated in events.

`TransportKind` enum: `HOST`, `SERVER_REFLEXIVE`, `RELAY`.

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

### 4.4 Kernel QUIC

- Detection is a probe (socket + `IPPROTO_QUIC` / platform equivalent), cached
  per process.
- The backend implements the same `QuicBackend` as quinn: connect/accept,
  streams/datagrams, ALPN, certificates, close codes.
- Feature-gated build; CI job runs the userspace backend always and the kernel
  backend when the host supports it.
- Benchmarks gate the default: kernel only becomes default after it matches
  userspace on correctness and beats it on CPU/latency.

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
