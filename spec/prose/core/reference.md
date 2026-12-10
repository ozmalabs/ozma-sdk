# Ozma reference standard — draft core

**Status: draft.** The requirements below apply to implementations claiming
the relevant profile. This index does not promote existing drafts to stable
contracts or claim that runtime implementations already conform.

## Intent and attention

Ozma has two core concerns:

- **[Intent](temporal-intent.md):** What outcome does someone want, and when
  is it useful? Resolve it against available capabilities and current
  authority, and record what actually happened.
- **[Attention](attention.md):** What needs to reach someone's attention,
  when, and through which permitted surface? Present what helps them decide
  or act, with no more interruption than the situation warrants.

Keep them linked and independently governed. An intent can succeed without
interrupting anyone, and an observation or alarm can warrant attention without
asking Ozma to change anything. A notification can explain a blocker, ask for
an explicit decision, or offer to resume an earlier intent. Presentation and
acknowledgement are not authorization to act. Graphs, providers and transports
describe how the two concerns are fulfilled and evidenced.

### Conversation in the Seldon manifold

Following Ocelot, the reference model treats conversation as communication events
in the Seldon manifold: the family of futures reachable from the current state over a given
horizon and at a given resolution. A turn is one possible grouping of events.
Events may overlap, interrupt, repair a reference, or update common ground
without initiating a new goal. A provider observation may change the family's
reachable outcomes while the participants are silent.

Keep the observed history, evidence for possible continuations, and selected
continuation distinct. For example, “stop talking” can end a presentation
while a download remains active. “Cancel the download” targets the provider
operation and needs a different grant and receipt. If the addressee or referent
is unresolved, clarification or deferral can remain reachable. Planners may
consume permitted projections of this state. Candidate selection does not
admit an effect, establish speaker identity, or promote a correction into a
standing preference.

#### Simple conversation view

A peer can implement the observable interaction with a request/reply handler,
dialogue state machine, or event stream. It need not construct a manifold,
enumerate possible futures, or keep a candidate ledger. The following mapping
describes meaning at the boundary; field names and encoding are binding choices.

| Reference model | Simple peer view |
|---|---|
| Observed communication event | A message or update, with a scoped reference to the request, question, or presentation it concerns when correlation is needed. A synchronous exchange can supply that reference implicitly. |
| Grounded continuation | An answer, a proposed action, or a question for the user. Export only the selected content permitted for this audience. |
| No grounded continuation | Ask for clarification, defer, or report that the request is unsupported. An unresolved reference is not a default target. |
| Effect or presentation evidence | A status for the relevant operation or presentation, such as pending, completed, failed, or unknown. Only report the status the peer can substantiate. |

For example, a turn-based peer can map “stop talking” to stopping the active
spoken reply and acknowledge “Speech stopped.” The download remains pending.
If the same peer receives “stop” while both are active and cannot resolve the
target, it can ask “Stop the reply or cancel the download?” A reply selects
the referent; cancelling still needs admission and provider confirmation.

On import, a simple reply establishes only the message and status it actually
reports. Omitted alternatives, grounding evidence, speaker identity and grants
remain unknown. If a peer cannot preserve a required distinction (for example,
which of two pending questions a “yes” answers), clarify or decline that
interaction rather than silently converting it into an action.

The [paired trace](../../../conformance/golden/conversation-projection.json)
shows a bounded manifold view (`reachable`, `selected`) beside the exported
request/reply view (`simple`). Its horizon is the current decision and its
immediate effect; it distinguishes presentation and provider operation. The
`grant` fixture is host-side test context. Only `simple` is returned to the peer.
`$qN` denotes a fresh opaque question reference, echoed in `reply_to`.
The [SDK conformance consumer](../../../conformance/suites/core/test_intent_attention.py)
checks this projection independently of the runtime binding.

The Python controller binding `controller.voice_conversation.SimpleConversation`
handles the stop/cancel exchange. Keep one instance per authenticated audience
and exchange, serialize `request(text, reply_to=...)` calls and export
`Reply.project()`. Supply audience-safe operation references. Bind `stop_speech`
to the named presentation and `may_cancel` to the caller's current grant for
the exact download; `cancel` must enforce authority at dispatch and return true
only on provider confirmation. Return false for an unknown outcome. A fresh
request supersedes the pending question; references expire after 30 seconds
and do not survive restart. This binding neither authenticates the transport
nor models asynchronous provider receipts or constructs a candidate ledger.

