# Existing IR contracts in the reference

This index maps existing encodings to [common semantics](core/reference.md).
It introduces no new fields, schema identifiers, acceptance rules or wire
messages. Apply a graph mapping only where the producer supplies the necessary
scope and correspondence. A projection may be partial; preserve unsupported
or lost meaning in its result rather than filling it from defaults.

## Device and firmware

| Existing boundary | Reference interpretation |
|---|---|
| [Device IR](../schemas/device/ir-v1.schema.json) program, buses and limits | A typed device program and its bounded operations. Its `id` identifies a definition, not a physical asset, installed instance or device incarnation. Resolve bus identifiers in the program's scope; a bus declaration does not establish physical attachment or authorization. |
| Device IR planning, evidence and outputs | Potential operations and output definitions describe capabilities. A run's output can become an observation once associated with the actual binding, run, evidence source and time. The program's provenance describes its source, not the observation's source. |
| [Partial import](../schemas/device/partial-import-v1.schema.json) | Intermediate translation with completeness and semantic loss. Partial input may be useful for authoring without being executable, authorized or equivalent to the original. |
| [Firmware manifest](../schemas/device/firmware-manifest-v1.schema.json) | A target-bound composition of core, HAL and modules. Package and image identities are distinct from deployment bindings and observed firmware versions. |
| [Firmware provenance](device-firmware-provenance.md) | Methods, builds and transitions are descriptive claims; they do not execute firmware updates or grant access. |
| [HAL requests](../schemas/device/device-hal-request-v1.schema.json) | Bounded operations and results for a selected target. Use the [firmware core](device-firmware-core.md) for execution limits and grants. A valid request does not grant access; a result describes what the HAL reported, with the effect guarantees of that operation. |

Keep the schema URI and the in-document revision distinct. The existing
Device IR control operations and firmware composition rules retain their
current encodings. Signature and build inputs retain the bytes and ordering
specified by their own contracts; graph equivalence does not change them.

## Application and display

| Existing boundary | Reference interpretation |
|---|---|
| [Widget IR](../schemas/display/ir-v1.schema.json), [source](../schemas/display/source-v1.schema.json), [translation report](../schemas/display/report-v1.schema.json) | A widget definition uses IDs local to its containing artifact. Bindings describe dependencies; reports describe translation and omissions. Neither asserts installation, authority, or rendered fidelity. |
| [Authoring package](profiles/app-authoring.md), [asset pack](../schemas/display/asset-pack-v1.schema.json), [font](../schemas/display/font-v1.schema.json) and [vibe](../schemas/display/vibe-v1.schema.json) | Authoring, distribution and presentation inputs have separate lifecycles and identities. Installing or trusting an asset does not authorize a fabric operation. |
| [Application Graph](../schemas/display/application-graph-v1.schema.json) | A projection of application/window/surface relationships. Graph revision and node IDs are scoped to the projecting producer. An authoring window name may map to more than one running instance. Match via the producer's binding, never by a coincidental equal string. |
| [Physical Scene](../schemas/display/physical-scene-v1.schema.json) | One presentation's spatial scene. Its viewport and bounds are local presentation coordinates; they do not assert Earth-referenced location, render fidelity, or input support. |
| [Remote UI](../schemas/display/remote-ui-ir-v2.schema.json), [display wire contract](../proto/ozma/v1/display.proto) | Delivered keyframes, deltas, inputs and events belong to their stream/session scope. A renderable widget, an advertised action, and a currently authorized interaction are distinct. References do not become durable graph identities on replay. |

The legacy remote-display envelope and controller app records have existing
consumers. Keep adapters reading them until an explicit translation,
compatibility test, and deprecation decision are available. The new authoring
package is a separate source format; no current envelope or manifest is an alias.

## Protocol and shared semantics

| Existing boundary | Reference interpretation |
|---|---|
| [Wire IDs](../proto/ozma/v1/ids.proto), [capabilities](../proto/ozma/v1/capability.proto) and [sessions](../proto/ozma/v1/session.proto) | Resolve typed IDs in their wire scope. Capability advertisement is a claim about support; negotiated session state has session scope and cannot grant persistent installation. |
| [Actions](../proto/ozma/v1/action.proto) | The wire action and its result describe an invocation. A durable intent revision, setup grant or independently verified effect requires its own scope and evidence. |
| [Wire aperture](../proto/ozma/v1/aperture.proto) | The empty dimension map is unconstrained at this encoded boundary. A projection with no allowed disclosures or capabilities needs an explicit restriction in its own contract; it must never be mapped to unconstrained by default. A policy evaluation receipt is not an execution receipt. |
