# Terminal graph — draft 1

The [terminal graph schema](../../schemas/terminal/graph-v1.schema.json)
(`org.ozma.terminal-graph/1`) represents terminals as graph records, so that
existing tools such as ssh, mosh, tmux, screen, alacritty and xterm.js can be
represented, attached to and replaced one part at a time. A tool usually
combines several of the parts below; the graph keeps them separate.

| Record | Role | Examples |
|---|---|---|
| `endpoints` | A process or line that reads input and writes output: pty, serial console or other process. Carries `TERM` and the attributes that styles select on. | shell pty, USB ACM serial |
| `sessions` | Persistence and layout: windows, panes, scrollback and how the single pty size is chosen. | tmux, screen, Ozma node sessions |
| `transports` | How a session reaches a client, and what that path carries. | openssh, mosh, Ozma QUIC |
| `presentations` | One attached view of a session: renderer, representation, access, size and capabilities. | xterm.js, alacritty, a display widget |
| `styles` | Display intent applied to endpoints selected by attributes. | production terminals are red |
| `credentials` | A reference to authentication material and where it is held: Ozma, a vault or an agent. Never the material. | Ozma-issued ssh certificate, Vaultwarden ssh key, known-hosts entry |
| `clipboards` | A clipboard and where it lives: a presentation's device, an endpoint's host, or any other graph location. | macOS pasteboard, X11 selections, tmux buffers |

Records cross-reference by `id`; ids are unique across the whole graph.
Unknown members are invalid except under namespaced `extensions`.

## Transports

