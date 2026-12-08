# Draft profile: spatial presentation sampling v1

This optional profile defines a pure sampling operation: one declarative
continuous RGB field plus a resolved geometry snapshot produces one result per
emitter. The [JSON schema](../../schemas/display/spatial-presentation-v1.schema.json)
identifies this encoding as `org.ozma.spatial-presentation/1`. It is a draft
evaluation boundary for local or sampled execution. It does not define a
wire transaction, scene, authorization protocol, renderer, clock or lifecycle.

## Frame and geometry

- `effect.frame` is an exact `(scope, id, revision)` reference to a Cartesian,
  right-handed coordinate frame in an established authority context. Positions,
  origins, displacements and gradient offsets are millimetres. Axis and normal
  vectors are dimensionless; beam half-angles are degrees. The world model owns
  origin and orientation; there is no reserved global `world` frame. A frame
  label or matching coordinates cannot establish identity across scopes.
- `geometry_revision` pins the immutable set of resolved emitter facts for this
  invocation, within `effect.frame.scope`. In that same scope, `target_id` names
  a selected presentation target and `emitter_id` is local to that target. The
  pair must be unique in one input. Resolve bindings and their incarnations at
  the policy boundary; the names themselves confer no access or device address.
- The resolver projects existing world geometry into the exact effect frame. In
  a rigid transform `p' = Rp + t`, positions use rotation and translation and
  normals use rotation only. Compose transforms along the authorized frame chain
  before sampling. An unresolved, stale, ambiguous or withheld transform does
  not become identity; no implicit conversion of units, handedness or revisions
  is allowed. `geometry: null` represents unavailable placement for a selected
  emitter. A provided geometry record must name the frame in which its facts
  were resolved. If its frame reference differs from the effect frame in any
  component, the evaluator cannot use it.
- Point geometry is a transient calculation input, not a second world model or
  a copy of [Physical Scene IR](../../schemas/display/physical-scene-v1.schema.json).
  `WidgetIR` retains presentation content. Existing world objects and frame
  edges own placement; existing device and display edges own output addressing.
  Evidence including provenance, uncertainty and applicability stays with those
  facts. Synthetic or assumed facts may support a simulation under its policy;
  evaluating them does not turn them into measurements.

## Continuous sample

Normalize the effect `axis` to `u`. For each admitted emitter position `p`,
compute `s = dot(p - origin_mm, u)`. `stops` are strictly ordered by increasing
`offset_mm`. At a stop, use its RGB exactly; between `a` and `b`, use
`RGB = RGB_a + (RGB_b - RGB_a) * (s - a) / (b - a)` componentwise. Before the
first or after the last stop, use the corresponding endpoint. RGB components
are normalized linear intensity in channel order red, green, blue; interpolation
and weighting happen in that domain before any device transfer or quantization.
The field is fixed for this evaluation; an application can supply a new
effect for a later evaluation without reinterpreting this input as a clock tick.

- `point`: weight is one, so the sample requires only a position in the exact
  frame. Normal and angle may be absent. Sample once at the emitter position;
  no assumption about topology, cell centres, layout density or area averaging.
- `cosine_cone`: requires both outward `normal` and `beam_half_angle_deg` for
  each emitter. `aim_mm` is a query point in the effect frame; it does not move
  the field sample away from the emitter. Let `d = aim_mm - p`. For distance
  `|d| <= 1e-9 mm`, weight is one after checking the required beam inputs. At
  greater distances let `n = normalize(normal)`, `v = normalize(d)` and
  compute `theta = atan2(|cross(n, v)|, dot(n, v))` in radians. Convert the
  declared half-angle to radians as `a`. Weight is zero for `theta >= a` and
  `cos((π/2) * theta / a)` otherwise. Multiply all three field components by
  the weight.
  This is a bounded directional presentation weight; no radial attenuation,
  light transport, occlusion or device-specific photometry is implied.

## Bounds and results

