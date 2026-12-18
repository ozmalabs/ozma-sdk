# SDK apertures · one source, different decisions

An SDK contributor should be able to work on one record without reading the
whole standard. The view must also reveal when the answer requires evidence
outside that record. Start with an exact registered ID, schema path, URI or
invariant. Choose a purpose, then expand only the relationships that matter.

## Four local views

```sh
python3 -B tools/sdk_graph.py --aperture orient --subject org.ozma.interface-intent/1
python3 -B tools/sdk_graph.py --aperture implement --subject invariant:resource.observation --depth 0
python3 -B tools/sdk_graph.py --aperture review --subject org.ozma.service-contract/1 --depth 2
python3 -B tools/sdk_graph.py --aperture verify --subject org.ozma.service-contract/1 --depth 2
```

| Decision | Focus | Periphery |
|---|---|---|
| Orient: where does this belong? | Definition, owner, status, rule meanings | Declared dependencies and missing coverage |
| Implement: which distinctions must my record preserve? | Reviewed required fields, selected types, exclusions, reference bindings, explanation and check source | Neighbouring rules remain short reminders |
| Review: who might a change affect? | Reverse dependencies and reasons for affected invariants | Next expansion points and unknown external consumers |
| Verify: what should I test? | Rule-to-suite links and deduplicated check paths | Uncovered subjects and unassessed results |

Example: a lease observation must omit `kind` and `leaseId`. The event needs
both. An implementer focused on the observation sees its field constraints in
full and the event's purpose in one sentence. Focus on `invariant:resource.event`
to reverse that emphasis. Raising graph depth would answer a different question.

Depth counts contract relationships, not file aliases or internal schema
references. Zero keeps the subject and its rules. The default is one hop;
the local tool permits up to eight. Links retain their original direction even
when browsing dependents. Inspect `expand_from` to see which visible subjects
have further neighbours. `truncated: false` covers only this traversal of the
indexed graph. Absence of a rule means no declared rule here, never that all
changes are safe. Check paths are neither commands to run nor passing receipts.
Read the actual schema for optional fields, ranges and constraints beyond the
ledger. The full [graph](sdk-graph.md) retains aliases and internal references.

## What these views cannot authorise

This local tool assumes the caller may read the **entire** checkout. It builds
the graph once per invocation and indexes both directions for selective walks.
The snapshot identifies the complete graph inputs, including check sources.
Compare views only at the same snapshot. Output is bounded by hops, not by a
byte limit or a security policy. Never expose this CLI as a restricted API.

A future multi-user or Ozagia provider must apply [Control](../spec/prose/core/control.md#disclosure-apertures-and-grain)
at the source before traversal, including to identifiers, counts, residuals,
existence, repeated requests and snapshot changes. Derive the recipient's digest
from allowed inputs only. Reject missing grants, expire cached answers, enforce
revocation independently of attention and never expand by relaxing permissions.
Keep the same user decision across CLI, terminal and graphical projections.

## Remaining design obligations

- **G10:** test two recipients, a private consumer and a changing hidden edge.
  An authorised reviewer can learn of an unresolved prerequisite without its
  private details when specifically allowed. An unauthorised caller must learn
  neither the prerequisite nor its presence through a digest or count change.
- **G11:** separate cold indexing from warm lookup and prove invalidation with
  changed rules, aliases, negative lookups and grants. A narrow answer on its
  own establishes no computational saving.
- **G12:** derive Ozagia task context from the relevant approved graph slice.
  Retain mandatory inherited invariants even when the brief is short. If it
  cannot fit, report the missing obligation and withhold dispatch.
