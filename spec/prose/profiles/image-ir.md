# Image IR: visual assets, previews and icons (draft model)

An image is a first-class item in the [storage graph](storage-graph.md). The
graph can describe its native visual structure, regions, and representations.
It can also associate a preview or an icon with any item, including items
that are not images. Use the [object storage profile](object-storage.md) for
revisions and [Document IR](document-ir.md) for images and figures in documents.

## Native images and visual structure

Preserve the source revision and native format. Start with established formats:
PNG and JPEG for raster, SVG for vectors, and format-specific profiles for
animation, layers, and multi-image containers. A vector projection can expose
groups, paths, masks and references; a raster projection can expose dimensions,
channels, orientation and color profile. A flat raster cannot recover lost
vector structure or editable layers. Retain authorized native source and
residuals when the projection cannot preserve a construct.

Represent regions and annotations as typed graph data scoped to a named image
revision and coordinate system. Record orientation, crop and scale mappings
to derivatives; report an unresolved region if mapping cannot be established.
Distinguish native metadata, human annotations and derived claims such as a
detected object, OCR text or caption. Derived claims carry producer provenance
and confidence where available. Authorize predicates and output for region
search, similarity search and captions; a derived view can disclose protected
content even when it never returns the original image.

## Visual roles and resolution

| Role | Graph meaning |
|---|---|
| Original or alternate representation | Bytes or native structure representing a named image revision. Declare whether it preserves exact bytes, visual appearance, editable layers or other requested properties. |
| Preview | A derived view of a named source revision with a recorded recipe and generator revision: for example a thumbnail, rendered document page or video poster frame. |
| Icon | A symbolic asset for an item, type, app, action or state. It may come from an author, provider or theme and be reused across unrelated items. It does not assert what the contents look like. |

An item can have all three. A document preview can be its first page; the icon
can be a generic document symbol. A client can permit icon fallback when a
preview is unavailable, but the result identifies which role was delivered.
Previews and icons can themselves be image items or bounded representations.

Resolve by role, subject/revision, size, density, purpose and required
fidelity. Icon selection may also use theme, contrast, direction and state.
Prefer portable semantic icon names where the binding supports them; see the
freedesktop [Icon Theme](https://specifications.freedesktop.org/icon-theme-spec/latest/)
and [Icon Naming](https://specifications.freedesktop.org/icon-naming-spec/latest/)
specifications. Keep accessible names and alternative text separate from
pixels. [Display IR](../display-overlays.md) governs presentation and placement.

Discovery advertises existing or generatable variants without triggering
generation. Authorized preview jobs use the existing materialization and
cache lifecycle. Key a derivative by the exact revision, recipe, generator
revision and authorization scope. Recheck derivative access at delivery,
including offline reuse. A source update never retargets a pinned preview.
A public icon may be reusable even if its association with a private item is
protected. Opening or previewing an asset does not execute its active content
or authorize fetching external references.

## First SDK slice

Define graph records and resolve operations for image, preview and icon roles,
region anchors and derivative provenance. Qualify a raster thumbnail, an
SVG/theme icon, and a document page preview. Test crop/orientation mapping,
pinned previews after source changes, denied thumbnail disclosure and explicit
icon fallback. Measure source recovery and visual fidelity separately. Schema,
adapters and image-analysis providers remain planned.
