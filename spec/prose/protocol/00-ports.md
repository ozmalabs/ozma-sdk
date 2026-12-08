# Port Assignments

All traffic runs on the isolated Ozma LAN (default `10.0.100.0/24`).
No ports are exposed to the internet.

## Registered ports

| Port | Proto | Direction | Service |
|---|---|---|---|
| 6980 | UDP | Node ↔ Controller | VBAN audio (uncompressed PCM) |
| 7331 | UDP | Controller → Node | HID events (keyboard, mouse) |
| 7332 | UDP | Controller → Node | MJPEG camera frames (→ UVC gadget) |
| 7340 | UDP | Node ↔ Controller | Opus compressed audio (RTP) |
| 7380 | TCP | Any → Controller | HTTP REST API + WebSocket |
| 7381 | TCP | Controller → Node | Historical node HTTP status and command service; the node fetched updates from controller port 7380 |
| 47984 | TCP | Controller → Video Node | Sunshine/HTTPS handshake |
| 47989 | TCP | Controller → Video Node | Sunshine/HTTP handshake |
| 48010 | TCP | Controller → Video Node | Sunshine/RTSP session setup |
| 48100 | UDP | Video Node → Controller | H.265 video stream (RTP) |
| 48200 | UDP | Video Node → Controller | Audio stream (within Sunshine session) |

## Address assignment

| Address | Role |
|---|---|
| 10.0.100.1 | Controller (head node) |
| 10.0.100.10–.49 | Compute nodes (static or DHCP-reserved by MAC) |
| 10.0.100.50–.99 | Room Mic devices |
| 10.0.100.100–.199 | DHCP pool (unregistered devices) |

## mDNS service types

| Service type | Advertised by | Records |
|---|---|---|
| `_ozma._udp.local` | Compute nodes, Room Mics | TXT: `role`, `version`, `caps` |
| `_ozma-ctrl._tcp.local` | Controller | TXT: `version`, `api_port` |
