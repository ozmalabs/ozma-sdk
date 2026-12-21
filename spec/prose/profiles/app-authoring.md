# Draft profile: authoring widget sets and apps

## Widget OzmaPacks

`ozma_sdk.ozmapack_widget.create` packages a single Widget IR JSON object or
an `org.ozma.authoring-package/1` widget set. `authoring-source` preserves the
exact source. Each `widget:ID` is a canonical JSON resource connected through
`relation:ID` (member-of) to the source. `inspect` checks identity, version,
source digest, reconstruction and membership at the selected generation.
One transaction holds up to 2047 widgets. Packaging checks do not replace full
schema validation, binding resolution, renderer admission or grants. Assets
referenced in source remain dependencies. A widget pack can be projected into
an OZMARO01 image for bounded reads without activating a renderer.

For tasks shared with web, native, terminal and noninteractive clients, see
the optional [application and interaction profile](application-interaction.md).

The SDK is the reference for third-party authoring. A widget set can define
reusable content; an app can compose widgets into named windows and connect
them to fabric capabilities. The authoring package is a portable source
artifact, separate from an installed app, a running instance, its projected
application/window graph, and the rendered remote UI or physical scene.

The artifact expresses **representational intent**: what the interface should
convey, what the user should be able to do, and which constraints matter.
A renderer resolves that intent through its aperture. A wall display might
present a large status and trend while a desktop app renders an interactive
chart with the same meaning. Layout, typography, interaction form and detail
can vary; preserve the required semantics and report unmet requirements.
Visual sameness is only a requirement where the author explicitly pins it.

## Optional representations and graceful degradation

An app can express intent at more than one resolution. A resolution can vary
independently in layout, amount of detail, interaction, or delivery surface;
it is not just pixel count. A source package needs only its base composition.
It does not have to ship variants, a renderer-specific layout, or a custom
fallback policy. Ozma applies sensible defaults for the target's aperture:
use a suitable native presentation, adapt layout and detail, and preserve
required meaning and actions. If the target cannot preserve them, return a
residual or use another admissible representation rather than claiming success.

Authors can optionally supply `representation.variants`, naming alternate
widget compositions and the target capabilities they require. In an app,
each variant names the existing `window` whose composition it can replace;
a widget-set variant has no window. Choosing one does not create a new app,
window or grant. An optional `fallback_order` ranks named alternatives for
the applicable window or set after the preferred representation cannot be
used. When absent,
the host's default policy can select among admissible representations; an
explicit empty list supplies no author-requested fallback alternatives.
Record the selected variant and policy. A suitable target may still adapt a
base or selected representation within its allowed aperture. Neither default
adaptation nor a custom fallback may drop a hard requirement or widen an
access grant. An author can make a visual or interaction constraint mandatory
where necessary; it is not inherited from the mere existence of an example.

Use the [draft authoring package schema](../../schemas/display/authoring-package-v1.schema.json)
and the existing [Widget IR](../../schemas/display/ir-v1.schema.json) for each
widget. Custom kinds use the Widget IR extension mechanism and a qualified
renderer profile. Window keys are logical names; widget lists preserve author
order. Every widget map key must match the widget's `id`; every window widget
reference must resolve within the package. Every declared binding that the
profile treats as required must be resolvable for activation. Arbitrary widget
sets and apps do not imply support for every extension or target.
In an app, a Widget IR `binding.source`, when present, references a package
`read` or `subscribe` binding. Each `actions[].key` references an `intent`
binding. Reusable widget sets may leave these inputs for the composing app
to supply. Duplicate JSON object keys are invalid.

## Authoring, setup, and delivery

1. **Define.** Assign stable package, widget, window and binding IDs. Author
   widgets with Widget IR, declare read, subscribe or intent interfaces, and
   add optional namespaced renderer hints. Keep source provenance and resolve
   packaged assets against the existing Display asset contracts. Store and
   validate package identity and version independently of asset and instance
   identity.
2. **Validate and install.** Check schema, references, required extension
   support and target eligibility. Resolve capabilities and interfaces against
   the host graph; do not encode deployment credentials or arbitrary host URLs
   as authority in the document. An optional unsupported binding can yield a
   declared residual or read-only presentation; do not activate a required
   effect silently without its binding. Artifact publication or installation
   grants neither access to observations nor authority to execute an action.
3. **Run.** Authorize sources and actions in the viewer or app's active context.
   An interaction can emit a typed intent and receive a scoped receipt. Keep
   presentation and action support separate: a target can render a widget yet
   lack its action capability. Bind application instances and windows to
   logical targets through the existing [Application Graph](../../schemas/display/application-graph-v1.schema.json).
4. **Deliver.** Lower to a supported renderer or Remote UI profile. Assess
   fidelity against the declared representational intent, including the
   meaning of data, available actions, accessibility, and any pinned visual
   constraints. Record the effective aperture, substitutions and residuals.
   A successful alternate representation can look different; a visual match
   that loses a required action or meaning is incomplete.

The draft defines declarative composition and setup. An app can use independently
qualified service or executable components through typed bindings; this draft
does not define a portable arbitrary-code runtime, grant ambient access to the
host, or require a publishing service. See the [widget set and app examples](../../../examples/authoring/README.md).

## Compatibility boundary

The existing [controller app architecture](../apps-architecture.md) describes
runtime fields such as `widgets_ir`, `fabric_bindings`, `source_endpoint` and
`action_endpoint`. It is not this manifest's encoding. A runtime adapter can
map advertised capabilities and deployment-approved endpoints to portable
bindings without interpreting legacy endpoint strings as grants. Existing
controller applications, asset packs and wire contracts retain their own
versions. Installation and rendering of this draft still need consumer
implementation and qualification.

Renderer conformance should check two visibly different realizations of the
same intent and a negative case where a required meaning or action is lost.
Pixel comparison is appropriate for a pinned visual requirement or the
regression test of a specific renderer, not as a general cross-target oracle.

An app can optionally declare `windows.<id>.required_semantics` as stable
profile predicate IDs. For example, a status presentation can require that it
distinguish `unknown` from `off`. Required read, subscription and intent
bindings used by the base window also remain requirements for its variants;
authors can explicitly mark a binding optional. A renderer assesses which
semantics it can preserve in the specific realization, including behavior and
accessibility where required. An unassessed or unsupported predicate cannot be
counted as satisfied.

The reference fixture policy tries adaptation of the base, then applicable
fallback variants in author order or stable ID order when omitted. This is
one deterministic policy, not a requirement to use that ordering in all
renderers. The [authoring fixtures](../../../conformance/suites/authoring/test_representation.py)
use declared target assessments; they exercise selection and residuals,
not production rendering or capability attestation.
