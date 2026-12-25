# Temporal presentation

`org.ozma.temporal/1` describes a finite presentation change. The host supplies
elapsed milliseconds. A late frame samples the current time directly, so a
presenter can skip intervening samples without replaying any commands. The
timeline has no permissions, callbacks, document writes or task targets.

## Use with InterfaceIntent

```python
from ozma_sdk.widget_intent import compile_tree
from ozma_sdk.temporal import Timeline

nodes = [
    dict(id='main', parent=None, role='window', label='Status', visible=True, enabled=True),
    dict(id='note', parent='main', role='label', label='Ready', visible=True, enabled=True),
]
spec = {
    'schema': 'org.ozma.temporal/1', 'durationMs': 240, 'easing': 'smoothstep',
    'tracks': [{'target': 'note', 'property': 'y', 'from': 12, 'to': 0}],
}
records = compile_tree('status', nodes, timeline=spec)
player = Timeline(spec)
assert player.changes(120) == {'note': {'y': 6}}
assert player.changes(120) == {}
assert player.sample(120, reduced_motion=True) == {'note': {'y': 0}}
```

The compiler binds the extension into the admitted revision. Only visible
labels may be targets in widget records. Existing records without timelines
remain valid. Adding or changing a timeline changes the revision; follow the
application's migration policy for revision-scoped data.

Duration is 1–60,000 whole milliseconds. Choose `linear` or `smoothstep`
(`t²(3−2t)` with progress clamped to [0,1]). Supply 1–256 tracks with unique
target/property pairs. Target names begin with an ASCII letter followed by up
to 63 ASCII letters, digits, periods, underscores or hyphens. Endpoints are
finite numbers. `x` and `y` are translations in CSS pixels within ±1,000,000;
`rotation` is in degrees within ±36,000, `scale` is uniform from 0.01 to 100,
and `opacity` ranges from 0 to 1.

## Presenters

`program_layout.presentation` includes the browser player. Mounting an admitted
program plays its timeline once. Studio uses the same player for a 240 ms
slide entrance. The title and body move into place and the body fades in.
Slide navigation cancels the previous entrance. Studio's Slide entrance controls
save optional `motion` metadata only on explicit edits. Choose `none`, `fade`
or `lift`, a duration of 50–5000 ms, and linear or smoothstep easing. Scrubbing
and playing the preview leave the deck untouched. Decks without motion metadata
use the original lift entrance. The controls apply to slide titles and bodies.

For other retained scenes, `ozmaTemporal.compile(spec)` exposes `sample(ms)`
and `changes(ms)`. `ozmaTemporal.play(spec, elements)` takes a target-to-element
map and returns a cancel function. Use dedicated elements: transform tracks
own the element's CSS transform. Call cancel when retiring a scene. The browser
honors `prefers-reduced-motion` on mount and during playback by applying the
final state. Other hosts pass their motion preference to the Python sampler.

## Reproduce the measurements

With the Python SDK, Node and Playwright Chromium installed:

```sh
python -m pytest -q conformance/suites/python/test_temporal.py
node tools/check_temporal.cjs
python tools/check_temporal.py
python tools/check_temporal_browser.py
```

The Python workload samples one second of 32 tracks on 16 of 1,000 objects at
60, 120 and 240 Hz, including both endpoints. It reports per-sample change
detection time, whole-sequence sampling CPU time, retained object identities,
and uncompressed JSON sizes. The bounds area is an estimate based on 10×10
objects; it excludes swept areas, overlap and compositor behavior. JSON sizes
compare an initial timeline with a series of property snapshots. They exclude
transport overhead, compression and any video codec.

The browser script compares numeric results at 423 timestamps, observes DOM
style mutations, checks rapid slide navigation and reduced motion, and records
animation callback spacing and synchronous synthetic key handling. It checks
for unexpected HTTP requests, authorization, task dispatch and deck changes.
Browser callback timing does not establish physical refresh rate, raster cost,
input-to-photon latency or energy use. Measure those separately on target
hardware before setting device budgets.

## Retained graphical scenes

