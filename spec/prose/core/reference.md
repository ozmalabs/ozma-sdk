# Ozma reference standard — draft core

**Status: draft.** The requirements below apply to implementations claiming
the relevant profile. This index does not promote existing drafts to stable
contracts or claim that runtime implementations already conform.

## Common model

| Term | Meaning |
|---|---|
| Scoped reference | An authority scope and logical identifier. Names are labels; a provider binding names the implementation and, when available, its incarnation. Replacing a binding need not change the logical identity. |
| Intent revision | An immutable expression of an outcome, requirements and optional preferences, with lifetime and activation semantics. A one-shot intent does not continually reassert its effect. |
| Resolution | Selected or admissible bindings, relevant graph facts and policy, proposed operations, and residuals. An unresolved choice can be a valid result. |
| Setup grant and installed binding | Authority to install is distinct from authority to use. A provider's supported operation is not installed merely because it was advertised or a setup command was sent. |
| Occurrence and application record | A scoped execution of a revision, with an attempt ID, selected binding, dispatch and acceptance, and separately attributed effect evidence. |
| Observation and assessment | A sourced, bounded claim and its evaluation against a requirement. Preserve event time, ingestion time, decision-time availability, coverage and subject incarnation. Distinguish planned, inferred, reported and verified claims. |
| Aperture | A scoped selection or bound. Authoring specificity, policy admission, build reduction and evidence disclosure have distinct semantics. An empty disclosure scope does not mean unrestricted access. |
| Residual | An unmet requirement or decision-relevant evidence gap, its cause and available recourse. Missing, withheld, stale and verified absent are distinct. |

## Composition without pairwise integration

See [research, counterexamples and the frozen-contract experiment](../../../docs/composition-without-pairs-research.md).

**N × M is the space of possible combinations, never the integration burden.**
Each producer describes its subjects, facts, operations and obligations once
against shared semantics. Each consumer describes the roles it accepts, what
it can realize and what it requires. Resolve from those declarations, intent
and policy. Adding either endpoint MUST NOT require editing the other side or
authoring a mapping for each pair. A required pair-specific configuration file,
generated translator or prompt recreates the same problem as bespoke code.

Test a compatible producer and consumer developed independently and previously
unknown to one another. Their first use must work from their own declarations.
Optional artistic choices can specialize a working result. If required meaning
is missing, report the precise gap; extend the reusable vocabulary or endpoint
capability rather than guessing from names or adding a pair exception. This
does not imply every combination is meaningful or qualified for every use.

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

### Well-formedness across profiles

Apply [Graphic Equalisation](../../../docs/world-workspace-ge-review.md) to
the claimed work, including prevention, recovery, understanding and experience.
Name the recipient, decision or consequence, deadline and conditions. A means
is a requirement only if the commitment depends on that means (e.g. a live
source rather than a recording). Ask what has since come to depend on it.

* **Adequacy:** check at the recipient. A sender receipt establishes delivery
  only to its stated boundary. Distinguish unknown, pending, failed and verified
  effects. Look upstream of correction before interpreting zero incidents.
* **Contribution:** trace expenditure through a relation to the work. Consider
  writes, retention, repeated search and changes with no path to the recipient.
  Test removal or substitution against a rival explanation. An idle reserve may
  supply a guarantee; a busy component may contribute nothing to it.
* **Comparative efficiency:** compare admissible alternatives including the
  current arrangement. Include inquiry, transition, contention, failure and
  upkeep over the relevant horizon. Report costs by party where no agreed
  exchange exists. Local savings do not prove an overall improvement.

For decisions, use the [whole-group test](../profiles/world-graph.md#what-a-representation-must-preserve).
Stop refining when an acceptable response is established and further inquiry
cannot justify its cost or meet another obligation. An omitted recipient,
constraint or alternative calls for revising the question and reassessing
affected conclusions, not just gathering more of the same data. Keep prior
evidence interpretable under its original brief. Reuse a qualified policy for
routine cases; this introduces no mandatory envelope or per-event deliberation.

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
