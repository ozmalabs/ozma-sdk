# 01 — Node Discovery

**Protocol-Version:** 0.1
**Transport:** mDNS (Multicast DNS, RFC 6762) + DNS-SD (RFC 6763)

---

## Overview

Nodes announce themselves on the isolated LAN using mDNS.  The Controller
listens for announcements and builds a live inventory.  No pre-configuration
is required — plug in a node and it appears.

---

## Service advertisement (Node → all)

Nodes advertise a single DNS-SD service:

```
_ozma._udp.local.
```

### PTR record

```
_ozma._udp.local. PTR <instance>._ozma._udp.local.
```

Instance name format: `ozma-<role>-<last4mac>` (e.g., `ozma-node-a3f2`).

### SRV record

```
<instance>._ozma._udp.local. SRV 0 0 7331 <hostname>.local.
```

Port 7331 is the HID listener port.  Additional service ports are given in
TXT records.

### TXT record

Key=value pairs, each ≤ 255 bytes:

| Key | Type | Description |
|---|---|---|
| `proto` | string | Protocol version, e.g. `ozma/0.1` |
| `role` | enum | `node`, `video-node`, `room-mic` |
| `caps` | comma list | Capabilities present: `hid`, `audio-vban`, `audio-opus`, `camera-mjpeg`, `capture-h265` |
| `port.hid` | uint16 | HID UDP port (default 7331) |
| `port.audio` | uint16 | VBAN/Opus UDP port |
| `port.video` | uint16 | MJPEG receive port (camera in) |
| `port.capture` | uint16 | H.265 capture source port (video nodes only) |
| `port.ota` | uint16 | OTA HTTP port (default 7381) |
| `hw` | string | Hardware identifier, e.g. `milkv-duo-s`, `rpi-zero2w`, `teensy41`, `opi5` |
| `fw` | string | Firmware version string |

Example TXT for a standard node:
```
proto=ozma/0.1
role=node
caps=hid,audio-vban,audio-opus,camera-mjpeg
port.hid=7331
port.audio=6980
port.video=7332
hw=milkv-duo-s
fw=0.1.0
```

---

## Controller advertisement

The Controller advertises:

```
_ozma-ctrl._tcp.local.
```

TXT:
```
proto=ozma/0.1
api_port=7380
```

Nodes use this to locate the Controller for OTA updates and configuration.

---

## Discovery procedure (Controller)

1. Listen for `_ozma._udp.local` PTR records on the isolated LAN.
2. On receipt, resolve the SRV and TXT records.
3. Validate `proto` is a supported version range.
4. Add to the node inventory; mark as `online`.
5. If a node disappears (mDNS goodbye packet or TTL expiry), mark as `offline`.
6. Re-query the inventory every 60 seconds to catch nodes that missed the
   goodbye.

---

## Version negotiation

- `proto` TXT record: `ozma/MAJOR.MINOR`
- Controller rejects nodes with a different MAJOR version.
- Controller accepts nodes with the same MAJOR and any MINOR ≤ its own.
- Mismatched nodes are logged and shown as `incompatible` in the UI but not
  activated.

---

## Security note

All discovery traffic is on the isolated LAN with no internet routing.
mDNS advertisements are unauthenticated discovery hints. LAN membership does
not establish physical access, peer identity, or authority to send commands
or install firmware. The `trust` TXT field is reserved and does not establish
peer trust or a transport security profile. Required transport profiles come
from authenticated peer policy.
