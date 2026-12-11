# Draft core: instruction map

**Status:** draft. It introduces no wire messages or acceptance rules yet. It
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

## Measurement first

The first measurement is Ozagia's I0 eval (local Qwen): prose against a map
plus primer, and a model compiling prose into a map. Its results decide
whether a schema file and a dialect follow. See Ozagia
`docs/plans/2026-12-11_instruction_ir.md`.