```python
from ozma_sdk.scene import Sequence
from ozma_sdk.widget_intent import compile_tree, validate_records

scene = dict(schema='org.ozma.scene/1', width=320, height=160, nodes=[
    dict(id='marker', parent=None, kind='ellipse', width=24, height=24,
         x=0, y=0, rotation=0, opacity=1, scale=1, color='#3288ed', text='')
])
frames = [
    dict(delayMs=0, durationMs=200, easing='linear', to={'marker': {'x':100, 'y':40}}),
    dict(delayMs=50, durationMs=300, easing='smoothstep', to={'marker': {'x':200}}),
]
nodes = [dict(id='main', parent=None, role='window', label='Route', visible=True, enabled=True)]
records = compile_tree('route', nodes, scene=scene, keyframes=frames)
assert validate_records(records) == records
player = Sequence(scene, frames)
assert player.sample(100)['marker'] == {'x':50, 'y':20}
next_player = player.retarget(100, frames)
assert next_player.sample(0) == player.sample(100)
```

Scenes contain 1–1024 ordered `rect`, `ellipse` or `text` nodes. Every parent
must precede its children; maximum depth is 16. Use whole dimensions from 1
to 8192, six-digit hex colors, at most 1024 text characters, and the same five
numeric properties as a timeline. Transforms are local to the parent, with the
origin at the top left. `Sequence` accepts up to 128 ordered keyframes, 256
tracks per segment, 4096 tracks in total, and ten minutes including delays.
Properties in a segment run in parallel; unspecified values hold. Retargeting
preserves position at the switch. It does not preserve velocity.

The generic browser presenter mounts the admitted scene automatically. For
standalone SVG use `ozmaScene.mount(host, scene)` and call `apply`, `play`,
`retarget`, `stop` or `destroy`. Retargeting starts at the last displayed
pose. `metrics()` reports changed node count and the union of their previous
and current SVG client bounds, in viewport coordinates. The sequence presenter
can skip samples when update cost approaches the observed callback interval.
Use `ozmaSceneSequence.mount(host, record, {fpsCap:30})` with the compiled
scene extension for a host-specified upper cadence.

`scene_native.NativeScene('gtk4', scene)` or `NativeScene('qt5', scene)` exposes
`.root` and `.play(frames, fps=60, reduced_motion=False)`. Hosts select the
motion preference and timer cadence and call `.stop()` before disposal. Native
views retain node data and redraw the widget after changes. A per-view least
recently used cache reuses Cairo surfaces or Qt pixmaps for eligible shapes,
and Cairo glyph paths or Qt plain static text. `cache_stats()` reports hits,
entries and estimated bytes. The 4 MiB accounting budget includes pixel data
and text estimates; it does not measure driver or toolkit allocations. Oversized
shapes are drawn directly. Text metrics and
overlapping translucent groups can differ between graphics backends. GTK
requires Cairo bindings. The Rust library `ozma_delivery::temporal::Timeline`
evaluates each compiled segment locally; the browser and native hosts own
playback scheduling.

## Incremental changes and offline preview

`scene_delta.make_patch(before, after)` derives property edits using OzmaDelta
JSON differences and binds both snapshot digests. Geometry, hierarchy and text
changes require a new snapshot. `apply_patch(scene, patch, authorize)` requires
explicit approval of the exact patch. `OfflineScene(scene).edit(id, property,
value)` updates a local preview. `reconcile(patch, authorize)` advances the
authoritative snapshot while retaining divergent local values in `pending`
and marking `conflicts`. Explicitly edit a property to the authoritative value
to discard a local change. `PreviewStore(db, principal_for_session, authorize)`
persists pending edits, conflicts, the base digest and replay history. Its policy
checks `(principal, resource, operation)` for `read` and `save`. Call
`version, preview = store.restore(session, resource, original_snapshot)` and
`store.save(session, resource, preview, expected_version=version)` on edits or
reconciliation. The host retains the authoritative snapshot and provides
authenticated transport, ordering and snapshot refresh. Refresh after 4096
distinct reconciliations. Sampled frames never create patches.

```sh
cargo build --locked --manifest-path rust/Cargo.toml -p ozma-delivery --example sample_timeline
OZMA_RUST_TIMELINE=rust/target/debug/examples/sample_timeline python tools/check_temporal_browser.py
python tools/check_scene_browser.py
python tools/check_studio_motion.py
GTK_A11Y=none QT_QPA_PLATFORM=offscreen xvfb-run -a python3 -m pytest -q conformance/suites/python/test_scene*.py
```

Set `OZMA_CHROMIUM` to the installed Chromium executable. Chromium trace
counts include page setup; compositor layer clips may be unavailable in headless
mode. Missing events do not establish zero rendering cost.
