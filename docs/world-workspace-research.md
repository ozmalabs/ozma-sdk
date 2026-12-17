# Interactive workspaces: systems, research and experiments

2026-12-17 · Research for [world-workspace-01](world-workspace-plan.md).
These are design precedents, not dependencies or claims of interoperability.
The last column specifies what to test, including where a mapping breaks.

## Remote sessions, frame timing and rich output

| Source | Mechanism | Consequence for Ozma |
|---|---|---|
| [Mosh](https://mosh.org/) | Synchronize toward the latest server screen over an unreliable path. | TR1: skip superseded self-contained scenes, never arbitrary VT fragments. Measure history loss separately from current-screen convergence. |
| [Synchronized output proposal](https://gist.github.com/christianparpart/d8a62cc1ab659194337d73e399004036) and [Wayland presentation-time](https://wayland.app/protocols/presentation-time) | Programs can bracket output; compositor feedback distinguishes presented and discarded submissions. Neither supplies the other's boundary. | TR2: test interrupted mode 2026, unsupported mux, discarded frames and changing refresh rates. Measure parse, submit and presentation separately; check scanout independently. |
| [iTerm2 tmux integration](https://iterm2.com/documentation-tmux-integration.html), [WezTerm domains](https://github.com/wez/wezterm/blob/main/docs/multiplexing.md), [Ghostty](https://ghostty.org/docs/about) | tmux control mode exposes panes to a local GUI; domains group sessions; emulation can live in an embeddable library. | TR1–2: unmodified byte streams first, optional mux-aware mapping second. Reattach without launching replacement processes. Preserve one grid per legacy PTY even when chrome is local. |
| [DomTerm](https://domterm.org/) and [Warp blocks](https://docs.warp.dev/terminal/blocks) | Structured line breaking and folding; commands with navigable output. | TR3: retain block identity across reflow and search. Recognized prompts are not execution receipts. Test interleaved output and an opaque editor. |
| [Kitty graphics](https://sw.kovidgoyal.net/kitty/graphics-protocol/) and [Jupyter messages](https://jupyter-client.readthedocs.io/en/stable/messaging.html) | Separate image and placement IDs; MIME alternatives and transient display IDs. | TR3: two placements can render one result. Updating a display must not execute the cell again. Invalidate stale placements and supply inert plain output. |
| [Emacs overlays](https://www.gnu.org/software/emacs/manual/html_node/elisp/Overlays.html), [Rich console protocol](https://rich.readthedocs.io/en/stable/protocol.html), [Textual widgets](https://textual.textualize.io/guide/widgets/) | Buffer decorations, width-aware measurement and rich renderables. | TR3: font changes must not alter copied bytes. Test proportional paragraphs, tabular digits, code ligatures and a fixed-width TUI together. |
| [Acme](https://9p.io/sys/doc/acme/acme.html), [McCLIM](https://mcclim.common-lisp.dev/static/manual/mcclim.html), [Nushell](https://www.nushell.sh/book/pipelines.html) and [PowerShell](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_pipelines) | Contextual actions, typed presentation translators and structured pipelines. | TR3/PW2: let a displayed task fill a typed argument. Compare text, pointing and CLI selection of identically named objects. Never execute a label or parse a formatted table when typed results exist. |

## Embodiment and nested interfaces

[Dennis Chao, *Doom as an Interface for Process Management*, CHI 2001](https://www.cs.unm.edu/~dlchao/flake/doom/chi/chi.html)
describes psDooM, a game modification mapping processes to actors and damage
to priority changes or termination. Chao reports tens of thousands of daily
site visitors within a week. This is evidence of interest, not a controlled
estimate of beauty's effect on adoption. Autonomous actors also attacked each
other, causing real applications to disappear. For Ozma, retain the invitation
and make the pairing ordinary authoring: reuse a game host and a process
provider. Resolve actions through shared roles without a process-to-arena map.

| Source | Mechanism | Consequence for Ozma |
|---|---|---|
| [Comic Chat, SIGGRAPH 1996](https://grail.cs.washington.edu/wp-content/uploads/2015/08/comics.pdf) and [Microsoft's retrospective](https://opensource.microsoft.com/blog/2026/07/16/microsoft-comic-chat-is-now-open-source/) | Conversations become panels, actors, balloons and expressions. | PW1: test a radically different visual grammar on unchanged messages. Inferred mood is decoration. Check authorship, order, accessibility and transcript recovery across viewers. |
| [Park et al., Generative Agents](https://arxiv.org/abs/2304.03442) | Agents in a sandbox use observations, memory, reflection and planning to produce believable behaviour. | PW1/PW4: separate durable history from animation. Evaluate truth using receipts, not how convincing a character looks. Compare with a Bigville simulation in a distinct scenario scope. |
| [Godot SubViewport](https://docs.godotengine.org/en/stable/classes/class_subviewport.html) and [ViewportTexture](https://docs.godotengine.org/en/stable/classes/class_viewporttexture.html) | A render target can become a texture inside another scene. | PW2: separate surface from session. Share subscriptions across placements; test world → terminal → same world with bounded recursion, focus and audio. A clickable texture still needs an input path. |
| [OpenXR space location](https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrLocateSpace.html) | Pose is relative to a base space at a requested time, with validity information. | PW2: resolve pointing against the presented revision and valid pose. If tracking is lost before speech arrives, preserve the referent or ask; never retarget by proximity. |

## Physical objects, twins and simulation

| Source | Mechanism | Consequence for Ozma |
|---|---|---|
| [Brick relationships](https://docs.brickschema.org/brick/relationships.html) and [Haystack references](https://project-haystack.org/doc/docHaystack/Relationships) | Location, composition and flow express different relations. Typed references can imply directional relationships. | WG1: moving the spare onto a server changes location only. A room containing a sensor need not be its measured subject. Reject connectivity inferred from coordinates. |
| [NetBox cables](https://netboxlabs.com/docs/netbox/models/dcim/cable/) and [Home Assistant device registry](https://developers.home-assistant.io/docs/device_registry_index/) | Cable tracing depends on terminations and positions. Device identity, parentage and the device used to reach it are separate. | WG1/PW3: trace through a panel. A hub is not the endpoint. Replacing hardware at the same port invalidates old action bindings. |
| [W3C WoT TD 1.1](https://www.w3.org/TR/wot-thing-description11/) and [SOSA/SSN](https://www.w3.org/TR/vocab-ssn/) | Properties, actions and events describe interactions; observations and actuations have distinct subjects, procedures and results. | WG1/WG3: import affordances separately from grants. Reconcile a successful switch request with contradictory sensor evidence; keep both. |
| [AAS metamodel](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1/spec-metamodel/index.html) and [DTDL v3](https://github.com/Azure/opendigitaltwins-dtdl/blob/master/DTDL/v3/DTDL.v3.md) | Asset identity and submodels; telemetry, properties, commands, components and relationships. | WW0: reference versioned vendor submodels. Distinguish product-class characteristics from the inspected instance, even without a network endpoint. |
| [ETSI NGSI-LD API](https://www.etsi.org/deliver/etsi_gs/CIM/001_099/009/01.08.01_60/gs_CIM009v010801p.pdf) and [W3C PROV-DM](https://www.w3.org/TR/prov-dm/) | Temporal context and entity relationships; derivations involving entities, agents and activities. | WG1: retain source and observation time per claim. Reproduce an earlier decision when delayed observations arrive. Keep provenance distinct from access control. |
| [IFC IfcProduct](https://standards.buildingsmart.org/IFC/RELEASE/IFC4x3/HTML/lexical/IfcProduct.htm), [STEP Part 21](https://www.loc.gov/preservation/digital/formats/fdd/fdd000448.shtml) and [OpenStreetMap elements](https://wiki.openstreetmap.org/wiki/Elements) | Product placement, engineering exchange and geographic nodes, ways and relations serve different scales. | WG2: resolve a room-relative desk without Earth coordinates. Preserve the STEP application protocol; a map feature or design does not prove installation. |
| [OpenUSD glossary](https://openusd.org/release/glossary.html) and [glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) | Layered opinions, variants and payloads versus efficient runtime scene delivery. | WG2: compare two variants over one assembly; deliver only visible assets. A stronger visual layer cannot override an observation. Keep units, transforms and export losses. |
| [URDF](https://github.com/ros/urdfdom) and [SDFormat link semantics](https://sdformat.org/spec/1.12/link/) | Links, joints, distinct visual and collision geometry and poses relative to named frames. | WG2/WG3: an animated door, collision clearance and actual latch state are distinct. Reject missing transforms and test a moving assembly at two times. |

## Integration sequence

Compare the unmodified VT path with a semantic client on the same trace.
Then pair one inventory source (NetBox or Home Assistant) with a glTF asset.
Use explicit source mappings, not name matching. Compare original and projected
representations with the source disconnected, the viewer restricted and one
object replaced. Measure fidelity, user task completion, wrong-target events,
memory and latency independently. Defer general-purpose CAD, ontology and
simulation importers until a named consumer requires them.
