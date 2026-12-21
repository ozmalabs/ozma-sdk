# Review a change to a change

From the SDK checkout run:

```sh
PYTHONPATH=python python3 examples/projects/run.py project.html
```

The example models the eleven work items in the [implementation DAG](../../docs/ozmadelta-project-dag.md). It proposes turning release into a milestone, amends the proposal title, reviews both changes, then creates a release rollup. It prints a JSON report and writes an HTML Gantt chart. Durations are illustrative. The example deliberately records no completed work: it has no provider evidence. It uses a temporary ledger and synthetic principals.

## What an amendment changes

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ozma_sdk.ozma_delta import Changes, Ledger

with TemporaryDirectory() as root:
    ledger = Ledger(Path(root) / 'ledger')
    changes = Changes(ledger, 'works', authorize=lambda *_: True, admit=lambda *_: True)
    changes.create('host', 'rules', 'policy', {'reviewers': ['reviewer'], 'quorum': 1})
    base = changes.create('host', 'capacity', 'request',
                          {'outcome': '1000/day', 'contract': 'meter/1'}, policy='rules')
    change = changes.propose('alice', 'raise', 'capacity', base, 'Expand',
                             {'outcome': '2000/day', 'contract': 'meter/1'})
    amendment = changes.propose('bob', 'phase', 'raise', change, 'Phase one', {
        'title': 'Expand in phases', 'desired': {'outcome': '1500/day', 'contract': 'meter/1'}})
    changes.review('reviewer', 'phase', amendment, True)
    assert changes.read('alice', 'capacity')['point'] == base
    amended = changes.read('alice', 'raise')
    changes.review('reviewer', 'raise', amended['point'], True)
    assert changes.read('alice', 'capacity')['value']['outcome'] == '1500/day'
```

`review` returns the decision point. Read the target separately for its new point. `history(actor, key)` returns every immutable version. `diff(actor, proposal_id, point=...)` compares a proposal with its pinned target. Each leaf edit has a path and two presence lists. `[]` means missing; `[null]` means present with JSON null. Arrays are whole values. `delta_difference.apply_difference` checks old values before returning a detached result.

## Trust and lifecycle

Replace both permissive callbacks in the example. Authenticate principals at the host. `authorize(actor, action, scope, key)` controls `create` for trusted initialization, `submit` for a new proposal ID, `read`, `propose`, `review`, `realize`, `capability`, `reference` and `verify`. Capability keys are capability names; reference keys are ledger points and must be checked against their source authorities. `admit(actor, key, kind, old, candidate)` examines the final resource candidate on submission and again at acceptance. Only literal `True` admits it. Callbacks run inside transactions; use bounded checks without side effects or nested writes. Protect the ledger itself: resource records carry full values, including proposed ones. Use authorized projections for disclosure. Replicas retain facts; they do not automatically become writable authorities.

Any proposal can itself be amended while open. The new proposal targets the exact current point, including votes. An intervening vote makes the amendment stale. Once accepted, a later correction targets the new authoritative version. Old votes stay visible in the earlier history and do not count towards the revised proposal. Contributors cannot approve their own result. The current policy supplies the eligible reviewer list and quorum. A changed policy requires new submissions. Keep a viable set of independent reviewers and an externally governed recovery procedure.

## Projects and evidence

`Projects(changes, verify=verify).baseline(actor, plan)` resolves member IDs to immutable points. Create a resource of kind `project` using that value. Amend it with `Changes.propose`, just like the example. `view(actor, key, point=baseline)` returns the selected plan's recorded results, board, assignments, milestones, schedule and Gantt HTML. The historical point selects a plan revision; it does not freeze the time at which its results are queried. Use ledger cutoffs for as-of reporting. New plan revisions start with no credited results. An unfinished subproject pinned to a superseded baseline may require a parent amendment.

Each node has `parents`, integer `duration`, `assignee` and `capability`. All parents must be satisfied. The dependency schedule gives earliest dates and one deterministic critical path. The forecast includes unconstrained latest dates and float, plus a separate deterministic schedule with one slot per assignee. Zero-duration milestones still require evidence. No calendar, lag, resource optimization, cost or uncertainty model is assumed.

`realize(actor, key, baseline, node, reference)` links a candidate artifact to the exact request and completed prerequisites. Alternatives can coexist. `dispatch(..., handlers)` passes `(attempt_point, pinned_request, reference)` to the host's registered capability handler outside the transaction. A handler can enqueue a human or agent work order. It must deduplicate by attempt, recheck the live baseline and enforce target preconditions. Dispatch has no exactly-once guarantee. The SDK does not execute commands supplied by a plan.

Append the resulting observation to the ledger with the attempt as a parent. An independent verifier calls `satisfy(actor, key, baseline, node, attempt, evidence)`. The host's `verify(pinned_request, attempt, evidence)` must validate the declared contract, provenance and observed outcome. Reachability alone is insufficient. A subproject requires all its own results first. `rollup` submits the project point and direct pins to `MetaChanges` on the same ledger. PR decisions and observed delivery remain separate.