Validate the entire invocation before calculating results. V1 allows up to 4096
emitters and 2–256 stops. Each coordinate and stop offset is in
`[-1_000_000, 1_000_000]` mm, each direction component in `[-1, 1]`, and each
cone half-angle in `[1, 90]` degrees. Reject nonfinite values, duplicate JSON
member names, non-increasing stop offsets, duplicate target/emitter pairs, and
every supplied axis or normal whose length is less than `1e-9`. Reject unknown
versions, members and response kinds rather than substituting semantics.
Evaluate as binary64 or an equivalent calculation; the conformance vectors use
an absolute channel tolerance of `1e-9`. A valid empty list returns an empty
list. Exact member and reference comparison uses the decoded strings, with no
trimming or case folding.

Keep result order and IDs from the input. The pure result for each emitter is
either `status: "sampled"` with `rgb_linear`, or `status: "unresolved"` with no
RGB. The internal residual `reason` is selected in this order:

1. `geometry_unavailable`: geometry is null.
2. `frame_mismatch`: any frame reference component differs.
3. `beam_unavailable`: cone requested and normal or half-angle is absent.

An unresolved result is not a black sample and must not directly cause a
write, clear, fallback address or replay. A computed zero, such as outside a
known cone, is a valid sample. A runtime owner may apply its own separately
authorized policy for committing, withholding or withdrawing presentation.

## Policy and qualification

Follow the [reference core](../core/reference.md#intent-and-authority) and
[scoped access](../core/scoped-access.md) at the boundary: authorize geometry
read and effect evaluation on current pinned dependencies, and check output
disclosure and actuation separately at use. A pure invocation assumes a trusted
caller supplies only policy-admitted inputs. Keep withheld facts out of the
evaluator, and expose residual detail only where it is independently authorized.
Neither a computed sample nor a device acknowledgement is an effect observation.

The [vectors](../../../conformance/golden/spatial-presentation-v1.json) use
one field across a line, irregular key layout, rectangle and spatial points.
They exercise repositioning, direction and beam boundaries, and unknown geometry
without a live device. From the SDK root, run the independent math oracle and
schema checks with `python3 conformance/suites/core/test_spatial_presentation.py`
(requires `jsonschema`).

### Runtime mapping (informative)

Inspected Ozma `3969e988a`. `ozma-node/src/display_driver_ir.rs` already has
`WorldObject3d`, `WorldLedEmitter3d`, `WorldFrameEdge` and `WorldDeviceEdge`.
Its rigid XYZ transforms and emitter geometry can supply resolved inputs;
`try_resolve_frame_origin_mm` returns only an origin and a missing parent can
end a chain. A bridge must independently establish the authorized root and full
pose before projecting geometry, and must distinguish explicitly supported
facts from serde defaults. `simulate_world_diffusion_field` evaluates output
pixels at a point, with radial falloff and its own angle limits. The directional
term overlaps for supported angles, but that function is not a field-to-emitter
implementation. `ozma-display-ir/src/spatial_sampling.rs` is a generic
point-sampling helper whose source is present but not exported by the crate at
this revision. It does not implement this profile's schema, scope checks,
interpolation or beam semantics.

The optional [runtime witness](../../../conformance/suites/spatial/runtime_geometry_witness.rs)
uses the real node resolver with nested rotated frames. It emits the original
and moved `midair` positions, which the SDK oracle substitutes into the two
matching vectors before comparing the samples. In a disposable Ozma checkout
at `3969e988a`, with `SDK` set to the absolute path of this SDK checkout:

```sh
git submodule update --init sdk
mkdir -p ozma-node/examples
cp "$SDK/conformance/suites/spatial/runtime_geometry_witness.rs" ozma-node/examples/
cargo run --quiet -p ozma-node --example runtime_geometry_witness > spatial-geometry.json
OZMA_SPATIAL_RUNTIME_GEOMETRY="$PWD/spatial-geometry.json" \
  python3 "$SDK/conformance/suites/core/test_spatial_presentation.py"
```

Distributed effect agreement, binding ownership and revocation, overlay
composition/expiry/restore, native execution and hardware calibration remain
separate qualification gates.
