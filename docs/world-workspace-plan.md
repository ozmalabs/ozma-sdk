# World Graph, terminal and interactive workspace delivery

2026-12-17 · Companion to the [SDK DAG](sdk-delivery-dag.md) and
[interface-intent plan](interface-intent-plan.md). Normative design inputs:
[World Graph](../spec/prose/profiles/world-graph.md), [terminal](../spec/prose/profiles/terminal.md),
[resize](../spec/prose/profiles/terminal-resize.md). IDs are local to
`world-workspace-01`; external references are evidence inputs, not inferred
completion. All rows remain open for integrated acceptance. Implementations
belong in the Rust runtime and hosts; SDK owns shared contracts and fixtures.

The [research comparison](world-workspace-research.md) maps external systems
to the cases below. Use its negative cases as well as its successful mappings.

## Graphic Equalisation acceptance checks

Use the [worked review](world-workspace-ge-review.md) at the existing gates:

* **WW0 / WG1:** write the question without prescribing a renderer or solution.
  Name recipients, obligations, histories, acceptable actions, observations and
  who pays over what period. Check the three-way Queen example, then introduce
  an omitted recipient. Distinguish learning a fact from revising the question.
* **TR2 / TR3 / PW2:** replay the interrupted redraw, hidden suffix and unrelated
  edit cases. Test both a changed dependency and a genuinely independent edit.
  Require recovery of decisive detail or explicit insufficiency. Verify one
  receipt per owner-defined operation, not one per presentation or refresh.
* **WG3 / PW3 / PW4:** disconnect the effect recipient after acceptance. Check
  the missing outcome is detectable. Observe pressure upstream of prevention
  and test recovery with a substitute before pricing unused capacity as waste.
* **PW1 / WQ:** compare no change, removal and substitution, then combined load.
  Report adequacy, contribution and relative cost separately. Mark each valued
  path proposed, testable or established under named conditions. Record contrary
  evidence and the condition for reversing the choice. Trace parity alone cannot
  close these gates.

## Delivery order

| ID | Needs | Lead | Deliverable and acceptance |
|---|---|---|---|
| WW0 | — | SDK + controller | Crosswalk Infrastructure IR, Physical IR, Device IR, display scene, spatial sampling, Application IR, Document IR, Terminal Graph and Ozagia B1/B2. Freeze source revisions, identity joins, units, owners, aperture and losses. Register versioned companions and offline fixtures; preserve v1 readers and round-trip or refuse unsupported obligations. |
| TR1 | — | Terminal client + controller W3 | Baseline one unmodified shell and full-screen TUI through Alacritty/tmux over VPN. Inventory actual sync, geometry and transport capabilities. Replay rapid drags, partial UTF-8/VT, clears, delay, loss, monitor changes and three competing clients. No endpoint configuration prerequisite. |
| TR2 | TR1 | Rust renderer + OzmaOS | Connect frame latch to retained scenes, GPU fences and compositor feedback. Clip/pad on drag, bracket supported synchronized updates, bound holds and coalesce owner PTY requests. Reject late frames and stale input, resync missing deltas; prove final geometry and no observer resize. Test detected and pixel surfaces separately. |
| TR3 | WW0, TR2 | SDK + app hosts | Negotiate mixed flowing Document IR, exact code/command blocks, tables, graphics, widgets, VT and remote surfaces. Prove font substitution, warning fallback, Unicode cells, accessible order, exact copy, inert transcript and machine output. Two native clients reflow with zero remote resize requests; only the embedded legacy owner may resize. |
| WG1 | WW0 | Controller P2 + SDK | Rust scoped entity/claim and relation queries; start with Queen, spare, desk, cable, monitor, agent and lease. Prove offline identity without geometry, missing transforms, conflicting observations, incarnation replacement, reverse traversal, aperture filtering and revocation. |
| WG2 | WG1 | Device + spatial providers | Import one inventory and one spatial asset; map port and frame revisions, uncertainty and fidelity. Exercise a room-scale view and on-demand component detail. Test round-trip and unsupported export. Add specialist adapters only with named consumer evidence. |
| WG3 | WG1 | OzmaOS + resource broker | Branch Queen maintenance scenarios; test stale rebase, failed compatibility, retained tmpfs, rollback and human handoff. Use SDK RL1 evidence before real admission. No hypothetical bytes available to the scheduler. Compare rediscovery to predictions, never assume the upgrade occurred. |
| PW1 | WW0 | SDK + Ozagia | Pin one replayable event trace, actor/object bindings, guards and accessible alternatives. Run plain, illustrated comic and workshop grammars independently. Same IDs and event order, no invented facts or actions. Include an ordinary unmodified terminal source. |
| PW2 | PW1, TR3 | Client + Ozagia | Bind terminal-in-world, external CLI, text and spatial clients to one revisioned session. Test simultaneous participants with different grants, gesture-to-text, interrupted speech, stale review, lost reply and exactly one receipt. Bound recursion, test focus release and revocation. |
| PW3 | PW2, WG2 | Controller + media | Put an actual desk display in a twin. Verify view-only first, then scoped input and release. Trace cable/mode and route a test source to an authorized sink; retain fixed USB wiring. Test virtual lamp preview versus explicit operation on a fake actuator. |
| PW4 | PW2, WG3 | Ozagia + OzmaOS | Join authorized project journal, live agent identity and actual resource provider. An embodied agent explains pressure and offers scenarios. One confirmed plan, checked lease and independent receipt. Requires B2/B3 authority and approved live pilots. No worker spawned by changing views. |
| WQ | PW3, PW4 | Independent consumers | Compare identical source traces across physical, schematic, metaphorical and text views. Qualify each host/transport separately, including an 8 GiB-class client, degraded network and low-resource fallback. Publish residuals and rollback evidence before adoption. |

