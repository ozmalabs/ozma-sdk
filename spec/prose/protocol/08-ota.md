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
payload against the authenticated digest.

Firmware release authority belongs to the device vendor or explicitly
enrolled fleet firmware authority. Provision its offline root keys, target
scope and signature threshold via the trusted factory image or an authorized
local enrollment procedure. The controller distributes updates and has no
signing authority by virtue of controller or mesh membership. Root metadata
delegates release keys by target and carries a monotonically increasing trust
epoch. Require each new trust epoch to be exactly one higher than the active
epoch, with signatures satisfying both the current and new root thresholds. Persist the highest accepted
trust epoch and key policy before using it. Revoke compromised release keys
by removing them in newer root metadata; invalidate any pending trial signed
only by revoked keys. If the trusted root threshold itself is compromised,
require trusted local recovery and re-enrollment. Reject an unknown, revoked,
or out-of-scope signer and any target mismatch.

Persist the committed revision and artifact identity in rollback-protected
storage, separate from mutable partitions, and retain them across restart,
factory reset and reflash. Before scheduling a trial boot, durably record the
pending revision and digest. Reject lower offers against the maximum of the
committed and highest staged revisions, including an unresolved trial, and
reject a different digest for the same revision. A repeated offer of the pending
artifact resumes or reports the trial; it is not a committed success. Advance
the committed floor only after the health check, atomically with the boot
commit (or using an equivalent crash-recoverable transaction). On recorded
trial failure, boot the last committed artifact and clear the pending trial;
retain the highest staged revision and digest to reject intervening lower
network offers while permitting a retry of the exact failed artifact. An equal
committed revision is a no-op only for the same verified artifact. A separately
authorized, verified recovery slot does not reset the trust epoch or revision
floor and does not authorize a network downgrade. See
[boot integrity](../profiles/boot-integrity.md).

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
