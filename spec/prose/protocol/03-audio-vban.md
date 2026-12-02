# 03 — Audio Transport: VBAN (Uncompressed PCM)

**Protocol-Version:** 0.1
**Transport:** UDP unicast / multicast
**Default port:** 6980 (both sides — VBAN standard)

---

## Overview

VBAN (VB-Audio Network) is an open UDP-based protocol for uncompressed PCM
audio transport.  It is used as the primary audio path for:

- Node → Controller: audio captured from the host PC's UAC output (what the
  host is playing)
- Controller → Node: microphone feed from the Controller's local mic (or a
  Room Mic) being relayed to the host PC's UAC input

VBAN is chosen because:
- Extremely simple — 28-byte header + raw PCM
- Sub-millisecond additional latency at small buffer sizes
- Multiple implementations available; interoperates with vban_emitter/receptor
  tools on Linux

---

## Packet format

VBAN packets are standard; this section documents the subset Ozma uses.

```
Offset  Size  Field
──────────────────────────────────────────────────────────
0       4     VBAN header magic: 0x4E414256 ("VBAN" in LE)
4       1     VBAN sub-protocol + sample rate index
5       1     Number of samples per frame minus 1 (0–255)
6       1     Number of channels minus 1 (0–255)
7       1     Data format (bits per sample + int/float flag)
8       16    Stream name (ASCII, null-padded)
24      4     Frame counter (uint32, little-endian, wraps)
28      …     PCM audio data (interleaved channels)
```

### Sample rate index (byte 4, bits 0–4)

| Index | Rate (Hz) |
|---|---|
| 1 | 22050 |
| 3 | 44100 |
| 5 | **48000** ← Ozma default |
| 7 | 96000 |

Byte 4 bits 5–7 are the sub-protocol.  Ozma uses sub-protocol 0 (PCM audio).

### Data format byte (byte 7)

| Value | Format |
|---|---|
| `0x01` | INT16 (signed 16-bit) |
| `0x03` | INT32 |
| `0x05` | FLOAT32 |

Ozma default: `0x01` (INT16).

---

## Ozma stream naming convention

| Stream name | Direction | Content |
|---|---|---|
| `ozma-play-<nodeid>` | Node → Controller | Host PC audio playback |
| `ozma-mic-<nodeid>` | Controller → Node | Microphone feed to host |
| `ozma-room-<micid>` | Room Mic → Controller | Room mic pickup |

`<nodeid>` is the last 4 hex digits of the node's MAC address.

---

## Channel configuration

### Stereo (default, V0.3+)

| Setting | Value |
|---|---|
| Channels | 2 (stereo) |
| Sample rate | 48000 Hz |
| Bit depth | INT16 |
| Samples per packet | 256 |
| Packet size | 28 + 256 × 2 × 2 = **1052 bytes** |
| Packet rate | 48000 / 256 = **~187.5 packets/s** |
| Bandwidth per stream | ~1.6 Mbps |
| Added latency at 256 samples | 256/48000 × 1000 = **5.3 ms** |

### Surround (V0.3+, optional)

VBAN supports up to 256 channels.  Ozma surround modes:

| Mode | Channels | BW/stream |
|---|---|---|
| 5.1 | 6 | ~4.8 Mbps |
| 7.1 | 8 | ~6.1 Mbps |

Channel order follows the USB Audio Class (UAC2) convention:
FL, FR, FC, LFE, RL, RR [, SL, SR for 7.1].

Surround is negotiated via the control API; nodes that don't support it fall
back to stereo.

---

## Routing (Controller side — Pipewire)

```
Node A play stream ──► Pipewire source "ozma-node-a"
Node B play stream ──► Pipewire source "ozma-node-b"
                                │
                    active-node ▼ selector (Wireplumber rule)
                                │
                    Controller speakers / headphones
                                │
                    (optional: always-on mix for notifications)

Controller microphone ──► Pipewire sink "ozma-mic-active"
                                │
                    active-node ▼ selector
                                │
                       Node mic VBAN stream ──► node UAC input
```

Audio follows focus: when the active node changes, Wireplumber rules reroute
the active source and sink automatically.  The rule is:
```
node.name == "ozma-node-{active}" → link to default sink
```

---

## Buffer sizing recommendations

| Use case | Samples | Latency |
|---|---|---|
| Voice/conferencing | 512 | 10.7 ms |
| Music listening | 256 | 5.3 ms |
| Low-latency monitoring | 128 | 2.7 ms |

The Controller Pipewire quantum should match the VBAN packet size to avoid
resampling artefacts.
