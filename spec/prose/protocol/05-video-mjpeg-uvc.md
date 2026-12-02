# 05 — Video Transport: MJPEG/UVC (Camera Feed)

**Protocol-Version:** 0.1
**Transport:** UDP unicast, Controller → active Node
**Default port:** 7332 (node side)

---

## Overview

The Controller captures from a locally-attached USB camera (or OBS virtual
camera), encodes frames as MJPEG, and sends them to the active node over UDP.
The node feeds the MJPEG data into its USB UVC gadget.  The host PC sees a
standard USB webcam — no drivers required.

```
Controller webcam
       │
       ▼
   OBS / V4L2 capture
       │  (MJPEG encode via libturbojpeg)
       ▼
   UDP → port 7332 on active node
       │
       ▼
   Node UVC gadget (bulk transfer)
       │
       ▼
   Host PC: "USB Camera" in Zoom, Teams, OBS, etc.
```

---

## Ozma MJPEG datagram format

Each UDP datagram carries one complete MJPEG frame (or a chunk of one).

### Single-datagram mode (default, frames ≤ 62000 bytes)

Most 720p MJPEG frames at moderate quality are 15–60 KB.  These fit in one
UDP datagram.

```
Offset  Size  Field
─────────────────────────────────────────────────
0       2     Sequence number (uint16, big-endian) — wraps at 65535
2       …     MJPEG frame data (raw JPEG bytes, starts with 0xFF 0xD8)
```

The node uses the sequence number to detect duplicates and dropped frames.

### Multi-datagram mode (frames > 62000 bytes)

Reserved for future use (4K MJPEG).  Not implemented in V0.6.

---

## Frame rate and resolution

| Mode | Resolution | Max FPS | Notes |
|---|---|---|---|
| Default | 1280×720 | 30 | All standard nodes |
| High | 1920×1080 | 30 | Nodes with faster CPUs |
| Low | 640×360 | 30 | Bandwidth-constrained links |

Frame rate and resolution are configured per scenario via the Control API.
The node does not transcode — it passes MJPEG bytes directly to the UVC gadget.
Resolution changes require the Controller to send frames at the new resolution;
the UVC descriptor must advertise the new resolution (firmware update required
to add new frame descriptors).

---

## MJPEG encoding parameters (Controller side)

| Parameter | Value |
|---|---|
| Encoder | libturbojpeg (SIMD-accelerated) |
| Pixel format | YUV420 → JPEG |
| Quality | 70–85 (configurable per scenario) |
| Chroma subsampling | 4:2:0 |
| Target bandwidth | 15–30 Mbps (well within 1 Gbps isolated LAN) |

---

## UVC gadget interface (Node side)

The node presents a UVC 1.1 device with bulk transfer mode.
See the tinynode repo for implementation details.

### USB descriptor summary

| Item | Value |
|---|---|
| bInterfaceClass | 0x0E (Video) |
| bInterfaceSubClass | 0x02 (Video Streaming) |
| Transfer type | Bulk IN |
| Max packet size | 512 bytes (HS) |
| Format | VS_FORMAT_MJPEG |
| Frame index 1 | 1280×720, 30fps |

### UVC payload framing

MJPEG bytes are split into 512-byte USB bulk transactions.  Each transaction
carries a 2-byte UVC payload header followed by up to 510 bytes of MJPEG data.

```
byte 0: bHeaderLength = 0x02
byte 1: bmHeaderInfo
  bit 0: FID — Frame ID, toggles with each new frame
  bit 1: EOF — End of Frame, set on the last packet of a frame
  bits 2–7: 0 (no PTS/SCR in this implementation)
bytes 2+: MJPEG data (up to 510 bytes)
```

The UVC host driver reassembles packets into complete frames using the FID and
EOF bits.  A change in FID marks the start of a new frame even if EOF was not
received (handles dropped last packets).

---

## Error handling

| Condition | Controller action | Node action |
|---|---|---|
| UDP packet loss | Next frame arrives normally; host sees a skipped frame | Ignore; wait for next frame |
| Node not streaming (UVC not enabled) | Continue sending; frames are silently dropped | `uvc_is_streaming()` returns 0; discard packet |
| Frame too large (> 62000 bytes) | Lower quality setting; log warning | Drop and log |
| Node queue full (back-pressure) | Rate-limit to measured node throughput | N/A |

---

## Why MJPEG, not H.264

Host support for H.264 over UVC is inconsistent:
- Windows: partial Media Foundation support
- macOS: not supported in most apps via getUserMedia
- Linux (Zoom, Teams, Chrome): typically won't negotiate H.264 from UVC

MJPEG is universally supported by every application on every OS without
configuration.  The Controller can encode 720p MJPEG in < 1 ms per frame
on a modern x86 host (libturbojpeg + SIMD), so the CPU cost is negligible.

H.264/H.265 UVC passthrough is reserved as a future extension (the node
UVC descriptor can advertise both formats).
