# Draft profile: Home Assistant mesh coverage

**Target:** complete workflow and resource coverage for pinned Home Assistant
releases. The [runtime coverage plan](https://github.com/ozmalabs/ozma/blob/main/docs/home-assistant-mesh-coverage.md)
maintains the inventory and evidence. This profile extends the [reference core](../core/reference.md),
[infrastructure self-description](infrastructure.md), [Control](../core/control.md),
[temporal intent](../core/temporal-intent.md), and [attention](../core/attention.md).
It makes no claim that the runtime already supports Home Assistant in full.

## Coverage contract

Cover the resources and processes a person uses, including configuration,
operation, diagnosis, migration, updates and recovery. Every item in a pinned
inventory needs an explicit disposition and evidence. Allow native mesh
fulfillment, a qualified binding to Home Assistant or another provider, or a
composite of those paths. An opaque reference can preserve or delegate a native
definition; it counts as fulfilled only when the workflow is demonstrated
through a qualified executor. An unsupported item, an unverified adapter,
schema import alone, or a weaker read-only path is a gap for a workflow that
requires more. Coverage through a bridge does not establish standalone
replacement after disconnecting Home Assistant.

| Home Assistant surface | Mesh semantics to preserve |
|---|---|
| Instances, integrations/config entries, discovery, devices, entities, services, users, areas, floors, labels and groups | Scoped identity, ownership, bindings and membership. Distinguish config-entry identity, device and entity, stable provider identifier and mutable entity ID/name. Handle entities without a registry identity, unavailable/unknown state, disabled or hidden entities, removal, rename, replacement and distinct instances with matching names. |
| States and attributes, events, actions/services, telemetry, media and external resources | Map state snapshots, changes and availability separately; carry timestamp, source, version, units and attribute semantics. Use declared operations, target selectors, arguments and result capabilities; distinguish invocation accepted, value reported and effect verified. Subscribe, read, invoke, configure, and export are separate permissions. |
| Automations, triggers, conditions, scripts, scenes, helpers, templates and blueprints | Preserve triggers and context, guard timing, action order, parallelism, wait and cancellation, variables and templates, state persistence and configured run modes (`single`, `restart`, `queued`, `parallel`). Preserve scene state-setting, blueprint parameters and provenance. Track reload, restore and missed work explicitly. Retain the original definition and identify any semantics the mesh cannot yet execute. |
| Dashboards, cards, notifications, presence, Assist, voice and mobile surfaces | Preserve permitted presentation, navigation and bindings; distinguish intent proposals, attention, and action admission. Qualify media and disclosure per recipient. A custom frontend component is not portable merely because its config can be imported. |
| History, logbook, recorder/statistics, energy, backups and administration | Preserve scope, data grain, retention and version provenance. Track ownership of configuration, secrets, store and recovery. Model installation or reconfiguration, updates, diagnostics, backup and restore separately from action dispatch. |

## Native behavior and interoperability

Bind each import to the source instance and revision, record direction and
field or operation fidelity, and preserve unmapped content within policy.
Native Ozma defaults may be better for new intents. Importing an existing
automation, for example a deliberate per-light inversion, must not silently
change its meaning to Ozma's default group toggle. A proposed semantic change
is a separate reviewed edit. Do not run imported automations alongside active
source writers unless ownership, duplicate suppression and expected effects
are explicit. A migration must support observation, rehearsal, authority
handoff and rollback without duplicating effects.

Use native Home Assistant authorization at its enforcement point and apply
Ozma's [Control](../core/control.md) to selected resources, operations and
disclosures. A provider token is not a grant for all mesh participants. Bind
controller credentials to the intended instance and keep secrets outside the
imported artifact. Record dependencies such as Home Assistant, a hub, or WAN
access, and how behavior changes if any are unavailable. Do not silently
substitute a route that loses audience, scope, required semantics or evidence.

## Acceptance

Qualify exact upstream versions, installation modes, provider/device or
integration versions, supported operation and test type. Test snapshot and
incremental observation across reconnect, identity through rename, automation
execution modes and source ownership transfer, a private attribute projection,
interrupted provider operation, and backup/restore without replaying a stale
action. Runtime coverage needs representative provider tests for the claimed
path; fixtures prove semantics only. Record a gap when the acceptance case
cannot be demonstrated rather than counting a placeholder as coverage.
