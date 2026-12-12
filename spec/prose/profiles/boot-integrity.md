# Draft profile: boot integrity and operating-mode evidence

This profile defines claims and evidence other Ozma participants can evaluate
about a device's booted system generation and operating mode. It does not define
a bootloader, attestation protocol, image format, A/B update algorithm, or
universal trust root. A profile implementation must identify its evidence
provider and what that provider can actually establish.

## Claims are evidence, not labels

An operating-mode value is a scoped claim about a subject incarnation and
observation interval. A self-reported string such as `production` is not
attestation. A relying party can use a mode claim only when its selected trust
provider appraises evidence sufficient for that claim, and the decision records
the evidence source, verifier, policy revision, time, validity/revocation state,
coverage and unresolved limitations. Missing, stale, withheld or unverifiable
evidence is not positive evidence.

The profile distinguishes at least:

- `protected`: the active generation satisfies the named integrity policy;
- `flexible`: a declared, policy-governed set of changes is permitted, with its
  effective constraints identified;
- `development`: local development changes may invalidate production integrity
  guarantees; this is not inherently non-compliant, but must not satisfy a
  control requiring those guarantees;
- `unknown`: the mode or its integrity basis cannot currently be established.

The record marks whether this mode claim is `appraised`, `self_reported`,
`pending`, `rejected` or `unavailable`. Only `appraised` is eligible to satisfy a
control requiring independently appraised posture, and only when the selected
provider and its evidence meet that control's requirements. Schema validity,
issuer authentication and a valid signature do not alone establish claim truth.

Implementations may add modes through a versioned profile. They must not map an
unknown or unappraised mode to a stronger assurance class. A relying control can
require `protected` evidence for a workload, accept a constrained `flexible`
policy (for example, signed packages from an approved repository only), or
authorize development use without treating it as protected. These are ordinary
Control decisions over evidence and policy revisions, not separate mode-specific
authorization rules.

### Informative platform references

ChromeOS is a useful production-mode reference point: verified, centrally
managed system generations and a deliberate developer-mode boundary illustrate
that relaxing boot integrity changes what a relying party may assume. CachyOS
is a useful development-mode reference point: a user-controlled, rolling Arch
Linux distribution with broad package and kernel customization illustrates a
capable development environment, not an attested Ozma production profile.
These projects are examples for threat-model comparison only. Their names,
features, update mechanisms or security properties do not satisfy this profile
by themselves; Ozma implementations must publish their own exact evidence,
policy and platform qualification.

## Generation and slot identity

Evidence for the current boot identifies the exact active image/generation by
content digest and signing identity, plus the evidence provider's appraisal of
the boot chain and any relevant policy or measurement set. If an A/B or
multi-generation mechanism is used, report active, trial/standby, fallback and
recovery generations separately where present. A slot name, version string or
signed manifest alone does not establish which bytes booted. A standby image is
not active merely because it was written or selected for a future boot.

An observation declares its subject incarnation, boot/session binding, issue and
expiry/refresh boundary, verifier and evidence references. An evidence reference
may be disclosed more narrowly than the evidence itself. A signed build
manifest proves only the claims made by its signer; it does not prove current
boot state. A software report from the running kernel is not independent
attestation against a compromised-kernel threat model.

## Transitions, Control and data duties

Mode changes and image activation are separate operations. Authorize each under
the currently effective Control revisions and require explicit approval bound to
the exact transition candidate and its base state. The candidate cannot authorize
itself. The evidence/transition record identifies the requester, approver or
local-presence mechanism, prior and resulting mode/generation, policy revisions,
time, and decision/enforcement receipts. An interrupted or ambiguous transition
is `uncertain`; do not claim the requested mode until fresh appraisal establishes
the resulting state.

Because moving toward development or otherwise weakening integrity can expose
data protected under the previous mode, Control may impose a prerequisite duty
before transition: dispose of, cryptographically erase, or re-seal affected data
under controls valid for the new mode. Identify affected data and copies, the
required outcome/method, responsible provider and verification evidence. If the
duty cannot be met, the transition is denied or remains pending. This is a
policy decision; the profile does not hard-code a wipe. Re-sealing or retaining
data is acceptable only when the governing controls and threat model allow it.

Flexible-mode constraints are ordinary immutable Control revisions with normal
issuer, scope, validity, decision, enforcement and audit semantics. The effective
revision set must be appraised with the mode claim. Do not create a parallel
allowlist mechanism that bypasses Control or silently broadens permissions.

## Minimum evidence record

A conforming evidence record carries or references:

- scoped device/subject identity and boot/session incarnation;
- current mode claim and the appraisal result/classification;
- active generation digest and signer identity; applicable standby/trial,
  fallback and recovery generation identities and roles;
- boot evidence provider, verifier, evidence references, measurement/policy
  identity, observation time, validity and revocation state;
- effective flexible-mode Control revisions, if applicable;
- transition history references: prior/result state, candidate, decision and
  enforcement receipts, plus unresolved/uncertain transitions;
- coverage and limitations, including unsupported boot-chain or data providers.

The record is an evidence envelope, not proof by its shape. Consumers apply their
own trust-provider and Control policy. It must contain no secret key material.

## A/B and embedded update mapping

An A/B updater maps its mechanism to the same generation concepts at any scale:
device firmware, embedded application image, and OS/Core generations differ in
their artifact and boot providers, not in the meaning of active/trial/fallback
state. The adapter reports the actual mechanism and evidence strength. A
successful download, hash check, inactive-slot write, boot-selection change, or
healthcheck each establishes only its own step. The transition is active only
after the platform's declared commit criterion and evidence provider establish
the booted generation. Rollback preserves prior identity and records why it was
selected. Never infer verified boot, attestation, atomicity, anti-rollback or
data durability from the presence of two partitions.

## Conformance boundary

Model vectors should cover self-report without appraisal, stale/revoked evidence,
wrong active digest/signer, trial versus active confusion, A/B rollback, unknown
mode, Control revision changes, unauthorized remote mode change, uncertain
transition, and a required data-disposition duty that is blocked or verified.
Provider conformance tests verify envelope interpretation only. Boot-chain,
attestation, transition enforcement and data-lifecycle qualification require
separate named-platform evidence. This profile makes no claim that OTA HTTP/SHA
or an image signature alone supplies those guarantees.
