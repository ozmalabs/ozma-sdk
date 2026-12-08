# Media IR: assets, live streams, previews and icons (draft model)

Media is first-class in the [storage graph](storage-graph.md): stills, artwork,
image sequences, audio, video, and live captures. A still can be a complete
asset, one frame of a video, or one component of a motion photo or burst.
Represent those relationships explicitly. Use the [object storage profile](object-storage.md)
for stored revisions and delivery offers, and [Document IR](document-ir.md)
for media linked from documents.

## Native structure, tracks and time

Preserve the source revision and native format. Start with established formats:
PNG and JPEG for raster, SVG for vectors, and format-specific profiles for
animation, layers, and multi-image containers. A vector projection can expose
groups, paths, masks and references; a raster projection can expose dimensions,
channels, orientation and color profile. A flat raster cannot recover lost
vector structure or editable layers. Retain authorized native source and
residuals when the projection cannot preserve a construct.

Represent tracks, timed samples or segments, frames, alternate takes, captions,
chapters, audio channels and auxiliary images (for example depth maps) where
the native source exposes them. Preserve ordering, timing and synchronization:
bind temporal anchors to a named track or stream incarnation, timebase and
timeline, and distinguish capture, presentation and wall-clock time. Note
discontinuities, dropped intervals and uncertain timestamp mappings. A frame
extracted from a live stream references its capture and time; an encoded clip
is a separate representation with an explicit mapping back to its source.

An active capture is a live source binding with an incarnation, track
description and observation coverage. It need not be recorded to appear in
the graph. When a capture is retained, link the available recording and
verified ranges explicitly. A live route, a recorded revision and a seekable
archive are separate claims. Use existing capture, media and transport
pipelines for the bytes; the graph describes their sources, identities,
representations and capabilities without storing every frame as a graph node.

## Metadata, regions and provenance

Express native metadata as typed graph properties and relationships, keeping
its subject and namespace: asset, rendition, track, frame, region, capture
event, or editing step. For stills this includes EXIF, IPTC and XMP claims,
camera and lens, exposure, capture time and location, orientation, color
profile, dimensions, rights, embedded thumbnails, and links to RAW, depth,
burst or motion components where the source identifies them. For timed media
include codec/container, frame or sample rate, timebase, language, channel
layout, color/HDR and caption metadata as applicable. Preserve native units,
raw values, source provenance and uncertainty. Do not collapse conflicting
timestamps, locations or rights assertions into one supposedly authoritative
value without an explicit resolution rule.

Represent regions and annotations against a named revision or stream
incarnation and coordinate/time model. Record orientation, crop, scale and
timeline mappings to derivatives. Report unresolved anchors where mapping
cannot be established. Distinguish source metadata, human annotations and
derived claims such as a detected object, OCR, transcript or caption. Derived
claims carry producer provenance and confidence where available. Authorize
predicates and outputs for region, timeline or similarity search; thumbnails,
transcripts and metadata can disclose protected content too.

## Visual roles and resolution

| Role | Graph meaning |
|---|---|
| Original or alternate representation | Bytes, tracks or native structure for a named revision or live source. Declare which fidelity, timing, track and editability requirements it preserves. |
| Preview | A derived view of a named revision or a bounded capture interval, with a recorded recipe and generator revision: thumbnail, document page, poster frame, short clip or waveform. |
| Icon | A symbolic asset for an item, type, app, action or state. It may come from an author, provider or theme and be reused across unrelated items. It does not assert what the contents look like. |
| Texture | An image used as a render input, such as a background fill, mask, or material map. Its content can be premade, generated, or updated over time. |

An item can have all three. A document preview can be its first page; the icon
can be a generic document symbol. A client can permit icon fallback when a
preview is unavailable, but the result identifies which role was delivered.
Previews and icons can themselves be image items or bounded representations.

A texture is a use of an image, not a separate storage type. A premade texture
can bind to a content-addressed pack asset or another admitted media revision.
A generated texture records its recipe, inputs, generator revision and seed
where relevant, and binds to a verified output revision or live incarnation.
Record whether it can be reproduced; a recipe is not proof of byte identity.
Generating a texture requires its own admitted operation, and a pack reference
does not authorize arbitrary generator execution.

Resolve by role, subject/revision, size, density, purpose and required
fidelity. Icon selection may also use theme, contrast, direction and state.
Prefer portable semantic icon names where the binding supports them; see the
freedesktop [Icon Theme](https://specifications.freedesktop.org/icon-theme-spec/latest/)
and [Icon Naming](https://specifications.freedesktop.org/icon-naming-spec/latest/)
specifications. Keep accessible names and alternative text separate from
pixels. [Display IR](../display-overlays.md) governs presentation and placement.

## Display and Widget IR bindings

[Widget IR](../display-platform/authoring.md#widget-ir) describes an authored
node's presentation intent. A widget can request a media role and target
(for example artwork, a themed icon, a pinned poster frame, or an admitted
live capture) plus the relevant size, timing and fidelity requirements. For a
texture, the widget or renderer binding specifies how it is sampled or used
(for example repeat, stretch, mask channel or color interpretation); Media IR
carries the source image, representation and generation provenance. The
resolved Display IR scene binds the node to a presentation of that exact
subject, including the selected revision or stream incarnation, actual role,
and any admitted fallback. A widget's reference is neither an access grant nor
an instruction to activate an unapproved capture or network source.

Keep the source timeline and geometry distinct from display placement. To
overlay an annotation, retain the source region/time anchor and the mapping
through orientation, crop, scaling and presentation time; omit or mark the
overlay unresolved if the mapping is unavailable. Deliver live media via the
existing negotiated capture/transport path and the scene's media binding,
without embedding frame data or provider credentials in Widget IR. A pinned
binding keeps its selected revision. A live or following binding declares
which updates can replace its presentation and what happens on expiry, loss,
or a new stream incarnation.

Pack-local art remains a content-addressed asset. External media enters through
an explicit scoped runtime binding rather than changing portable pack URL
rules. The authoring and scene binding shape and provider qualification are
planned; this profile does not extend the current widget or display schemas.

Discovery advertises existing or generatable variants without triggering
generation. Authorized preview jobs use the existing materialization and
cache lifecycle. Key a derivative by the exact revision, recipe, generator
revision and authorization scope. Recheck derivative access at delivery,
including offline reuse. A source update never retargets a pinned preview.
A public icon may be reusable even if its association with a private item is
protected. Opening or previewing an asset does not execute its active content
or authorize fetching external references.

## First SDK slice

Define graph records and resolve operations for media, previews and icons,
track/time and region anchors, native metadata and derivative provenance.
Qualify a raster thumbnail with orientation and metadata, an SVG/theme icon,
a document page preview, a poster frame from an existing capture path, and
the same widget texture role supplied by premade and generated images.
Test motion/still pairing, timed mapping through a discontinuity, pinned
previews after source changes, denied metadata/thumbnail disclosure and
explicit icon fallback. Measure source recovery and rendered fidelity
separately. Schema, adapters and analysis providers remain planned.
