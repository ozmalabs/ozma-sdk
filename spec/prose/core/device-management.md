# Device management intent — draft 1

A device-management document records the state an administrator wants on
managed devices, which devices and users each intent applies to, and what each
device reports back. The [schema](../../schemas/core/device-management-v1.schema.json)
is registered as `org.ozma.device-management/1`. Times are Unix milliseconds,
except an assignment window with `useLocalTime`: its `startAt` and
`deadlineAt` are device wall-clock times, stored as the date and time fields
encoded as if UTC. Such a value does not identify an instant; each device
applies it in its own time zone.

The reference for this profile is intent parity with Microsoft Intune: every
kind of intent an Intune administrator can express should be expressible here,
with the same targeting outcome. Draft 1 does not meet that target yet; the
mapping below lists what is covered and what is missing. Nothing here claims
that any Ozma host enforces these intents.

## Records

- **Intent.** A versioned desired state: `configuration` (settings, grouped by
  `family`), `compliance` (rules plus timed noncompliance actions), `app`
  (an app, its install context and detection rule), `app-protection`
  (data-protection settings for listed apps),
  `app-configuration` (settings delivered through the device channel or the
  app), `update` (a ring, a pinned feature or OS version, quality updates with
  optional expedite, or drivers with manual or automatic approval) or `script`
  (run content with an optional detection step and schedule). Intents are
  immutable per revision.
- **Setting.** A namespaced setting identifier with either a literal `value`
  or a `secret` reference into a [vault](vaults.md). Never both. A secret value
  is never inlined, so a document can be exported without releasing it.
- **Filter.** A versioned device rule. Its expression stays in its native
  language with the evaluator that can interpret it.
- **Assignment.** Binds one intent revision to include and exclude targets.
  For app intents the assignment, not the intent, carries the install intent
  (`required`, `available`, `available-without-enrollment` or `uninstall`), so
  one app can be required for one group and uninstalled for another. Optional
  start and deadline, `useLocalTime` (device wall clock rather than UTC),
  restart grace, notification and delivery-priority settings, and extensions.
  Platform app settings that Intune sets per assignment, such as VPP device
  licensing, per-app VPN, removability or a managed Google Play track, go in
  `appSettings` on app assignments only.
- **App protection targeting.** Intune targets app protection at users. Device
  management state (managed or unmanaged) is chosen by an assignment filter,
  so one policy can reach managed and unmanaged devices with separate
  assignments. App protection assignments cannot target `all-devices` (and,
  as for every assignment, exclusion targets are always groups). A
  device-group target is invalid but needs the directory to detect.
- **Remote action.** A one-shot request against one device, with requester
  and expiry. Actions that remove data or management (`retire`, `wipe`,
  `fresh-start`, `autopilot-reset`, `delete`, `remove-work-profile`) require an
  approval record, as do compliance actions that retire or wipe. A provider
  action with no Ozma name uses `native` with its provider name, and also
  requires approval because its effect is unknown.
- **Status.** One observation of one intent, or one `setting` of it, on one
  device, from a named source. App rows use `installed`, `install-failed`,
  `uninstalled` or `uninstall-failed`. `conflict` must name the conflicting
  intent revisions.

Unknown extension members are carried unchanged. An adapter that meets an
unrecognised required construct, such as a new target mode, must refuse the
document rather than drop it.

## Targeting

A target is `all-users`, `all-devices` or a `group`, in `include` or `exclude`
mode. An include target may carry a filter in include or exclude mode;
exclusion targets carry no filter. Resolve group membership transitively
before evaluating, using the directory profile.

These rules follow Intune's documented behaviour:

1. Exclusion wins over inclusion within the same group kind. A user-group
   exclusion removes a user-group or all-users inclusion. A device-group
   exclusion removes a device-group or all-devices inclusion.
2. Exclusion does not cross kinds. Excluding a device group does not remove
   an all-users inclusion. Ozma does not infer user-to-device relationships.
3. A filter restricts its own include target only. Exclusions are applied
   first, so an excluded device is never targeted whatever its filters say.
4. If the outcome depends on a filter whose native rule has no available
   evaluator, it is unknown. The reference tool raises `NotEvaluable`; a host
   reports the row as `not-evaluable`. Never treat the filter as matching or not.
5. A group is either a user group or a device group. Intune's results for
   mixed groups are not defined, and draft 1 does not model them.

`tools/device_management.py` implements these rules for conformance tests.