`kind` is `byte-stream` (ssh: the client receives the program's output) or
`screen-state` (mosh: the client receives screen updates and may skip
intermediate output). `scrollback`, `roaming` and `localEcho` state what the
path carries. Replacing one transport with another must report every property
that changes; replacing ssh with mosh is a declared loss of carried scrollback,
not an equivalent swap.

## Authentication

A transport's `auth` lists, in order, the `credentials` its client may try,
and optionally a `hostTrust` record for verifying the server. Ozma
authentication and vault-held keys are both credentials:

| `source.type` | Material held by | Examples |
|---|---|---|
| `ozma` | Ozma, issued for the authenticated Ozma principal | `ozma-session` for Ozma QUIC; short-lived `ssh-certificate` signed by an Ozma CA |
| `vault` | A vault reachable from the host, named by `vault`, `item` and optional `field` | ssh key, password or known-hosts entry in Vaultwarden, 1Password, HashiCorp Vault |
| `agent` | An ssh agent at a presentation or endpoint in the graph | the laptop's forwarded agent |

The graph holds references only; a record containing key material, a password
or a token is invalid. `release` states what leaves the holder:

* `sign-only`: the holder signs the authentication challenge and the private
  key never leaves it (vault ssh agents, Ozma CA, agent forwarding).
* `secret`: the value is released to the transport's client side for one
  authentication. Passwords are always `secret`. It is never sent to a
  presentation, the remote program or a log.
* `public`: host trust material only.

An `ozma-session` credential always has source `ozma`. Each use is a
`credential.use` scoped-access decision for this principal, transport and
credential: possessing a reference, or vault access granted for another
purpose, is not admission. A transport tries admitted credentials in order and
reports the ones withheld. Without admitted host trust, or with no admitted
client credential, the connection is refused; it does not fall back to
trust-on-first-use or to unlisted keys. Replacing one transport with another
reports any change in `auth` like any other property.

## Presentations

A session may have any number of presentations. `representation` is
`byte-stream`, `cell-grid`, `frames` (rendered video) or `transcript` (plain
text). Moving a presentation to a weaker representation is a declared change.
`access` is `observe` or `input`; it is the outcome of a scoped-access
decision, not a client claim. Each of `terminal.input`, `terminal.observe` and
`terminal.resize` is a separate operation under
[scoped access](../core/scoped-access.md). Input to a terminal is arbitrary
command execution on the endpoint.

**Indication.** Every presentation can learn how many presentations are
attached and whether any can send input. A presentation authorised to inspect
also learns each one's id, renderer, representation and access, and the size
owner. Hosts must not hide input-capable observers from someone typing.

**Size.** A pty has one size. `sizePolicy` chooses it:

| Policy | Size |
|---|---|
| `smallest` | Per dimension, the smallest participating input presentation |
| `latest` | The presentation with the greatest `lastActive` |
| `fixed` | `fixedSize`, changed only by `sizeOwner`; others letterbox or scale |

The size is recomputed on attach, detach, activity change and admitted resize
requests. A resize from an `observe` presentation, or under `fixed` from a
presentation other than the owner, is denied and changes nothing.

The actual multiplexer policy must be discovered, not assumed. See the
[resize and continuity pilot](terminal-resize.md) for local viewport changes,
coalesced PTY requests and independent native layouts.

## Terminal as a presentation preference (proposed)

See [World Graph and interactive workspaces](world-graph.md) for physical
objects, scenario branches, shared actors, nested views and effect boundaries.

`terminal` describes a preferred experience: fast keyboard interaction,
readable output, selection, history and composition with other tools. It does
not require monospace text, a PTY, a local process or a particular transport.
Resolve three questions independently: where state and actions live, what the
source exposes, and how this viewer wants to interact. A remote native app
can have a local terminal presentation; a local VT application can occupy one
region of a rich remote workspace. A terminal emulator is needed only for
regions whose behaviour actually depends on terminal emulation.

### Mixed content and typography

Resolve by region, not by a session-wide rich/plain switch. A native session
may interleave flowing paragraphs, headings, emphasis, inline code, tables,
diagnostics, command input, interactive views and opaque VT or video regions.
Reuse [Document IR](document-ir.md) for typed blocks, spans, links and logical
anchors, [font roles](../display-platform/fonts.md) for typography, and
[interface intent](interface-intent.md) for controls and obligations. Reuse the
application's state and effect bindings. A terminal theme may prefer dense
text and shortcuts while a desktop theme presents the same objects as widgets.

| Source contract | Viewer freedom | Invariant |
|---|---|---|
| Flowing prose | Proportional family, size, weight, spacing, emphasis, reflow | Text, reading order, accessible meaning and selection anchors |
| Source or command | Code face, syntax styling, soft wrapping, line numbers | Exact source when copied; no inserted wrap breaks, prompts or decorations |
| Addressed cells | Local glyph substitution, zoom, padding, clipping | Cell advances, wide/combining characters, cursor and mouse coordinates |
| Semantic task or result | Inline status, expandable detail, table, widget or plain summary | Stable identity, confirmed state, guards and permitted operations |
| Pixel surface | Scale, letterbox or embed | Pixels are not evidence of executable semantics |

Font family, role, weight, relative size, colour, variation axes and ligatures
are hints by default. Prefer role-based hints such as body, code and diagnostic;
honour local readability, accessibility and trust policy. A missing face falls
back locally. A font hint neither downloads an asset nor changes a PTY's
coordinate contract. Distinguish a mandatory warning from its preferred red
bold styling. Keep trusted host indications outside program-controlled styling.

Existing byte streams need no new markup. Keep the VT parser authoritative
for addressed cells; do not infer Markdown or actions from arbitrary output.
Optional recognized annotations must be removable without corrupting the base
view. Native sources can supply structured content directly; derive an inert
plain-text projection for search, logging and plain clients, and retain a
separate machine-readable result for pipelines. Never replay control sequences
from a copied transcript. Links and commands require explicit activation.
If a required interaction has no equivalent, report it rather than treating a
text rendering as a working control.

**Pilot:** show one Ozagia reply with proportional prose, a copy-exact shell
command, a live build status and an embedded legacy editor. Resize two viewers
independently and change font scale mid-stream. Keep reading position, draft,
selection and status identity stable. Only the authorized editor region may
request a PTY resize. Present the relayout as one [coherent scene](terminal-resize.md).
Verify a plain client conveys failure without colour and copying never executes.

These are proposed resolution semantics, not additional v1 `representation`
values. Use a negotiated, versioned companion for native content; retain the
existing v1 representation for legacy peers and describe any lost capabilities.

### Beyond the terminal: a playable workspace (design case)

A 3D game can be a complete interactive client of the same application. For
example, walk through a workshop, hear two agents discussing a blocked build,
ask one to explain it and hand a candidate to the other for review. The agent
can initiate dialogue, point to the affected component and answer follow-ups
against the same task history available from a plain terminal. The application
need not contain workshop, character, camera or animation logic.

Keep three kinds of state distinct:

* **Application:** agent identity, actual activity, task revision, decisions,
  evidence and effect receipts. Multiple avatars can represent one agent;
  creating a representation must not spawn another worker or model call.
* **Shared interaction:** participants, conversation, selected referents and
  intentional gestures such as pointing. Bind “review this” to a scoped object
  and revision at the gesture, not whichever object is closest at dispatch.
  A listener using text can receive a named reference instead of coordinates.
* **Presentation:** positions, animation, voice, scene dressing and local play.
  A character walking between rooms does not indicate task progress. If play
  itself has shared consequences, declare those as application state explicitly.

Render and simulate locally between semantic updates. Pausing the game, losing
visibility or unloading an area does not suspend the actual workers. A nearby
character may voice an authorized attention request; proximity is neither an
audience grant nor acknowledgement. Preserve a direct path to urgent decisions
when characters are distant, audio is disabled or traversal is inaccessible.

**Cross-view test:** one participant points to a change in the workshop while
another inspects the same reference in a terminal. A replacement revision arrives
before the handoff. Both views retain the original referent and show the change;
neither dispatches silently. A fresh, authorized handoff produces one review
request and one shared receipt. Switch the first participant to text mid-dialogue
and continue without restarting the agent or replaying the request.

[Workshop pilot](../../../examples/workshop/README.md): the terminal on the desk
and an external CLI share commands and project the same state as the room.
The display is a projection of application data, not a capture of the scene
containing it. Focusing the terminal changes the camera, not the session.

## Styles

A style selects endpoints whose `attributes` contain every pair in `select`
(an empty `select` matches all) and lists intents for `background`,
`foreground` and `font` (also `cursor`, `banner`, `border`, `title-badge`).
Colours are lowercase sRGB hex.

* **Precedence:** `organisation` over `user` over `program`. A program's
  OSC 10/11 colour request is a `program` intent; it never overrides a higher
  source. Overridden properties are reported.
* **Strength:** a presentation that cannot honour a `preferred` intent tries its
  `fallback` chain, then reports the property as degraded. A `required` intent
  it cannot honour is replaced by the first `alternatives` entry it supports
  (for example a banner on a display without colour); if none, the attach is
  refused. A required marker is never silently absent.
* **Readability:** when a background applies, the foreground must have a WCAG
  contrast ratio of at least 4.5:1. A preferred foreground that fails is
  replaced by black or white and reported; a required one refuses the attach.
* **Escape sequences:** OSC 0/2 title changes pass to a presentation only with
  explicit permission; otherwise they are removed. OSC 52 is never rendered;
  see [Clipboard](#clipboard).

Example: organisation style `production` selects `environment=production` and
requires background `#b00000` (alternatives: banner `PRODUCTION`, border),
prefers foreground `#ffffff` and prefers font `Comic Sans MS` with fallback
`Comic Neue`. xterm.js and alacritty show red and Comic Sans; a phone without
the font shows red and reports `font` degraded; a frames-only wall display
shows the banner.

## Clipboard

A clipboard is a graph record with a `kind` (`system`, `primary-selection`,
`ring` or `buffer`) and a `location`. A session's `clipboard` policy says where
its copies go and where its pastes come from:

* **`follow-active` (default, also when the policy is absent):** the clipboard
  of the session's active presentation, the input-capable presentation with
  the greatest `lastActive`. A copy made from the laptop lands on the laptop;
  when the user moves to the phone, the next copy lands on the phone.
  Observe-only presentations never receive copies.
* **`linked`:** explicit `links`, each naming any clipboard in the graph and a
  direction (`write`, `read` or `both`). Use it to share a clipboard with
  another node, a tmux buffer or a clipboard ring.

A program's OSC 52 write becomes a request only with `clipboard-write`
permission; a paste query (`?`) needs `clipboard-read`. Without permission the
sequence is removed. A permitted request with no resolvable clipboard is
refused and reported, never silently discarded. Clipboard reads disclose data
from the user's device to the remote program and are a separate scoped-access
operation from input.

## Native configuration

Native formats round-trip through the
[shared harness](../../../conformance/roundtrip/README.md) byte-for-byte:
`tmux-conf/3`, `alacritty-toml/0.13` and `ssh-config/1`. Session layouts use
the tmux `window_layout` string (`tmux-window-layout/1`), whose checksum and
pane count are verified against the window's panes.

Under the harness, carrying a directive through without interpreting it
counts as accepting it. Each draft dialect therefore covers only the subset
below, and import refuses any other directive (hooks, key bindings, plugins,
shaders, wildcard `Host` blocks and similar), naming its line. A real
`tmux.conf` with key bindings cannot yet be held by the graph; widening a
dialect means adding its interpretation, not passing lines through. The draft
subsets are:

| Dialect | Mapped to |
|---|---|
| `tmux-conf/3` | `history-limit` → `scrollbackLines`, `window-size` → `sizePolicy` (`manual` → `fixed`), `default-terminal` → `term` |
| `alacritty-toml/0.13` | primary background/foreground and normal font family → `user` style intents |
| `ssh-config/1` | literal `Host` blocks with `HostName`, `User`, `Port`, `ProxyJump` → transport targets |

## Adoption

Representing a running tmux or screen server does not move its processes.
Ozma may attach to it and present it; replacing it applies to new sessions or
after its clients detach. Removing the native tool must not be required to
adopt it.

## Runtime mapping (informative)

| Runtime | Mapping |
|---|---|
| `controller/terminal.py` | Node-held pty sessions with 10,000-line scrollback → `sessions` with `persistence: ozma`; ssh relay, USB serial and local pty paths → `transports` and `endpoints`. No published size policy, presentation list or styles. |
| `controller/terminal_bridge.py` | Cell grid with diff repaint and resize broadcast → `cell-grid` presentations. Single shared size; no per-presentation access. |
| `ozma-clipboard` | Agent clipboard and history ring → `system` and `ring` clipboards. No per-session routing or active-presentation default. |
| `ozma-auth/src/ssh.rs` | SSH key challenge authentication → principal evidence for `terminal.*` decisions. Inbound only; no Ozma-issued ssh certificate yet. |
| `controller/vaultwarden.py` | Hosts a Vaultwarden instance with controller OIDC → a possible `vault` source. No item references, `credential.use` decisions or ssh-agent signing are published. |

The reference semantics are in [`tools/terminal_graph.py`](../../../tools/terminal_graph.py)
and tested by
[`test_terminal_graph.py`](../../../conformance/suites/core/test_terminal_graph.py).
No runtime endpoint has been qualified against this draft.
