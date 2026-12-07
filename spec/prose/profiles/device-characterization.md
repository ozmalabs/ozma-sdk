# Extended device characterization — draft 1

The [native record](../../schemas/device/characterization-v1.schema.json) describes a device class, a manufacturer/model, or an individual unit. Bind its `(id, revision)` to the actual resource and its port identifiers to [transport attachments](transport-graph.md). Keep model, hardware revision, firmware, preset and calibration differences wherever they affect a claim. A spec sheet can document an input format; a panel datasheet can document a matrix; a review can measure light. Keep all three claims and their source locators, including disagreement. Omitted facts are unknown. Generic class membership cannot supply a model-specific measurement.

## Using claims

### Projection and room light

`projection.on-screen-contrast` is a dimensionless ratio of observed white to
black luminance, including reflected ambient light. Its conditions identify the
screen, a revision of the installation setup (image size, throw, lamp setting,
viewpoint and lighting geometry), preset and ambient illuminance in lux incident
on the screen plane with projector light excluded. The method identifies the
test pattern, viewing position and measurement location. Only compare results
obtained with compatible methods; sequential white/black and checkerboard
contrast answer different questions.

An application may join an authorized room observation to this operating point.
Use its location, orientation, time and calibration to establish applicability.
A ceiling sensor needs a calibrated mapping to screen-plane lux. A dimmer
percentage or lamp command alone does not measure it. If the observation is
unavailable, stale, or outside the characterized conditions, keep a baseline
rendering; do not substitute zero lux or interpolate without supporting evidence.

The [synthetic projector](../../../examples/device-characterization/projector.json)
reports 120:1 at 2 lux and 8:1 at 90 lux on the same screen. A presentation
app could substitute outlines and labels for subtle shading at the second
operating point. This adaptation changes the content sent to the projector;
room sensing and lighting control remain optional.

### Other device classes

This profile applies to **any device**. Device classes and property names are open vocabularies. A sensor can describe its response to a stimulus; a transducer or actuator can describe the physical effect of an input. A multifunction device can supply all three kinds of claim in one record. Define each new property’s observable, unit or reference, endpoint, and applicable operating conditions. Preserve unfamiliar properties; use a claim for adaptation only when its meaning and conditions are understood.

* A [passive speaker](../../../examples/device-characterization/speaker.json) can report `audio.spl-db`: unweighted RMS sound pressure level in air relative to 20 µPa for a steady sine. Each point names frequency, input RMS voltage, distance, measurement axis and environment. An application comparing speakers must match those conditions; one on-axis point supplies no off-axis response or full-band rating.
* A [linear actuator](../../../examples/device-characterization/actuator.json) can report `motion.linear-speed-mm-s`: steady travel speed magnitude along a named axis, in the stated direction under the stated opposing force and DC supply voltage. Retraction or a different load needs its own evidence. A characterization describes behavior; commanding motion requires the device’s separate control interface.

A claim applies only within the identified subject and **all** its conditions. Port names are physical identifiers local to that subject. Use `in` and `out` relative to the device. `mode` names the signal timing, including interlace and refresh. For adaptation, require a match for each supplied condition; with an unknown condition or unresolved conflicting evidence, withhold that conclusion. Unknown property names and condition keys survive a native round trip. A source being restricted does not grant permission to disclose it.

* `display.sampling` identifies the physical image formation. With `scanned-beam`, the input raster gives sampling positions in time. Beam spot size, scan-line spacing, phosphor decay and mask or grille pitch affect the emitted image. There is no implied addressable horizontal pixel matrix or RGB stripe order. A fixed-matrix display has addressable cells, but its input samples can still be scaled, chroma-subsampled, rotated or mapped onto a non-stripe subpixel layout.
* `display.signal` is one accepted signal tuple on one input and timing. PQ, BT.2020 and ten-bit input do not establish measured peak brightness, gamut coverage or ten-bit panel drive. Express emitted luminance separately (`display.luminance-cd-m2`) with window area, duration, preset and stimulus. Keep pixel transition time separate from `display.input-to-light-ms`, which identifies input event, screen position, output threshold and statistic via its conditions and method.
* `transport.capacity` is one protocol, port and direction, in decimal bits/s. Preserve signalling versus usable payload and shared pool identity. Port-alone maxima sharing a pool cannot be added as simultaneous capacity. A motherboard can express reduced lane counts when an M.2 slot is occupied via a condition; a Thunderbolt dock can express competing downstream endpoints. Route admission also requires the actual host, cable, negotiation and active modes.

