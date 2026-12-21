# Governed project delivery

| Node | Needs | Gate |
|---|---|---|
| A Relationships | — | Pinned structural anchors, ordinary review and endpoint checks |
| B Contracts | — | Typed assertions and host proof verification |
| C Organizations | — | Versioned teams, eligibility and revocation |
| D Choices | A, B | Explicit alternatives, conditions, exclusions and mandatory edges |
| E Capacity | C | Pools, unavailability, budget and duration scenarios |
| F Transfer | A, B | Reverify prior evidence against a new plan; no implicit credit |
| G Work orders | B, C | Durable human and agent claims, uncertain effects and reconciliation |
| H Browser | A, C | Review plan and proposal amendments through the existing enrolled grid |
| I Portfolio | E, F | Pinned plan comparisons and historical results |
| J Maintenance | B, F | Drift opens a remediation project; historical completion remains |
| K Native bindings | A–J | Evidence from document, code, inventory and infrastructure adapters |
| L Self-hosting | G, H, K | Actual OMP work order and remote publication observation |

Use Luna via OMP/tmux in groups of at most three. The first group implements primitives A–C, the second implements D/E/G. Host integration follows dependency order; independent reviews precede publication. Prior [comparative research](ozmadelta-project-research.md) supplies the process and coverage baseline.

## Running the examples

From a clean SDK checkout with `origin/main` at HEAD and OMP configured for `9router/cx/gpt-6-luna`, run `PYTHONPATH=python python3 examples/projects/delivery.py /path/to/new-directory`. Choose a new directory outside the repository. This invokes a real agent with a fixed inspection prompt. Run in an isolated trusted checkout; the prompt is not a sandbox. The second order checks publication with `git ls-remote`. The host checks the agent's answer against Git and independently repeats the remote read. It records the queue and causal ledger in the new directory. The example never pushes. Its two work orders cover release verification only; the implementation waves use separate OMP orchestration. Principal names stand for local roles within one process.

For interactive review run `PYTHONPATH=python python3 examples/coauthor/grid.py /path/to/demo` and open `http://127.0.0.1:8791`. Enroll separate browser profiles with `PYTHONPATH=python python3 examples/coauthor/grid.py /path/to/demo --enroll Alice DEVICE PUBLIC_KEY`, repeating for Bob and Carol. These demo users share the sheet's grants and a separate project database. Under **Delivery project**, load the plan, change the replacement JSON and give the amendment a reason. A second participant can amend the open proposal. A third can review the amendment and then the revised proposal. The chart shows the approved plan. Reloading discards local edits. `examples/coauthor/check_grid.py` exercises this flow with Playwright Firefox.

## Authority and evidence

Use `Changes.create` and the ordinary proposal protocol for `relation`, `contract` and `team` resources. `delta_relations.anchor` captures an object-key path and prior value. The authority checks both endpoints against exact local points; direct relation endpoints are excluded. `resolve` compares values across revisions and relies on the caller for revision provenance. Relationships describe intent; scheduling uses explicit plan edges and choice rules.

`Governed(changes, team_id, verify=verify, proofs=proofs)` uses the live version-1 roster. A request pins its `contract` ID and `contract_point`. A contract contains `checks` (field, op, expected) and an optional proof name in `proof`, or null. The trusted verifier must authenticate the observation and bind it to the attempt. Equality is type-sensitive. Numeric `gte` and `lte` and any named host proof must all pass. A missing or failed proof prevents credit. Supply a sound verifier for universal claims. Protect the ledger, callbacks and team selection as authority state.

`Governed.plan` takes explicit choices, conditions and exclusions, then resolves pool assignments using the supplied rates, integer budget, unavailable days and optional duration ranges. Review the resulting concrete baseline. Budget overruns are reported for admission policy to act on. Scenarios recompute staffing; they are estimates. `delta_portfolio.portfolio` snapshots selected baselines, a roster point and completion records through a ledger cutoff, then schedules remaining work together from day zero at that cutoff. Supply historical prices and calendars explicitly. Each selected project contributes its own work; avoid double counting a nested project and its parent.

`transfer(actor, project, old, new, node)` requires transfer and verification permissions, unchanged pinned request, assignee, capability and predecessors, and matching transferred prerequisite results. It reruns the verifier and contract. `delta_maintenance.monitor` checks a completed outcome again. A failed check opens a corrective project under the existing policy. Supply a pinned-contract request ID for explicit compensation. The trusted monitor needs genesis permission. Dispatch remains separate; check assignment suitability before acting. The host schedules samples and handles unknown observations and grace periods through the existing operations authority.

## Delivery boundaries

Keep `WorkQueue` behind a trusted host. `Work.enqueue` records a realization and then queues it; retry identical inputs after interruption between those writes. `Work.run` checks live eligibility and resolves a host handler. Invalid orders are held until operator release. Expired unstarted claims can be reclaimed. After start, an expired lease requires operator reconciliation with observed facts. Never infer an effect from a worker exit code. Handlers must enforce current target preconditions, fencing and deduplication at mutation time. Queue and external effects are separate transactions. Direct queue access, including `release` and `reconcile`, is for trusted operators only.

`delta_adoption` binds native document decisions, inventory publication, conditional code graph publication and approved provider execution to readback. `observe` appends a fresh read with the work attempt as parent. The host supplies native authorization, graph storage and language checks, provider leases and observation. Existing stores retain their own histories. See [integration tests](../conformance/suites/python/test_delta_governed.py) for executable examples.