## First runs and evidence boundaries

### 18 December SDK priority

The offline exercises below already have a recorded run. To reproduce them,
exercise the unseen pairing and replay the [repeat-use cases](composition-without-pairs-research.md#the-time-dimension-pay-for-a-change-not-every-use)
through a counting test provider. Record discovery calls, attempted effects,
restarts, refusals and receiver-visible results. Include an unsafe-to-try case
where a check is required. Report fixture and real host coverage separately.
These experiments can proceed independently of live admission. SDK offline
checkpoint on `review/contract-coherence`: `conformance/golden/workspace-composition-repeat-use.json`
plus `conformance/suites/core/test_workspace_composition_repeat_use.py` and
`conformance/suites/core/workspace_repeat_use.py` exercise the held-out role
pairings and counted safe-default, warm, restart, active, unrelated-change,
incompatible-change, lost-reply and stale-incarnation cases. Exact focused
command from the SDK root (21 passed in that checkpoint):

```sh
python -m unittest conformance.suites.core.test_workspace_composition_repeat_use conformance.suites.core.test_application_composition_join conformance.suites.core.test_service_dispatch -v
```

The [Workshop example](../examples/workshop/README.md) uses scripted robots.
For the live-agent gate, require a separately authorized journal, provider
and observed effect. A successful offline replay covers neither identity nor
physical admission.
This is offline fixture-oracle evidence only: endpoint freeze/no-glue is
self-declared test input, counts are synthetic, and no actual request, host
restart, receiver effect, latency or transport was observed. The experiment
supports only the frozen role-contract slice, not general independent
composition. Leave PW, RL1 and consumer qualification gates open pending their
own proof.

**PW1/PW2 unseen pairing test:** independently supply a process fixture, a job
fixture, a table and an arena supporting the same declared roles. Freeze the
endpoints and resolver. Hold back one combination until qualification. Select
it with no new mapping, asset, prompt, code or configuration beyond choosing
the view. Check identity, available actions and receipts. Fail for hidden pair
lookups or mandatory generated glue. Remove one required role and verify an
explicit gap rather than invented semantics. Replay PID reuse, unsolicited actor
damage and one deliberate stop against the fixture; only the last may request
an effect on the current target. This is an open test, not workshop evidence.

Use the [independent composition experiment](composition-without-pairs-research.md#first-falsifiable-experiment)
to predeclare compatibility, test a new endpoint on each side, and account for
hidden profile or prompt work separately from qualification and runtime costs.

**WQ invitation test:** compare first encounters with the table and arena,
including people who walk past. Ask what drew them in and what they discovered.
Separate initial interest, enjoyment, understanding and operational accuracy.
Record novelty or familiarity as rival explanations for any advantage.

1. Start TR1 and WW0 independently. Use the recorded three-client case
   (338×87, 172×48, 95×51; tmux 3.4 `latest`, no advertised `Sync`) as one
   fixture, not universal defaults. Compare local, multiplexed and VPN paths
   on the same terminal workload. Measure frame interval p50/p95/p99, missed
   deadlines, visible mixed/blank frames, input-to-present latency, geometry
   convergence, bytes, CPU, GPU memory and PTY requests. Explicitly distinguish
   VT batching, coherent application snapshots and display scanout. Verify
   physical tearing with display capture; no software-only VSync claim.
2. Rust pilot `38d0a64`: `cargo test --locked --manifest-path rust/Cargo.toml
   -p ozma-interaction --test terminal_resize` exercised five policy cases.
   The mailbox is not wired to a production renderer. Mixed-region design
   `0fc2753` and playable case `fcdf0d5` describe targets, not conformance.
3. [Workshop](../examples/workshop/README.md) `a82d615`: `npm ci --ignore-scripts`
   then `npm test` in `examples/workshop`. Two session tests and a Firefox
   WebGL cross-client smoke passed in the original pilot. Chromium GPU process
   failed on that host; retest independently. Shared local token, scripted
   actors, read-only Ozagia snapshot and volatile receipts are demo boundaries.
   No durable journal, independent principals, general VT emulator, physical
   twin or production dispatch was qualified. Preserve this example as a
   comparison case for Rust/native and browser WASM clients.
4. First vertical slice: inspect the same Queen memory claim in the room and
   in its desk terminal, fork an installation scenario, change the evidence
   from a second client, reject stale promotion, and return to the live graph
   with zero physical effects. Repeat with a simulated provider and one
   explicitly approved action. Verify original facts, actor identity and
   receipts by a separate reader, not screenshot similarity.

For each row retain exact input and host revisions, command, trace digest,
observed result, omissions and independent reviewer. A skipped path remains
unassessed. On rollback retire bindings, revoke input, release and reconcile
leases and return to a permitted conventional view. Do not replay operations,
terminate the application, silently lose obligations or promote a candidate pin.
