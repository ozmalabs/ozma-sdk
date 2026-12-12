# Draft core: instruction map

**Status:** draft. It defines a draft JSON Schema and no wire messages. It
specializes the [common lifecycle](reference.md) for instructions given to
models and agents. It follows the protocol axiom of the ozma-ai research: a
model call instructs a machine, so the instruction is the program.

An *instruction map* is the canonical form of an instruction. Prose, a model
dialect and a rendered view are projections of it. Approvals, reviews and
dispatch bind to the map's content digest, never to a projection.

## Nodes

| Kind | Meaning |
|---|---|
| `goal` | The outcome the instruction asks for. Exactly one per map. |
| `scope` | Paths or resources the executor may write, may only read, or must not touch. Globs resolve against the stated root. |
| `invariant` | A property that must hold throughout, such as "fail closed" or "the journal schema is unchanged". |
| `decision` | A choice made by a named principal (`by`), with the nodes or areas it `applies_to`. |
| `acceptance` | A criterion for done, with `verified_by` naming the checks that establish it. |
| `check` | A command or test that must pass. |
| `question` | Something left open, which the executor reports on instead of deciding. |
| `rationale` | A short prose leaf explaining one node. Rationale carries intent; it adds no obligations. |

## Edges

`requires`, `forbids`, `verified_by`, `decided_by`, `applies_to`,
`conflicts_with`, `derived_from` (to an inherited rule set such as a
repository's agent rules), and `explains` (from a rationale to its node).

## Rules

- **Inheritance is explicit.** Rules a map inherits are nodes with
  `derived_from` edges. A map cannot drop an inherited invariant silently. A
  map that overrides one must carry a decision that says so.
- **Every acceptance node is verified.** An acceptance node with no
  `verified_by` edge is incomplete, and dispatch should refuse it.
- **Conflicts are found before dispatch.** Conflicts between decisions with
  overlapping `applies_to` must be resolved before the map is dispatched, and
  `conflicts_with` records the resolution.
- **Projections may be partial.** As with every IR boundary
  ([ir-boundaries.md](../ir-boundaries.md)), a rendering may omit nodes. It
  must report what it omitted, and it must not fill gaps from defaults. A
  prose rendering for an L0 model, a map with a schema primer for an L1 model,
  and a dialect for an L2 model are all projections.
- **Model-built maps are proposals.** A map compiled by a model from a
  person's prose stays a proposal until a principal confirms its rendering.
  The confirmation is recorded against the map's digest.
- **Authority comes from elsewhere.** A map states what is asked. It grants
  no access, budget or approval; those come from the grants and gates in
  force when it runs.

## Schema

[`instruction-map-draft.schema.json`](../../schemas/core/instruction-map-draft.schema.json)
encodes the map. Its `schema` value is `ozagia.instruction_map.v0`,
Ozagia's identifier, registered as a draft in the
[schema registry](../../registry.json). The schema matches Ozagia's strict
validator (`ozagia.core.instruction_map.validate`) in required fields, types,
id patterns, the scope path rule and the text rule. Text must contain a
non-whitespace character and no C0 or C1 control character other than tab and
line feed, and no bidirectional embedding, override or isolate. The
[vectors](../../../conformance/golden/instruction-map-draft.json) and
[suite](../../../conformance/suites/core/test_instruction_map.py) compare the
schema with Ozagia's validator and its gold and L2 corpus.

### Strict and proposal modes

A map carries no mode field. The caller chooses the mode and records it with
the map.

- **Strict** is the schema root. It applies to a map that may be confirmed or
  dispatched: every acceptance node has at least one `verified_by` entry.
- **Proposal** is `#/$defs/proposal`. It applies to a map a model compiled or
  a principal has not confirmed. The only difference is that an acceptance
  node may have `verified_by: []`.

A validator in proposal mode reports each acceptance node with an empty
`verified_by` as incomplete. It must not confirm or dispatch that map until
each such node names a verifier and the map passes strict mode.

### Rules not expressible in the schema

A conforming validator checks these in code.

- Node ids are unique across `invariants`, `decisions`, `acceptance`, `checks`
  and `questions`.
- Each `applies_to` entry and each `rationale` key names a node in the map.
- Each `verified_by` entry is the id of a check in the map or a test id
  (`tests/<path>` with an optional `::<name>`). The schema checks only the
  form.
- The canonical form (sorted keys, no insignificant whitespace, UTF-8 kept)
  is at most 16,384 bytes, and every string encodes as UTF-8, so a lone
  surrogate is invalid.
- Inheritance: each inherited rule is present as an invariant whose
  `derived_from` names it, and an invariant whose text differs from its rule
  needs a decision whose `applies_to` names it.
- Checks before dispatch. Each of these blocks dispatch:
  - an acceptance node with no verifier, or one naming an unknown check;
  - a write entry that overlaps a forbidden entry or lies outside the scope
    root;
  - two decisions with a shared `applies_to` target and opposite polarity;
  - a dropped inherited rule.

  Each scope, decision and inheritance block is resolved by a decision whose
  `conflicts_with` names every node in the finding. The polarity lexicon and
  glob comparison are in Ozagia's `docs/instruction_map.md`.
- Which values `checks[].command` may take is the caller's vocabulary, not
  part of the map.

## Measured

Ozagia's I0, I1 and I1b evals (local Qwen, L1) found the following. Details
are in Ozagia's `docs/plans/2026-12-11_instruction_ir.md`.

- On IFEval, an explicit requirements list adds 11 points over the prompt
  alone [+3, +19]. The same constraints as a JSON map add nothing over that
  list (−3 [−11, +4]). A map Qwen compiled itself trails the list by 6 to 9
  points.
- Qwen compiles prose into maps with audited recall of 83% on IFEval (about
  14% distorted) and 94–97% on InFoBench (1–2% distorted).
- On ten constrained Exercism edits, no arm differs significantly and no run
  broke scope.

What this implies:

- At L0 and L1, render the map as an explicit requirements list. The map's
  value is binding, checking, inheritance and translation, not comprehension.
- Model-compiled maps are proposals that a principal confirms, checked against
  the source for distortion, which matters more than omission.
- A native dialect (L2) needs a trained model and is not tested yet.
