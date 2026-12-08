# 08 — OTA Firmware Update

> **Historical protocol (0.1).** The HTTP examples below document the legacy
> design, not an admissible update or command interface. They must not be used
> to authorize firmware activation or state-changing commands.

## Requirements for an admitted update binding

Verify a signed manifest or equivalent signed image envelope against a
provisioned update trust anchor before writing any firmware partition or
changing boot state. Authenticated metadata binds the payload digest, target
hardware and a monotonic update revision; an unsigned discovery response,
its hash or its `required` flag grants no authority. Verify the downloaded
payload against the authenticated digest. Reject unknown signers, mismatched
targets and lower revisions. Equal revisions are a no-op only for the same
verified artifact; conflicting artifacts fail. Persist the accepted revision
across restart. A separately authorized, verified recovery slot is not a
network downgrade path. See [boot integrity](../profiles/boot-integrity.md).

Authenticate the controller and authorize each command before dispatch.
Unauthenticated `/cmd/` is not an admitted endpoint; network membership alone
does not authorize commands or persistent state changes.

**Protocol-Version:** 0.1
**Transport:** HTTP (TCP)
**Default port:** 7381 (node side)

---

## Overview

Nodes expose a minimal HTTP server on port 7381 for two purposes:
1. Receiving push commands from the Controller (see spec 07)
2. Serving as a target for firmware updates

The Controller acts as the firmware distribution server.  Nodes poll for
updates on boot and on a configurable schedule.

---

## Update flow

```
Node (boot)                         Controller (7380)
    │                                     │
    │── GET /api/v1/firmware/latest ──────►│
    │   ?hw=milkv-duo-s&fw=0.1.0          │
    │◄─ 200 { version, url, sha256 } ─────│
    │                                     │
    │  (if version > current)             │
    │── GET <url> ────────────────────────►│  (binary image)
    │◄═══ streaming image data ═══════════│
    │                                     │
    │  verify SHA-256                     │
    │  write to inactive partition        │
    │  set next-boot flag                 │
    │── POST /api/v1/firmware/applied ────►│
    │   { node_id, version }              │
    │◄─ 204 ──────────────────────────────│
    │  reboot                             │
```

---

## Controller firmware API

#### `GET /api/v1/firmware/latest`

Query parameters:
- `hw`: hardware identifier (e.g., `milkv-duo-s`, `rpi-zero2w`, `teensy41`)
- `fw`: current firmware version

Response:

```json
{
  "version":  "0.2.0",
  "url":      "http://10.0.100.1:7380/firmware/milkv-duo-s-0.2.0.img.gz",
  "sha256":   "abc123…",
  "required": false,
  "notes":    "Adds UAC audio support"
}
```

In the historical flow, `required` was a scheduling hint. It cannot override
the verified target, signature or monotonic revision checks above.

---

## Node OTA HTTP server (port 7381)

The node runs a minimal HTTP server with two endpoints:

#### `GET /status`

Returns node identity and current state:

```json
{
  "id":      "a3f2",
  "hw":      "milkv-duo-s",
  "fw":      "0.1.0",
  "proto":   "ozma/0.1",
  "caps":    ["hid", "audio-vban", "camera-mjpeg"],
  "uptime_s": 3600
}
```

#### `POST /cmd/<command>`

Receives push commands from the Controller.  See spec 07 for the command
catalogue.  Returns `200 OK` with `{ "ok": true }` or `{ "ok": false, "error": "…" }`.

---

## Image format (Linux nodes)

Linux node firmware images are gzip-compressed raw disk images written with
`dd` or `bmaptool` to the inactive A/B partition.  The update procedure:

1. Download image to a temporary file on `/data` (persistent partition)
2. Verify SHA-256
3. Write to inactive partition (`/dev/mmcblk0p2` if currently on `p1`)
4. Update U-Boot environment: `bootpart=2`
5. Delete temporary file
6. Reboot; new partition boots
7. On successful boot + 60-second health check: confirm new partition as active
8. On failure: U-Boot reverts to previous partition on next power cycle

---

## Teensy OTA

Teensy firmware is distributed as a `.hex` file.  The Teensy bootloader is
triggered by pulsing the `PROG` line via the Teensy's built-in half-speed
auto-reset mechanism.  The actual flashing is handled by the `teensy_loader_cli`
tool running on the Controller:

```sh
teensy_loader_cli --mcu=TEENSY41 -w ozma_tinynode_0.2.0.hex
```

The Controller must have physical USB access to the Teensy for flashing
(the Ethernet-only path is not available for Teensy firmware updates).
