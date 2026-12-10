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

## Ozma-native voice and Home Assistant provider binding

The first voice binding starts at an Ozma microphone or satellite. Ozma owns
utterance capture, speech-to-text, intent resolution, workflow admission and
spoken feedback. Home Assistant owns its devices, state and any delegated
actions or scripts. The provider receives structured calls without needing
access to audio or transcripts. Treat room and device context as scoped hints,
not proof of speaker identity. Apply [Control](../core/control.md) to speech
processing, disclosure and action admission independently.

A configured deterministic match and an inference proposal share one typed
intent contract and the same admission path. Use inference for unmatched
phrasing; it may propose a declared operation and typed slots but has no
provider credentials or dispatch authority. Resolve and validate targets from
the permitted bindings, require clarification for unresolved ambiguity, and
bind any required confirmation to the exact resolved operation and targets.
Keep the deterministic path usable when inference is unavailable.

Bind each operation to a pinned Home Assistant instance, the exact [service
contract](../core/service-contract.md) revision, allowed targets, argument
constraints and the available effect evidence. Use a scoped entity state read
for a query and an explicit service action or script for a write. Where a Home
Assistant intent handler is needed, qualify a structured call such as
[`POST /api/intent/handle`](https://contributors.home-assistant.io/core/internals/intents/#over-http)
per operation. `conversation/process` can execute actions while interpreting
text; it is not a parse-only interface. Using the [Assist pipeline API](https://contributors.home-assistant.io/core/internals/assist-pipelines/)
to delegate speech or recognition is a separate compatibility path.

Correlate each dispatch with the admitted Ozma invocation. Distinguish provider
acceptance, observed state, known failure and unknown outcome in the spoken
reply. State readback can confirm that the requested value is present without
proving that the invocation caused it. Deduplicate retries of the same Ozma
invocation; do not assume Home Assistant deduplicates a repeated provider call.
Reconcile lost responses where evidence allows and do not replay an uncertain
side effect automatically.

## Optional Home Assistant Assist ingress

For the reverse direction, accept structured intents from an existing Home
Assistant Assist installation. Use the built-in [conversation agent](https://contributors.home-assistant.io/core/internals/conversation-api/)
with [custom sentences](https://www.home-assistant.io/voice_control/custom_sentences_yaml/)
and [namespaced intent handlers](https://contributors.home-assistant.io/core/internals/intents/).
Home Assistant owns speech recognition, sentence matching and speech output;
Ozma owns admission and execution for its workflows. Bindings identify the
paired instance, intent name, typed slots and the exact target [service contract](../core/service-contract.md)
and operation. Aliases are configuration, not authority; reject unknown or
ambiguous targets before execution.

Authenticate the Home Assistant integration as a principal scoped to the
explicitly exposed operations and targets. Carry user, device, satellite and
language context only when available and needed. A satellite identifies a
source, not the speaker; when no verified user is available, only allow actions
and disclosures explicitly granted to the integration under that attribution.
An Assist conversation ID is neither a principal nor an invocation ID.

Correlate each invocation with its result and distinguish a query answer,
acceptance, verified completion, a known failure, and an unknown outcome after
dispatch. Give Assist a speech response appropriate to that state and audience.
A retry of the same invocation must not start a second execution. A timeout
does not establish that execution failed or make a new invocation safe.

## Acceptance

Qualify exact upstream versions, installation modes, provider/device or
integration versions, supported operation and test type. Test snapshot and
incremental observation across reconnect, identity through rename, automation
execution modes and source ownership transfer, a private attribute projection,
interrupted provider operation, and backup/restore without replaying a stale
action. Runtime coverage needs representative provider tests for the claimed
path; fixtures prove semantics only. Record a gap when the acceptance case
cannot be demonstrated rather than counting a placeholder as coverage.

For Ozma-native voice, test an exact phrase and an inferred paraphrase against
the same bound action on a real Home Assistant deployment. Verify a query, a
state-setting action and a delegated script, and compare the spoken reports
with provider evidence. Include an ambiguous or unbound target, unavailable
inference, revoked access and a lost response after dispatch. Record the Ozma
input device, speech and inference providers, language, Home Assistant version,
and which credential authorized the action.

For optional Assist ingress, verify the same typed intent binding through text
and real speech on the declared pipeline and language, with a spoken result
that reflects the recorded outcome. Include a native Home Assistant command on
the same pipeline, a revoked grant, an ambiguous alias, and a retry after a
reply is lost. Record whether speaker identity was available and which
credential actually authorized the invocation.
