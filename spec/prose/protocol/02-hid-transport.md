# 02 — HID Transport

> **Historical protocol (0.1).** The unsequenced UDP datagrams below cannot
> prevent reordered key state from sticking. Do not carry this behavior into
> a current input binding: use authenticated, ordered state or sequence-aware
> delivery with bounded recovery and release on session loss.

**Protocol-Version:** 0.1
**Transport:** UDP unicast, Controller → active Node
**Default port:** 7331 (node side)

---

## Overview

HID events (keyboard, mouse) are sent from the Controller to the currently
active Node as UDP datagrams.  The node injects them into its USB gadget
device, which the host PC sees as a locally-attached HID device.

UDP is chosen over TCP because:
- HID events are order-sensitive but loss-tolerant (a dropped mouse move is
  invisible; a dropped keydown is recoverable on the next event)
- TCP head-of-line blocking would add latency on a congested link
- On a dedicated gigabit LAN the packet loss rate is effectively zero

---

## Packet format

```
 0               1               2 …
 0 1 2 3 4 5 6 7 0 1 2 3 4 5 6 7
├───────────────┼───────────────────────────────────┤
│     type      │           payload …               │
└───────────────┴───────────────────────────────────┘
```

| Field | Size | Description |
|---|---|---|
| `type` | 1 byte | Report type (see below) |
| `payload` | variable | Type-specific payload |

### Type values

| Value | Name | Payload size | Description |
|---|---|---|---|
| `0x01` | KEYBOARD | 8 bytes | HID boot-protocol keyboard report |
| `0x02` | MOUSE_ABS | 6 bytes | Absolute mouse position report |
| `0x03` | MOUSE_REL | 5 bytes | Relative mouse motion report |
| `0x04` | CONSUMER | 2 bytes | Consumer control (media keys) |
| `0xFF` | KEEPALIVE | 0 bytes | Sent every 5 s; used by node to detect Controller loss |

---

## Type 0x01 — Keyboard (boot protocol)

Standard 8-byte USB HID boot-protocol keyboard report.  Sent on every key
state change (press or release).

```
byte 0: modifier keys bitmask
  bit 0: LEFT CTRL
  bit 1: LEFT SHIFT
  bit 2: LEFT ALT
  bit 3: LEFT GUI (Super/Win)
  bit 4: RIGHT CTRL
  bit 5: RIGHT SHIFT
  bit 6: RIGHT ALT
  bit 7: RIGHT GUI

byte 1: reserved (0x00)
bytes 2–7: up to 6 simultaneous HID keycodes (0x00 = no key)
```

Key codes are standard USB HID Usage IDs (HID Usage Tables, Section 10).

---

## Type 0x02 — Mouse absolute position

```
byte 0:   button bitmask
  bit 0: left button
  bit 1: right button
  bit 2: middle button
  bit 3: back
  bit 4: forward

bytes 1–2: X (int16, little-endian) — 0 to 32767, maps to full screen width
bytes 3–4: Y (int16, little-endian) — 0 to 32767, maps to full screen height
byte 5:   scroll wheel (int8, positive = scroll up)
```

The node presents an HID digitizer/touchscreen gadget so that absolute
coordinates work without any per-host calibration.

---

## Type 0x03 — Mouse relative motion

Used by host software (V0.5) when the host reports relative cursor position
instead of absolute.

```
byte 0:   button bitmask (same as 0x02)
byte 1–2: dX (int16, little-endian) — relative X delta in virtual pixels
byte 3–4: dY (int16, little-endian) — relative Y delta in virtual pixels
```

---

## Type 0x04 — Consumer control (media keys)

```
bytes 0–1: HID consumer usage code (uint16, little-endian)
```

Common codes: `0x00B5` = scan next, `0x00B6` = scan prev, `0x00CD` = play/pause,
`0x00E2` = mute, `0x00E9` = volume up, `0x00EA` = volume down.

---

## Switching behaviour

When the Controller switches the active node:

1. Send a KEYBOARD report with all zeros (release all keys) to the previously
   active node.
2. Send a MOUSE_ABS report with all buttons = 0 and position at the entry
   point of the new node's virtual screen.
3. Begin sending events to the new node.

This prevents stuck keys and ghost button states after a switch.

---

## Keepalive and timeout

- Controller sends `0xFF KEEPALIVE` to each registered node every 5 seconds.
- If a node receives no packets for 30 seconds, it logs a warning and resets
  all HID state to neutral (all keys released, all buttons released).
- Nodes do not send keepalives back; the Controller uses mDNS to detect node
  presence.

---

## Latency targets

| Metric | Target |
|---|---|
| Input capture → UDP send (Controller) | < 1 ms |
| UDP transit on isolated 1 Gbps LAN | < 0.5 ms |
| UDP recv → HID gadget write (Node) | < 2 ms |
| **Total end-to-end** | **< 4 ms** |
