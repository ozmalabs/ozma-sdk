# 04 — Audio Transport: Opus (Compressed)

**Protocol-Version:** 0.1
**Transport:** RTP over UDP unicast
**Default port:** 7340 (both sides)

---

## Overview

Opus is a lossy audio codec optimised for both speech and music at low
bitrates.  The Ozma Opus transport is an alternative to VBAN for scenarios
where bandwidth is constrained (e.g., a WiFi Room Mic, or a future WAN
bridge between sites).

On the isolated gigabit LAN, VBAN is preferred because it has zero decoding
latency.  Opus is used when:

- The audio source is a Room Mic on WiFi (WiFi variant)
- A future scenario streams audio across a WAN link
- A node with a very slow CPU cannot buffer for VBAN but can decode Opus on
  the fly (unlikely on current hardware but spec'd for completeness)

---

## Codec parameters

| Parameter | Value | Notes |
|---|---|---|
| Codec | Opus (RFC 6716) | libopus 1.3+ |
| Sample rate | 48000 Hz | Opus always works at 48 kHz internally |
| Channels | 1 (mono) or 2 (stereo) | Negotiated at session start |
| Bitrate | 32–128 kbps | Default 64 kbps stereo, 32 kbps mono |
| Frame size | 20 ms (960 samples) | Balances latency vs. efficiency |
| Complexity | 5 (default) | 0–10; lower = less CPU, lower quality |
| FEC | Enabled | Opus inband FEC for packet loss up to ~5% |
| DTX | Enabled | Discontinuous transmission; drops silent frames |
| Application mode | VOIP for speech, AUDIO for music | Set per scenario |

---

## RTP encapsulation (RFC 7587)

Opus packets are wrapped in RTP.  Ozma uses a minimal RTP header (12 bytes):

```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
├─┬─┬───┬─┬─────────┼───────────────────────────────────────────┤
│V│P│ X │C│  PT=111 │           sequence number                 │
├─────────────────────────────────────────────────────────────────┤
│                        timestamp (48 kHz clock)                 │
├─────────────────────────────────────────────────────────────────┤
│                      SSRC (random, fixed per session)           │
├─────────────────────────────────────────────────────────────────┤
│                   Opus payload …                                │
└─────────────────────────────────────────────────────────────────┘
```

| Field | Value |
|---|---|
| V | 2 |
| P, X, CC | 0 |
| PT | 111 (dynamic, matches GStreamer/WebRTC convention for Opus) |
| Timestamp | 48000 Hz clock, increments by frame size (960 per 20 ms frame) |
| SSRC | Random 32-bit, chosen at session start, constant for session lifetime |

RTCP is not used on the isolated LAN.

---

## Session establishment

Opus sessions are established out-of-band via the Control API (spec 07).
The negotiated parameters are returned in the session start response:

```json
{
  "codec":    "opus",
  "pt":       111,
  "rate":     48000,
  "channels": 2,
  "bitrate":  64000,
  "fec":      true,
  "dtx":      true,
  "ptime":    20
}
```

No SDP or SIP is used; the control API handles all negotiation.

---

## Stereo surround via Opus multistream

For surround audio over Opus, the Opus multistream API (RFC 7845) is used.
Up to 8 channels (7.1) can be encoded in a single Opus multistream packet.
Ozma multistream parameters:

| Mode | streams | coupled_streams |
|---|---|---|
| Stereo | 1 | 1 |
| 5.1 | 4 | 2 |
| 7.1 | 6 | 2 |

Channel mapping follows the Vorbis convention (same as UAC2).

---

## Latency budget

| Component | Latency |
|---|---|
| Opus encoder frame size (20 ms) | 20 ms |
| Opus encoder look-ahead | 6.5 ms |
| Network transit (LAN) | < 0.5 ms |
| Opus decoder delay | ~2.5 ms |
| Jitter buffer (min, LAN) | 1 packet = 20 ms |
| **Total (LAN)** | **~50 ms** |

For voice this is acceptable.  For music or low-latency monitoring, use VBAN.

---

## Jitter buffer

On the receiving side, a jitter buffer of 1–3 packets (20–60 ms) is
maintained.  On the isolated LAN, 1 packet is sufficient.  For WiFi Room
Mics, 2–3 packets are recommended.  The buffer depth is configurable via
the Control API.
