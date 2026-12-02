# 06 — Video Transport: H.265 Screen Capture (Video Node)

**Protocol-Version:** 0.1
**Transport:** RTP/UDP (video) + TCP (control)
**Ports:** 47984/tcp, 47989/tcp, 48010/tcp, 48100/udp, 48200/udp

---

## Overview

The Video Node (Orange Pi 5 or equivalent RK3588 board) captures the host
PC's screen via an HDMI capture dongle, encodes it in H.265 using the RK3588
hardware encoder, and streams it to the Controller for display.

This is the high-quality KVM path: 4K/60, hardware encoding, < 20ms glass-to-glass.

```
Host PC ──HDMI──► Capture dongle (USB 3.0, HDMI 2.0)
                       │
                       ▼ V4L2 capture, YUV420 / MJPEG raw
               Video Node (RK3588)
                       │ MPP hardware H.265 encode
                       ▼ RTP/UDP → Controller
               Controller display window
```

---

## Streaming stack

The Video Node runs [Sunshine](https://github.com/LizardByte/Sunshine) as the
streaming server.  The Controller connects as a Moonlight-compatible client.

Sunshine is chosen because:
- Open source, actively maintained
- Supports RK3588 MPP hardware encoding (H.265, H.264, AV1 roadmap)
- Low latency mode designed for gaming KVM use cases
- Client SDKs available for embedding in the Controller daemon
- Protocol is well-documented via the Moonlight project

---

## Sunshine configuration (Video Node)

The Sunshine instance on the Video Node is configured to capture from the
HDMI capture device rather than the local framebuffer.

Key `sunshine.conf` settings:

```ini
# Capture the HDMI input device
capture = v4l2
adapter_name = /dev/video0   # adjust to actual capture device

# Hardware encoding via Rockchip MPP
encoder = vaapi              # or: mpp (if Sunshine supports it directly)
vaapi_device = /dev/dri/renderD128

# Video settings
min_fps_factor = 1
max_fps = 60

# Network — bind to isolated LAN interface only
address = 10.0.100.11        # node's static IP
port = 47989

# Audio — disabled on Video Node (audio handled by VBAN/Opus path)
audio_sink = ""

# Encryption — relaxed for isolated LAN
encryption_mode = opportunistic
```

### V4L2 capture pipeline

```sh
# Verify capture device
v4l2-ctl --device=/dev/video0 --list-formats-ext

# Expected: MJPEG or YUYV at up to 4K/60
# Recommended: request YUYV for uncompressed input to the encoder
```

---

## Protocol: Moonlight/GameStream wire format

The Controller connects to the Video Node using the Moonlight client protocol
(GameStream, reverse-engineered and open-sourced by the Moonlight project).

### Connection sequence

```
Controller                          Video Node (Sunshine)
    │                                       │
    │── HTTPS GET /serverinfo ─────────────►│
    │◄─ 200 {uniqueid, appversion, …} ──────│
    │                                       │
    │── HTTPS GET /pair?... ───────────────►│  (pairing, first time only)
    │◄─ 200 {paired: 1} ───────────────────│
    │                                       │
    │── HTTPS GET /applist ────────────────►│
    │◄─ 200 [{id: 1, title: "Desktop"}] ───│
    │                                       │
    │── HTTPS GET /launch?appid=1&... ─────►│
    │◄─ 200 {sessionUrl0: …} ──────────────│
    │                                       │
    │── RTSP DESCRIBE rtsp://…/streamid=… ─►│  (48010/tcp)
    │◄─ SDP with video/audio track info ───│
    │                                       │
    │── RTSP SETUP (video track) ──────────►│
    │── RTSP SETUP (audio track) ──────────►│
    │── RTSP PLAY ─────────────────────────►│
    │                                       │
    │◄══ RTP video (H.265) UDP 48100 ══════│  (continuous)
    │◄══ RTP audio UDP 48200 ══════════════│  (if enabled)
    │                                       │
    │── RTSP TEARDOWN ─────────────────────►│  (on disconnect)
```

### Pairing

Pairing generates a shared secret stored on both sides.  On a trusted isolated
LAN, pairing is performed once during node commissioning via the Controller web
UI.  The PIN is displayed on the Controller and entered via the web UI.

---

## Video stream (RTP, port 48100)

| Parameter | Value |
|---|---|
| Codec | H.265 (HEVC) Main profile |
| Encapsulation | RTP (RFC 7798 for H.265) |
| FEC | Reed-Solomon, configurable |
| Resolution | Up to 3840×2160 (4K) |
| Frame rate | Up to 60 fps |
| Bitrate | 10–100 Mbps (configurable; default 30 Mbps for 1080p/60) |
| Colour space | BT.709 for HD, BT.2020 for 4K HDR |
| Latency mode | Low-latency (I-frame on demand, no B-frames) |

### H.265 encoder settings (RK3588 MPP)

```
profile: Main (for broadest decoder compatibility)
level:   5.1 (4K/60)
rc_mode: CBR (constant bitrate, reduces latency spikes)
gop:     instant: only on-demand I-frames (Moonlight requests via control channel)
b_frames: 0
ref_frames: 1
```

---

## Audio within Sunshine sessions

The Sunshine audio track (port 48200) is disabled on the Video Node because
Ozma routes audio via VBAN/Opus on a separate path.  If Sunshine audio is
accidentally enabled, the Controller ignores it and uses the VBAN source.

---

## Controller-side display

The Controller embeds a Moonlight client library (or forks
[moonlight-embedded](https://github.com/moonlight-stream/moonlight-embedded))
to receive and decode the H.265 stream.  The decoded frames are presented in:

- A Wayland window (normal windowed mode)
- Full-screen when that node is the active node
- A thumbnail in the web UI dashboard

Decoding on the Controller uses, in order of preference:
- Hardware decode via VAAPI (Intel Quick Sync, AMD VCE, NVIDIA NVDEC)
- Software decode via FFmpeg (any host)

---

## Latency budget (4K/60, wired)

| Stage | Latency |
|---|---|
| Host PC → HDMI | < 1 ms |
| HDMI capture dongle | 1–3 ms (USB 3.0, frame buffering) |
| RK3588 MPP H.265 encode | 5–15 ms |
| Network transit (1 Gbps LAN) | < 0.5 ms |
| Controller VAAPI H.265 decode | 2–5 ms |
| Compositor → display | 1–2 ms (Wayland, direct scanout) |
| **Total glass-to-glass** | **~10–26 ms** |

---

## Switching

When the Controller switches to a Video Node:
1. If an existing Sunshine session is active, keep it running (stream to
   background window).
2. Bring the node's display window to foreground / full-screen.
3. HID events begin routing to that node.

Switching away from a Video Node:
1. The Sunshine session remains active (continued background decode).
2. Window moves to thumbnail; stream continues at reduced bitrate.
3. This allows instant switch-back with no reconnect delay.