## Intune parity mapping (informative)

"Expressible" means the Intune concept can be written in this schema without
loss. No Graph-to-document adapter exists yet, so no row is qualified by a
round trip. "Partial" means some Intune detail stays in a native rule, an
extension or a setting identifier.

| Intune concept | Ozma record | Status |
|---|---|---|
| Group, exclusion-group, all-users and all-devices targets | `target` | Expressible |
| Assignment filters (include/exclude) | `filter` + `target.filter` | Expressible; rule kept in native filter syntax |
| Settings catalog, OMA-URI custom profiles, templates | `configuration` + `setting` | Partial; templates become their settings |
| Endpoint security (antivirus, firewall, disk encryption, LAPS, baselines) | `configuration` with `family` | Partial |
| Encrypted OMA-URI and settings-catalog values, Wi-Fi keys, VPN secrets | `setting.secret` | Partial; Graph does not export them, so a capture records a gap |
| Compliance policies and custom compliance scripts | `compliance` + `rule` | Partial; custom compliance stays a native rule |
| Noncompliance actions: block, notification (with CC), push notification, remove resource access profiles, retire, wipe | `complianceAction` | Expressible; Graph `block` is `mark-noncompliant`. Approval for retire/wipe is new |
| App assignment intent per group, including available without enrollment | `assignment.install` | Expressible |
| Install deadline, device local time, restart grace and countdown, notifications, delivery priority | assignment settings | Expressible |
| Platform app settings per assignment (VPP device licensing, per-app VPN, removability, managed Google Play track) | `assignment.appSettings` | Partial; named by setting identifier |
| Win32 detection rules | `app.detection` | Partial; native rule |
| App protection (MAM) policies, with management state from assignment filters | `app-protection` + `target.filter` | Partial; settings by identifier |
| App configuration policies (managed devices, managed apps) | `app-configuration` | Partial; settings by identifier |
| Windows update rings | `update` `ring` | Partial; platform options use extensions |
| Feature update profiles, expedited quality updates, driver updates, Apple OS update enforcement | `update` `feature` / `quality` / `driver` / `os-version` | Partial |
| Platform scripts and remediations, including daily schedules, signature check, 32-bit, retries | `script` | Expressible |
| Device actions, including lost mode, passcode reset, Defender scan, diagnostics, Autopilot reset, delete | `remoteAction`, `native` for others | Expressible; approval is new |
| Per-device, per-user and per-setting status, app install states, conflicts | `status` | Expressible; conflict partner required (new) |
| Mixed user-and-device group targeting | — | Not modelled; Intune's result is undefined |
| Enrollment restrictions, Autopilot profiles, enrollment status page | — | Not in draft 1 |
| Scope tags and Intune RBAC | — | Not in draft 1; RBAC uses [scoped access](scoped-access.md) |
| Policy sets | — | Not in draft 1; the capture keeps `source`/`sourceId` on assignments |

## Intune capture

The [directory IR](scoped-access.md#directory-fidelity-target-normative)
imports Intune Graph pages losslessly, like any other Graph collection. Two
collections are also interpreted:

- `intuneAssignments` (the `assignments` page of one policy or app, with
  its ID as `owner`) produces `assignment-include` and `assignment-exclude`
  edges. Each edge carries its subject, filter, app install intent and policy
  set source. A row produces a residual instead of an edge when the owner is
  missing, the target type is unrecognised, a group target has no group, a
  filter is incomplete, or the install intent is unrecognised. Assignment
  `installTimeSettings` project to `startAt`, `deadlineAt` and `useLocalTime`,
  and the settings `@odata.type` to `settingsType`. A projected time must be
  exact. The row stays in the source and produces an
  `uninterpreted-assignment-settings` residual if it has any other non-null
  assignment setting (restart grace, notifications, VPP licensing), an
  unrecognised install-time field or type, a missing `useLocalTime`, a
  timestamp without an offset, a wall-clock time with a nonzero offset,
  precision below a millisecond, a time outside the Unix-millisecond range,
  or a deadline before its start.
- Any value Graph does not export in clear produces a `non-exportable-secret`
  residual at its JSON pointer: encrypted OMA-URI values, settings-catalog
  secret values that are not `notEncrypted`, and non-null `preSharedKey`,
  `sharedSecret` and `password` properties.

Converting a capture into a device-management document is a separate mapping
and is not implemented in draft 1.
