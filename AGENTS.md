# Building Ozma applications

**Author the application once, as intents.** Every observable application choice
belongs in a versioned, machine-readable contract. If you can describe what the
application should do but the SDK cannot express, resolve, execute or verify it,
**report an SDK bug**. Do not fill the gap with application-specific UI code.
This applies to new features, migrations, prototypes, fixes and generated code.

## Before writing code

1. Read the [application model](spec/prose/profiles/application-interaction.md),
   [authoring profile](spec/prose/profiles/app-authoring.md),
   [interface intent](spec/prose/profiles/interface-intent.md) and
   [implementation status](docs/interface-intent-plan.md). Check actual schemas,
   consumers and tests. A draft specification or a working demo alone does not
   establish support.
2. Describe each user outcome in one sentence, without naming a toolkit. Include
   what happens automatically, when the user does nothing, on interruption and
   on failure. Write the expected state transitions and count external effects.
3. For every choice, identify the record and field that owns it, the resolver or
   provider that consumes it, and a test that observes it. A missing link is an
   SDK bug. Check [open gaps](docs/application-intent-bugs.md) before adding one.

## Author the contract

| Decision | What to declare |
| --- | --- |
| Identity and data | Stable scoped IDs, application and instance revisions, typed state, owner, selection, drafts and what survives a remount. Labels and row positions cannot identify targets. |
| Tasks | Exact service contract, revision, operation, arguments, preconditions, required capabilities, confirmation, updates, feedback and completion evidence. Distinguish local transitions from external effects. |
| Presentation | Semantic content roles, relationships, groups, importance, available commands, accessibility, navigation, modalities, timing and visibility. State what must remain reachable or perceptible. |
| Lifecycle | Creation, validation, undo, save triggers, idle and maximum delays, offline retention and consent, reconnect, retries, conflicts, cancellation, recovery and close behavior. |
| Background work | Trigger, schedule, priority, quotas, dependencies, checkpoints, interruption, idempotency, receipts and reconciliation after an unknown outcome. |
| Authority | Audience, disclosure, read/write scope, expiry, revocation and resource limits. Default live resources to read-only. Request the least authority needed. |

Use Application IR for state and task contracts. Bind InterfaceIntent to the
exact application revision. Reference tasks by stable ID. Reuse a shared SDK
profile for common behavior. Put application-specific values in the package.
Use OzmaDS for information, OzmaDelta for changes, OzmaFS for resource access
and OzmaPack for distribution. Use declared providers for effects. Where
reasoning or coordinated execution is needed, use Ocelot or Ozagia through
their respective contracts. Only claim integrations actually exercised.

## Keep the implementation boundary clear

- The application declares outcomes and obligations. The SDK supplies reusable
  resolution, transitions, controls and adapters. Providers implement algorithms,
  authorize effects and return evidence. Hosts supply capabilities, physical
  input, rendering, clocks, storage and transport.
- No new per-app browser, desktop or mobile views, `if app_id` branches, hardcoded
  menus, hidden policy constants, app-specific timers, callbacks that decide
  workflow, or arbitrary executable strings in a package. Existing examples that
  do this are migration work. Copying them perpetuates the bug.
- General-purpose code may schedule a timer or perform a write. Its reason,
  timing, target, permissions, completion and failure policy must come from the
  resolved intent. Moving a constant to shared JavaScript still leaves it in code.
- Do not invent an extension that only your app understands. A reusable extension
  needs versioning, schema and semantic validation, revision binding, capability
  negotiation, consumers, negative tests and documentation. An ignored mandatory
  requirement must prevent the affected operation. Never silently downgrade.
- Apply grants before disclosure and recheck at the effect owner. Bind consent
  to actor, target, arguments and revision. Revoke stale input. A timeout or
  missing reply is an unknown outcome: reconcile before repeating an effect.

### Example: save a document

Declare a save task, its owner and version precondition, then declare when the
task should run. An author can request save after editing settles, a deadline
during continuous edits, flush on departure, consent before local retention,
and suspension on conflict. The renderer reports edits and host lifecycle
events. A generic resolver schedules the bound operation. Only the receipt for
the submitted generation can mark it saved. Later edits stay dirty.

See the [bounded delivery example](python/ozma_sdk/contracts/document-save.json).
Change its idle delay in a fixture and prove that the same clients change
behavior. If a client keeps its own delay or ignores a required trigger, file a
bug. A Save button, an event listener or an unused JSON field is insufficient.

## When the SDK cannot do it

1. Reduce the gap to the smallest intent and observable failing trace. Search
   existing issues and the [SDK bug register](docs/application-intent-bugs.md).
2. Record or update a bug **in the same change**. Use the template below. Link
   an upstream issue when one exists. If the tracker is unavailable, commit the
   report locally in the register. Tell the user which behavior is affected.
3. Withhold the unsupported interaction and continue independent work. Do not
   bypass a guard, duplicate the interface, or mark the application complete.
4. When SDK work is in scope, fix the general contract and shared implementation
   first. Add tests with two distinct consumers or applications. Then migrate the
   application, remove the workaround and link the evidence before closing.

```text
SDK bug: <missing semantic capability> — open / blocked / fixed
Outcome and affected applications/hosts:
Existing contract, revision and missing field or consumer:
Minimal intent and reproduction steps:
Expected state, feedback and effect count:
Observed behavior and risk:
Safe behavior while unsupported:
Acceptance tests and evidence required for closure:
```

## Qualification and handoff

- Validate the actual admitted package, including its pin, revisions, typed
  references and capability requirements. Reject stale, duplicate, dangling,
  modified and unsupported mandatory bindings.
- Exercise the same package through a headless trace, a browser and a standalone
  application. Inspect both rendered surfaces. Compare intent IDs, selected
  identity, state transitions, owner receipts and effect counts. Test keyboard
  access, small surfaces, interruption, revocation and conflict. A WebView proves
  web reuse; independent native controls need separate evidence.
- Vary **only the intent** and verify both consumers change behavior. Add an
  application using existing capabilities without editing either renderer.
  If either check fails, report the SDK bug.
- Run the relevant [delivery checks](docs/delivery-ui.md). Use disposable data.
  Report tested hosts, untested behavior, unresolved bug IDs and any partial
  migration. Keep unrelated work and credentials out of commits.
