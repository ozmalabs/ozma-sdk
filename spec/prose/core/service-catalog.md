# Service catalog — draft 1

A catalog lists services and hardware that are **possible**, whether or not
they are running or reachable now. The [catalog schema](../../schemas/core/service-catalog-v1.schema.json)
encodes entries, their offers, and what each offer needs before it can be
used. Store and launcher catalogs (Steam, Microsoft Store and similar), parked
VMs, sleeping servers and powered-down devices all use the same record.

## Entries and offers

An entry names a subject: either a service contract (`service`) or a hardware
resource (`hardware`), never both. `source` keeps the foreign catalog's system
and native identifier so an imported listing can be handed back unchanged.
Each entry has zero or more offers. An offer is one provider's way of
delivering the subject, with its own availability, steps, costs and power.

`availability.state` is an observation with a time and a source:

| State | Meaning |
|---|---|
| `ready` | Usable now. A `ready` offer has no outstanding steps. |
| `activatable` | Usable after the listed steps complete. |
| `starting` | Steps are in progress. Becomes `ready` only on fresh evidence. |
| `unavailable` | No known path to use; `reason` may explain. |
| `unknown` | No current observation. Not the same as `unavailable`. |

Being listed does not mean a service or device is installed, entitled,
reachable or authorized for the caller. Admission still goes through
[Control](control.md) and [scoped access](scoped-access.md). Authority to
start a step is separate from authority to use the result. See
[Reference core](reference.md), "Setup grant and installed binding".

## Steps

A step is one requirement, for example a 500 MB download, ten minutes of
setup, a purchase, a subscription, operator approval, waking a host, thawing
a frozen VM, or powering on a GPU. Steps form a dependency graph through
`after`, and the IDs it names must exist in the same offer. A step carries:

- `kind`: a core kind, or a namespaced extension kind (`vendor.example/name`)
  for anything else. Requirements are open-ended by design.
- `mustUnderstand`: if `true`, a planner that does not recognize `kind` must
  treat the offer as not activatable for that caller. If `false`, it may
  treat the step as an opaque wait.
- `measures`: any quantities with units, each marked `declared`, `estimate`,
  `upper-bound` or `observed`. Durations use unit `s` so planners can compare
  them; other units are informative. Times and sizes are estimates unless
  stated otherwise. An estimate is not a startup guarantee.
- `cost`: a decimal amount and ISO 4217 currency, charged once, per use or
  per period. Usage costs that apply after activation go in `usageCosts`.
- `satisfiedBy`: who must act, the provider, the caller, an operator or an
  external party (such as a store checkout).

## Energy

The catalog lets services and hardware stay dormant until needed while
remaining discoverable. This draft records the inputs for energy-aware
choices; it does not measure or guarantee savings.
An offer can declare its power draw in each state (`power`) and a `dormancy`
policy that returns it to `activatable` after an idle period. A planner can
then compare a ready offer against waking a lower-energy or better-placed one,
and hardware can stay powered down without disappearing from the mesh.

Listing, searching or planning must never start a step. Waking, thawing,
powering on or paying needs an explicit, authorized request. A probe that
would itself wake a device must not be used to refresh `availability`.

## Planning

A request states its tolerance: which kinds it understands, its deadline
in seconds and a budget per currency. Schema validation does not check the
step graph; a planner must check that every `after` names a step in the same
offer and that the graph has no cycle. The [conformance case](../../../conformance/suites/core/test_service_catalog.py)
uses a reference planner with these rules:

1. Prefer a `ready` offer when one exists. Plan only `activatable` offers
   otherwise; `starting`, `unavailable` and `unknown` offers are not chosen.
2. Exclude an offer whose step graph has a cycle or names a missing step, has
   a `mustUnderstand` step of an unknown kind, or whose one-time step costs
   exceed the budget in their currency. A cost in a currency the request has
   no budget for excludes the offer. `per-use`, `period` and `usageCosts`
   are reported but not counted against the budget.
3. Estimate time to ready as the longest path through the step graph using
   each step's largest `s` measure. A step with no `s` measure counts as zero,
   so the estimate is then a lower bound. Exclude offers over the
   deadline.
4. Among the remaining offers, choose the lowest declared ready-state draw.
   Report the steps and costs the choice incurs; do not execute them.

Other planners may weigh things differently. Whatever they do, the inputs
above must be enough to explain the choice.

No runtime endpoint, store adapter or power-management provider is qualified
by this draft.