## Common model

| Term | Meaning |
|---|---|
| Scoped reference | An authority scope and logical identifier. Names are labels; a provider binding names the implementation and, when available, its incarnation. Replacing a binding need not change the logical identity. |
| Intent revision | An immutable expression of an outcome, requirements and optional preferences, with lifetime and activation semantics. A one-shot intent does not continually reassert its effect. |
| Attention request | A scoped request to make an audience aware of something, with permitted content, a useful delivery window and an acknowledgement policy. Presentation and acknowledgement have their own evidence. |
| Resolution | Selected or admissible bindings, relevant graph facts and policy, proposed operations, and residuals. An unresolved choice can be a valid result. |
| [Fulfillment declaration](fulfillment-declaration.md) | Scoped, versioned link from an outcome and subject to a provider operation and its evidence. Advertisement does not grant use or establish any effect. |
| [Intent planning service](intent-planning.md) | Discoverable provider of plan proposals for scoped intent. Proposing a plan is distinct from admitting, executing or fulfilling it. |
| Setup grant and installed binding | Authority to install is distinct from authority to use. A provider's supported operation is not installed merely because it was advertised or a setup command was sent. |
| Occurrence and application record | A scoped execution of a revision, with an attempt ID, selected binding, dispatch and acceptance, and separately attributed effect evidence. |
| Observation and assessment | A sourced, bounded claim and its evaluation against a requirement. Preserve event time, ingestion time, decision-time availability, coverage and subject incarnation. Distinguish planned, inferred, reported and verified claims. |
| Aperture | A scoped selection or bound. Authoring specificity, policy admission, build reduction and evidence disclosure have distinct semantics. An empty disclosure scope does not mean unrestricted access. |
| Residual | An unmet requirement or decision-relevant evidence gap, its cause and available recourse. Missing, withheld, stale and verified absent are distinct. |

## Intent and authority

Room-level coverage uses evidence for the selected pass. A final observation
may supersede an earlier one only when their scope and causal order establish
replacement. For unordered reports, conflicting cleaned and skipped claims
remain an explicit residual and the coverage assessment is unknown.

### Peer-selected languages

Peers may use any mutually agreed representation and interaction sequence
that preserves the selected contract's observable behavior. Keep grants,
failure outcomes, ordering and effect evidence intact. A private display IR,
for example, must preserve both atomic frame changes and input targeting.
At boundaries requiring exact bytes, the adapter emits the specified encoding.

Discrete interactions may bind directly to graph-native intent. Continuous
input can be admitted at session or stream boundaries. External interpretation
must preserve scope, requirements and timing, and link its proposal to the
authored input; the SDK does not prescribe an interpreter or its wording.
See [temporal intent](temporal-intent.md) for lifetime, occurrence and effect
boundaries.

Evaluate native intent deterministically under the same declared inputs and
effective policy. Conforming implementations agree on mandatory language
semantics; they can choose different deterministic policies where intent and
the standard leave a choice open. Ozma defaults and example traces are not
mandatory route preferences. No default or observation creates a grant or
widens an enforced permission aperture. Authorization to install, invoke,
read inputs, or disclose a derived result must be evaluated separately.

## Evidence and sufficiency

Use the grain sufficient for the question. A local forecast can answer an
ordinary weather question without a building model. A claim about a building
effect needs evidence of the appropriate subject, coverage and freshness.
Approval, command delivery and verified effect are independent; a later
assessment must not rewrite what was knowable when a decision was made.
Report uncertainty when it affects the decision, not merely because a finer
model is possible. Advice and inferred practices do not authorize actions.

## Profiles and conformance

The [lighting setup profile](../profiles/local-lighting.md) is the first
exercised reference slice. Device, Firmware/HAL, Display, Application Graph,
and session encodings remain under the [existing SDK index](../../README.md).
The [reference index](../../README.md#reference-index) records other draft
profiles and their evidence. Person, physical, energy, observation and
institutional contracts are candidates for subsequent profiles. Optional
profiles must state which operations and evidence they support rather than
claiming general conformance on the strength of one operation.

Conformance vectors can pin a policy and assert its exact trace while other
policies remain valid. No live service or device is required for these vectors.
Live authority, interoperability and physical performance are separate
qualification claims.
