# Media formats and transform capabilities (draft 1)

This profile complements [Media IR](media-ir.md). Media IR relates revisions,
tracks, time, metadata, and derived representations in the graph. This profile
defines the evidence-bearing format facts and executable transform declarations
used when a source must be delivered to a receiver or materialized as another
representation. It describes media; it does not grant access to a source, run a
transform, or guarantee that an execution device is available.

## Media format

`org.ozma.media-format/1` binds a container and its synchronized track list to
one source revision. A video, audio, subtitle, caption, or metadata track has
a non-empty `track_id` that is unique within that revision. A consumer must
reject a format document containing duplicate track IDs, even when their
other properties differ. Container and delivery properties are separate: MP4
is a container, while HLS is a delivery protocol with segment and seeking
behavior.

Each represented property is a fact:

- `known` carries a typed `value` and its own evidence (`basis`, `source`,
  observation time, and optional expiry, confidence, and reference).
- `unknown` names why the value is unavailable, unsupported by a probe,
  redacted, or inapplicable. It cannot satisfy a hard requirement.
- `conflict` retains at least two value and provenance claims. A consumer must
  not choose one claim without an explicit reconciliation policy.
- An omitted optional property is outside that record's asserted scope; it is
  not evidence that the property is false or absent.

Known video facts keep codec/profile/level, pixel format, geometry, frame rate,
interlace, chroma, bit depth, bitrate, color primaries/transfer/matrix/range,
and HDR presence/format/profile/mastering/content-light/dynamic metadata
distinct. Dolby Vision profile, level, compatibility ID, and RPU/base-layer/
enhancement-layer presence are separate evidence-bearing facts. A missing layer
flag remains unknown even when a DOVI configuration record identifies the
profile. Audio tracks preserve codec/profile, sample rate, layout, depth,
bitrate, language, role and loudness as independent facts. Text tracks preserve
codec, language, forced/SDH roles, text-versus-image representation and the
renderer or burn-in outcome. A boolean HDR fact does not stand in for HDR
metadata, and a codec name does not imply a receiver can decode it.

Evidence timestamps do not encode freshness by themselves. A consumer compares
observation and expiry times with its current time and policy. Missing,
expired, or future-dated evidence cannot satisfy a freshness-sensitive hard
constraint. Keep source revision and provider provenance when projecting
provider facts; retain provider-specific extensions under their namespace.

## Transform capability

`org.ozma.media-transform-capability/1` declares one operation on an exact
execution instance. Input and output predicates are conjunctive requirements
over known source facts; an unknown source fact never matches a named value.
The operation enumerates passthrough, remux, video/audio encoding, color
conversion, tone mapping, subtitle conversion, and subtitle burn-in. Provider
extensions may describe additional operations without changing these meanings.

Effects identify preserved, changed, dropped, or unknown properties and their
quality-loss class. A bounded class includes a numeric loss bound from zero to
one; `none` can only carry a zero bound. Resource declarations name a resource and unit. Latency is
an estimate or a measurement with provenance, never a service-time guarantee.
Use `quality.perceptual` for an overall quality-loss bound when it cannot be
assigned honestly to one changed format property.
Verification status distinguishes a declaration, inventory discovery, local
execution verification, and a qualified scope. `qualified` requires evidence
and names that scope. None of these claims is a live reservation: planning must
separately admit the exact execution instance against current capacity and
authority.

## Transform plan

`org.ozma.media-transform-plan/1` binds an ordered list of complete transform
capability documents to one source predicate and one exact target predicate.
Each step retains its execution instance and verification evidence through
the embedded capability. Aggregate quality loss, estimated latency, and
resource totals describe the selected chain; they are admission inputs, not a
reservation or a promise of service time. A plan with no steps is a valid
direct path only when the source predicate satisfies the target. To validate a
chain, start with the source's known properties, require each step's input
predicate to match the current known values, then apply its declared effects
and output predicate. A dropped or unknown property cannot satisfy a later
step or the target; a changed property must be established by that step's
output predicate. The final known properties must satisfy the exact target.
Consumers validate every embedded step against
`org.ozma.media-transform-capability/1` as well as validating the plan shape.
The schema intentionally limits predicates to the media track kinds supported
by this profile.

This first schema does not define a universal perceptual-quality metric,
hardware profile, dynamic-HDR conversion semantics, route composition, or
quality Pareto ranking. Profiles may add those with independent evidence and
conformance vectors. Unknown properties remain unknown until the selected
provider proves a result.
