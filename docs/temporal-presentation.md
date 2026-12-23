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
Slide navigation cancels the previous entrance. No motion data is added to the
deck. This release has no slide animation authoring UI.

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
