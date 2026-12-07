# Device management intent — draft 1

A device-management document records the state an administrator wants on
managed devices, which devices and users each intent applies to, and what each
device reports back. The [schema](../../schemas/core/device-management-v1.schema.json)
is registered as `org.ozma.device-management/1`. Times are Unix milliseconds.

The reference for this profile is intent parity with Microsoft Intune: every
kind of intent an Intune administrator can express must be expressible here,
with the same targeting outcome. This is a contract target. It does not claim
that any Ozma host enforces these intents today.

## Records

- **Intent.** A versioned desired state: `configuration` (settings, grouped by
  `family`), `compliance` (rules plus timed noncompliance actions), `app`
  (required, available or uninstall, in system or user context), `update`
  (channel, deferral, deadline and grace) or `script` (run content with an
  optional detection step and schedule). Intents are immutable per revision.
- **Setting.** A namespaced setting identifier with either a literal `value`
  or a `secret` reference into a [vault](vaults.md). Never both. A secret value
  is never inlined, so a document can be exported without releasing it.
- **Filter.** A versioned device rule. Its expression stays in its native
  language with the evaluator that can interpret it.
- **Assignment.** Binds one intent revision to ordered include and exclude
  targets, with an optional start and deadline.
- **Remote action.** A one-shot request against one device, with requester
  and expiry. `retire`, `wipe` and `fresh-start` require an approval record;
  so do compliance actions that retire or wipe.
- **Status.** One observation of one intent on one device, from a named
  source. `conflict` must name the conflicting intent revisions.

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
3. A filter restricts its own include target only.
4. If a filter's native rule has no available evaluator, the outcome is
   unknown. Report `not-evaluable`; never treat it as matching or not.

`tools/device_management.py` implements these rules for conformance tests.

## Intune parity mapping (informative)

"Exact" means the Intune concept maps field for field. "Partial" means the
intent can be expressed but some Intune detail stays in the native rule or
an extension. "New" means Intune has no equivalent.

| Intune concept | Ozma record | Fidelity |
|---|---|---|
| Group, exclusion-group, all-users and all-devices assignment targets | `target` | Exact |
| Assignment filters (include/exclude) | `filter` + `target.filter` | Exact; rule kept in native filter syntax |
| Settings catalog, OMA-URI custom profiles, templates | `configuration` + `setting` | Partial; templates become their settings |
| Endpoint security (antivirus, firewall, disk encryption, LAPS, baselines) | `configuration` with `family` | Partial; same as above |
| Encrypted OMA-URI values, Wi-Fi keys, certificates | `setting.secret` | Partial; Graph does not export the secret, so a capture records a gap |
| Compliance policies and custom compliance scripts | `compliance` + `rule` | Partial; custom compliance stays a native rule |
| Noncompliance actions and grace periods | `complianceAction.afterHours` | Exact; retire/wipe also require approval (new) |
| App assignments: required, available, uninstall | `app` | Exact for intent; Win32 detection rules stay native |
| Windows update rings, feature and quality deferral | `update` | Partial; platform-specific settings use extensions |
| Platform scripts and proactive remediations | `script` | Exact for content hash, run context and schedule |
| Device actions: sync, restart, lock, locate, rename, rotate LAPS and recovery keys, retire, wipe, fresh start | `remoteAction` | Exact for request; approval is new |
| Per-device and per-user deployment and compliance status, conflicts | `status` | Exact for state; conflict partner is required (new) |
| Enrollment restrictions, Autopilot profiles, scope tags, RBAC | — | Not in draft 1; RBAC uses [scoped access](scoped-access.md) |

## Intune capture

The [directory IR](scoped-access.md#directory-fidelity-target-normative)
imports Intune Graph pages losslessly, like any other Graph collection. Two
collections are also interpreted:

- `intuneAssignments` (the `assignments` page of one policy, with the policy
  ID as `owner`) produces `assignment-include` and `assignment-exclude` edges.
  Each edge carries its subject and filter. An unrecognised target type
  produces an `unrecognised-assignment-target` residual and no edge.
- Any row with `omaSettings` whose entry is encrypted or has a secret
  reference produces a `non-exportable-secret` residual for that value.

Converting a capture into a device-management document is a separate mapping
and is not implemented in draft 1.