A renderer on a generic CRT can choose grayscale text antialiasing rather than presume an RGB stripe. More specific output adaptation, such as overscan compensation for a particular TV input, requires a matching characterization. The example monitor measurements are synthetic; they do not qualify any commercial model.

`display.pixel-geometry` describes the emitting surface. For `fixed-matrix`, `columns` and `rows` count addressable cells in the panel's native orientation; `horizontal-rgb-stripe` means red, green, blue from left to right as viewed from the front. For `scanned-beam`, omit matrix dimensions and stripe order. Include `maskPitchMm` only with evidence for the subject; the [generic CRT](../../../examples/device-characterization/generic-crt.json) supplies no pitch.

`transport.wired-lanes` counts electrically available lanes (zero means disabled). The [synthetic motherboard](../../../examples/device-characterization/motherboard.json) exposes 16 lanes on PEG1 with M2_1 empty and eight with it occupied. `slotOccupancy` maps local slot identifiers to booleans; all listed states must match. Unknown occupancy selects neither row. Negotiated width and payload rate require separate evidence.

## Independent projector keystone

`projection.source-prewarp` characterizes a calibrated operating point for a
planar screen. A source compositor (or an inline processor) can apply it even
when the projector has no geometric correction. The claim names the screen,
installation revision, input mode and exact native correction state used for
calibration. Use `none` for a unit without correction and `off` for a disabled
feature. Other state IDs identify exact settings, including a device at its
correction limit. Changing any of these conditions invalidates the calibration.

`rasterQuad` lists the destination positions of the desired content rectangle's
TL, TR, BR, BL corners **in the input video raster**, normalized at its edges
from (0,0) top left to (1,1) bottom right. Fit a planar homography from the
unit square to these points. Inverse-sample content inside the quad, filling
unused raster with black. Points must form a strictly convex clockwise quad in
y-down raster space, with no repeated, collinear or out-of-bounds corners.
Reject unusable geometry; never silently clamp. Report resampling, unused pixels
and any resulting effective-resolution limit when qualifying a rendering path.
Black fill does not eliminate projector black level or optical spill.

The quad already accounts for optics **and** the named native setting. Apply
it once, upstream of that setting. Do not add angle ratings or apply a second
copy in the projector. The desired screen area must lie inside the reachable
optical footprint. A source unable to perform the warp must not advertise the
corrected result. Keystone describes geometry independently of ambient lighting.

`value.targetAspect` is the calibrated rectangle's **physical display width to
height** on the screen, as a pair of positive integers. Compare ratios by cross
multiplication using the content's display aspect (including pixel aspect).
Withhold the warp on missing aspect or mismatch. A caller may first explicitly
letterbox or pillarbox into a matching canvas; never silently stretch or crop.
Older calibration documents can still be retained without inventing an aspect.

For contrast adaptation, establish authorization, freshness and screen-plane
applicability before selection. Match every claim condition; extra observation
metadata need not match. Compatible corroborating measurements are usable.
Withhold adaptation on unresolved disagreement or incompatible methods. The
example policy conservatively requires identical method and contrast value.

A `unit` identifies an individual in the record's resolution context. Its
manufacturer and model may be unknown. Binding a measurement to that unit
establishes nothing about other units, even of the same class. `model` scope
continues to require a manufacturer and model. Additional evidence kinds use a
publisher namespace and local name (for example `example.lab/optical-simulation`).
Preserve the complete evidence even when its kind is unfamiliar. Consumers may
rely on a claim only when they understand the evidence kind and establish that
it is adequate for the decision; an unfamiliar simulation is not a measurement.
