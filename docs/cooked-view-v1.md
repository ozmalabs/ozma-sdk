# Cooked view v1 (core draft)

`org.ozma.cooked-view/1` is one read-only snapshot for a player and a detached
geometry preview. JSON example (digest illustrative):

```json
{"schema":"org.ozma.cooked-view/1","revision":1,"required":["flat-mesh/v1","perspective/v1"],"source":"room","mesh":{"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","triangles":1},"camera":{"position":[0,0,0],"yaw":0,"pitch":0,"fov_y_deg":76,"width":1280,"height":720}}
```

All objects closed, every field mandatory. Required capabilities exactly these
two, either order, no duplicates; check host support before resolving bytes.
Source is a stable public snapshot label `[a-z][a-z0-9-]{0,63}` (full match),
never a path. SHA-256 is 64 lowercase hex digits. Triangle count integer
1..262144. Position exactly three finite numbers within ±100000 metres;
yaw ±6.284 and pitch ±1.56 radians, vertical FOV 12..170 degrees, viewport
width/height integer pixels 1..8192. Inclusive bounds. Booleans aren't numbers.

Resolve only `<sha256>.bin` from an authorized local content store; verify
exact size and digest before use. Each triangle is 13 little-endian finite
binary32 values: three XYZ positions (same bounds), flat linear RGB (0..1),
emissive (0..2), no padding. No indices or culling. World space is baked,
X right, Y up, Z forward (left-handed view); yaw turns right from +Z, pitch
looks up. No roll. Clip at forward depths 0.05 and 180 metres, NDC depth
0..1. Divide camera X,Y by depth times tan(half vertical FOV), additionally
divide X by width/height. Map NDC (-1,+1) to pixel edge (0,0), Y down.
This is geometry and projection interchange, not a lighting or raster spec.

## Decision and conversion

SDK core owns the schema, bounds, conventions and shared manifest vectors.
The native player needs to reload its inspection snapshot; an independent
wireframe tool needs exactly the same positions, color, lens and resource
identity without an importer. A screenshot loses depth; distributing raw
archives requires every consumer to reconstruct import rules. This single
mesh reference does not generalize mount order, archival provenance, or
permissions. A digest detects a mismatched blob, not an unauthorized source.
Use a trusted read-only store. Emit UTF-8 JSON ≤16384 bytes, unique keys,
plain integer tokens for integer fields. Semantic validators operate on
decoded values; enforce duplicate-key rejection at raw JSON boundaries.
No fallback for a missing capability, corrupt blob or unsupported revision.

`world-view/1` zoom and pan do not define a metric lens or an eye position;
`authored-world/1` landmarks, conditions and cuts do not define triangles.
Neither changes. `examples/cooked_preview.py:apply_view` accepts a validated
baseline and a presentation or explicitly named cut, transfers only yaw and
pitch, and reports dropped lighting, layout, camera fields and the retained
projection defaults. Missing cuts fail. No implicit reverse conversion.
Physical scene bounds and spatial emitter effects likewise cannot represent
this mesh. No game state, action, simulation ID or authority travels with it.

## Reproduction

The two positive and nine negative records in `conformance/golden/cooked-view-v1-*`
are synthetic **metadata** vectors (no assets implied). Python checks both
the schema and semantic rules. The preview separately checks actual bytes,
clips triangles and writes SVG; stdout is one JSON triple of homogeneous clip
coordinates per triangle, including off-screen geometry. It ignores emissive
lighting and does not depth-test. From the SDK root:

```sh
PYTHONPATH=python python3 -m unittest conformance.suites.core.test_snapshot conformance.suites.python.test_cooked_view
npm ci --prefix typescript && npm test --prefix typescript
PYTHONPATH=python python3 examples/cooked_preview.py SNAPSHOT preview.svg > clip.jsonl
```

Studio's `native/tools/check_cooked.py` creates the snapshots from original
sector and packaged BSP levels and compares those coordinates to the player.
