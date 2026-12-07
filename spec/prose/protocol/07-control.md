# 07 — Control Plane

**Protocol-Version:** 0.1
**Transport:** HTTP/1.1 + WebSocket (TCP)
**Default port:** 7380

---

## Overview

The control plane handles:
- Node registration and status
- Scenario management (create, switch, delete)
- Audio routing commands
- Camera and stream control
- System state queries
- Real-time event push (WebSocket)

All management is centralised on the Controller.  Nodes expose only a minimal
OTA endpoint (spec 08); all other configuration is pushed from the Controller.

---

## HTTP REST API

Base URL: `http://<controller-ip>:7380/api/v1`

All request and response bodies are JSON.  All timestamps are ISO 8601 UTC.

### Authentication

Historical scope: the isolated-LAN HTTP/WS v0.1 interface described here
specified no authentication. This is not the authentication policy of current
OzmaOS hosts or the `ozma.v1` session protocol. For session identities and
access decisions see [scoped access records](../core/scoped-access.md).

---

### Nodes

#### `GET /nodes`

Returns all known nodes.

```json
[
  {
    "id":       "a3f2",
    "name":     "Work Laptop",
    "hw":       "milkv-duo-s",
    "fw":       "0.1.0",
    "ip":       "10.0.100.10",
    "status":   "online",
    "caps":     ["hid", "audio-vban", "camera-mjpeg"],
    "active":   true,
    "screen":   { "x": 0, "y": 0, "w": 1920, "h": 1080 }
  }
]
```

#### `GET /nodes/{id}`

Single node detail.

#### `PATCH /nodes/{id}`

Update mutable node properties:

```json
{ "name": "Personal PC", "screen": { "x": 1920, "y": 0, "w": 2560, "h": 1440 } }
```

#### `DELETE /nodes/{id}`

Remove a node from the registry (does not affect hardware).

---

### Active node

#### `GET /active`

Returns the currently active node ID.

```json
{ "node_id": "a3f2" }
```

#### `PUT /active`

Switch active node.

```json
{ "node_id": "b8e1" }
```

Response: `204 No Content` on success.

The Controller immediately:
1. Sends a key-release-all + button-release-all HID report to the previous node
2. Redirects HID events to the new node
3. Redirects the camera MJPEG stream to the new node
4. Reroutes Pipewire audio to/from the new node
5. Emits a `node.switched` WebSocket event

---

### Scenarios

#### `GET /scenarios`

List all scenarios.

```json
[
  {
    "id":     "work",
    "name":   "Work Mode",
    "active": true,
    "nodes":  ["a3f2", "b8e1"],
    "layout": [ ... ],
    "audio":  { "mic_node": "a3f2", "mix_all": false },
    "camera": { "source": "default", "blur": false }
  }
]
```

#### `POST /scenarios`

Create a scenario.

#### `PUT /scenarios/{id}`

Replace a scenario definition.

#### `DELETE /scenarios/{id}`

Delete a scenario.

#### `POST /scenarios/{id}/activate`

Switch to this scenario.

```json
{}
```

Switching scenarios:
1. Applies the new layout
2. Sets the active node to the scenario's default
3. Applies audio routing rules
4. Applies camera settings
5. Emits `scenario.activated` WebSocket event

---

### Audio

#### `GET /audio`

```json
{
  "master_volume":  80,
  "muted":          false,
  "nodes": {
    "a3f2": { "volume": 100, "muted": false },
    "b8e1": { "volume":  75, "muted": false }
  },
  "mic": {
    "source": "default",
    "active_node": "a3f2",
    "muted": false
  }
}
```

#### `PATCH /audio`

```json
{ "master_volume": 60 }
{ "muted": true }
{ "nodes": { "b8e1": { "volume": 50 } } }
{ "mic": { "muted": true } }
```

---

### Camera

#### `GET /camera`

```json
{
  "source":   "default",
  "sources":  ["default", "/dev/video1"],
  "active":   true,
  "blur":     false,
  "overlay":  null,
  "fps":      30,
  "resolution": "1280x720"
}
```

#### `PATCH /camera`

```json
{ "source": "/dev/video1", "blur": true, "resolution": "1920x1080" }
```

---

### System

#### `GET /system`

```json
{
  "version":    "0.1.0",
  "uptime_s":   3600,
  "cpu_pct":    12,
  "mem_used_mb": 480
}
```

#### `POST /system/reboot`

Reboots the Controller after a 5-second delay.

---

## WebSocket event stream

Connect to `ws://<controller-ip>:7380/api/v1/events`.

The Controller pushes JSON events as they occur.  The client receives a stream
of newline-delimited JSON objects.

### Event envelope

```json
{
  "event": "<event.name>",
  "ts":    "2024-01-01T00:00:00.000Z",
  "data":  { … }
}
```

### Event catalogue

| Event | Trigger | Data fields |
|---|---|---|
| `node.online` | Node appears via mDNS | `id`, `hw`, `ip`, `caps` |
| `node.offline` | Node disappears | `id` |
| `node.switched` | Active node changed | `from`, `to` |
| `scenario.activated` | Scenario changed | `id`, `name` |
| `audio.changed` | Any audio state change | (mirror of `GET /audio`) |
| `audio.levels` | VU meter update (10 Hz) | `node_id`, `in_db`, `out_db` |
| `camera.changed` | Camera state change | (mirror of `GET /camera`) |
| `system.alert` | Warning or error | `severity`, `message` |

---

## Node command push

The Controller pushes configuration to nodes over HTTP POST to the node's OTA
port (7381).  Nodes do not have a REST server beyond OTA; all configuration
is push-only from the Controller.

### Pushed commands (Controller → Node)

| Endpoint on node | Payload | Effect |
|---|---|---|
| `POST /cmd/audio-route` | `{ "vban_dest": "10.0.100.1:6980", "stream": "ozma-mic-a3f2" }` | Set VBAN routing |
| `POST /cmd/camera-start` | `{ "port": 7332, "resolution": "1280x720", "fps": 30 }` | Start accepting camera frames |
| `POST /cmd/camera-stop` | `{}` | Stop camera (UVC still active, sends black frames) |
| `POST /cmd/reboot` | `{}` | Reboot node |

---

## State machine: active node

```
        ┌─────────────────────────────────────────────────┐
        │                    IDLE                          │
        │  No active node; inputs go to Controller itself  │
        └─────────────────┬───────────────────────────────┘
                          │ PUT /active  or  hotkey
                          ▼
        ┌─────────────────────────────────────────────────┐
        │                   ACTIVE                         │
        │  HID → node, audio routed, camera streaming      │
        └──────┬────────────────────────────┬─────────────┘
               │ PUT /active (new node)     │ node goes offline
               ▼                            ▼
        ┌─────────────────┐     ┌──────────────────────────┐
        │  SWITCHING      │     │  NODE_LOST               │
        │  Release events │     │  Controller takes input;  │
        │  sent to old;   │     │  UI shows warning         │
        │  new activated  │     └──────────────────────────┘
        └─────────────────┘
```
